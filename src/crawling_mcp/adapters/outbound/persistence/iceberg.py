from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import suppress
from functools import cached_property
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

import pyarrow as pa
from pyiceberg.catalog import Catalog, load_catalog
from pyiceberg.exceptions import CommitFailedException, NoSuchTableError
from pyiceberg.expressions import BooleanExpression, EqualTo, In, Reference
from pyiceberg.expressions.literals import literal
from pyiceberg.table import Table

from crawling_mcp.bootstrap.config import IcebergSettings
from crawling_mcp.domain.articles import Article, ArticleCandidate, ArticleInsertResult

_ARTICLE_SCHEMA = pa.schema(
    [
        pa.field("id", pa.string(), nullable=False),
        pa.field("canonical_url", pa.string(), nullable=False),
        pa.field("title", pa.string(), nullable=False),
        pa.field("content", pa.string(), nullable=False),
        pa.field("reporter", pa.string()),
        pa.field("publisher", pa.string()),
        pa.field("published_at", pa.timestamp("us", tz="UTC")),
    ]
)
_ARTICLE_FIELDS = tuple(_ARTICLE_SCHEMA.names)
_CANONICAL_URL = Reference("canonical_url")


class IcebergArticleRepository:
    """Store articles in a catalog-managed Iceberg table backed by Garage S3."""

    def __init__(self, settings: IcebergSettings, *, catalog: Catalog | None = None) -> None:
        self._settings = settings
        self._provided_catalog = catalog
        self._lock = asyncio.Lock()

    @cached_property
    def _catalog(self) -> Catalog:
        if self._provided_catalog is not None:
            return self._provided_catalog
        settings = self._settings
        return load_catalog(
            "crawl_articles",
            type="rest",
            uri=str(settings.catalog_uri),
            warehouse=settings.warehouse,
            **{
                "s3.endpoint": str(settings.s3_endpoint),
                "s3.region": settings.s3_region,
                "s3.access-key-id": settings.s3_access_key_id.get_secret_value(),
                "s3.secret-access-key": settings.s3_secret_access_key.get_secret_value(),
                "s3.force-virtual-addressing": "false",
                "s3.connect-timeout": "5",
                "s3.request-timeout": "30",
                "rest.client.connection-timeout-ms": "5000",
                "rest.client.socket-timeout-ms": "30000",
            },
        )

    async def _run[T](self, operation: Callable[[], T]) -> T:
        async with self._lock:
            task = asyncio.create_task(asyncio.to_thread(operation))
            try:
                return await asyncio.shield(task)
            except asyncio.CancelledError:
                # Keep the PostgreSQL lock until any Iceberg commit has returned.
                with suppress(Exception):
                    await task
                raise

    def _load_table(self, *, create: bool = False) -> Table:
        settings = self._settings
        try:
            table = self._catalog.load_table(settings.table)
        except NoSuchTableError:
            if not create or settings.table_location is None:
                raise
            table = self._catalog.create_table_if_not_exists(
                settings.table, schema=_ARTICLE_SCHEMA, location=settings.table_location
            )
        if settings.table_location is not None and (
            table.location().rstrip("/") != settings.table_location.rstrip("/")
        ):
            raise ValueError("Iceberg table location does not match the configured S3 path")
        return table

    @staticmethod
    def _scan(
        table: Table, predicate: BooleanExpression, *, include_content: bool = True
    ) -> list[Article]:
        fields = _ARTICLE_FIELDS
        if not include_content:
            fields = tuple(field for field in fields if field != "content")
        rows = table.scan(row_filter=predicate, selected_fields=fields).to_arrow().to_pylist()
        return [Article.model_validate({**row, "url": row["canonical_url"]}) for row in rows]

    def _read(self, predicate: BooleanExpression, *, include_content: bool = True) -> list[Article]:
        try:
            table = self._load_table()
        except NoSuchTableError:
            return []
        return self._scan(table, predicate, include_content=include_content)

    @staticmethod
    def _first(rows: list[Article]) -> Article | None:
        if len(rows) > 1:
            raise ValueError("multiple articles match an Iceberg article identity")
        return rows[0] if rows else None

    async def find_by_url(self, url: str) -> Article | None:
        predicate = EqualTo(term=_CANONICAL_URL, value=literal(url))
        return await self._run(lambda: self._first(self._read(predicate)))

    async def find_metadata_by_urls(self, urls: list[str]) -> dict[str, Article]:
        if not urls:
            return {}
        predicate = In(term=_CANONICAL_URL, values={literal(url) for url in urls})
        rows = await self._run(lambda: self._read(predicate, include_content=False))
        return {row.url: row for row in rows}

    async def get_by_id(self, article_id: UUID) -> Article | None:
        predicate = EqualTo(term=Reference("id"), value=literal(str(article_id)))
        return await self._run(lambda: self._first(self._read(predicate)))

    @staticmethod
    def _arrow_row(article: Article) -> dict[str, Any]:
        row = article.model_dump(exclude={"url"})
        row["id"] = str(article.id)
        row["canonical_url"] = article.url
        return row

    def _upsert(
        self, candidate: ArticleCandidate, *, article_id: UUID | None = None
    ) -> ArticleInsertResult:
        predicate = EqualTo(term=_CANONICAL_URL, value=literal(candidate.url))
        for attempt in range(3):
            table = self._load_table(create=True)
            found = self._first(self._scan(table, predicate))
            if found is not None and article_id is None:
                return ArticleInsertResult(article=found, inserted=False)
            if found is not None and found.id != article_id:
                raise ValueError("Iceberg article identity changed before update")
            article = Article(
                id=article_id or uuid5(NAMESPACE_URL, candidate.url),
                **candidate.model_dump(),
            )
            try:
                outcome = table.upsert(
                    pa.Table.from_pylist([self._arrow_row(article)], schema=_ARTICLE_SCHEMA),
                    join_cols=["canonical_url"],
                    when_matched_update_all=article_id is not None,
                )
            except CommitFailedException:
                if attempt == 2:
                    raise
                continue
            if article_id is None and not outcome.rows_inserted:
                existing = self._first(self._read(predicate))
                if existing is None:
                    raise ValueError("Iceberg article conflict could not be resolved")
                return ArticleInsertResult(article=existing, inserted=False)
            return ArticleInsertResult(article=article, inserted=bool(outcome.rows_inserted))
        raise AssertionError("Iceberg write retry exhausted without an outcome")

    async def insert_or_get(self, candidate: ArticleCandidate) -> ArticleInsertResult:
        return await self._run(lambda: self._upsert(candidate))

    async def update(self, article_id: UUID, candidate: ArticleCandidate) -> Article:
        result = await self._run(lambda: self._upsert(candidate, article_id=article_id))
        return result.article

    async def close(self) -> None:
        if "_catalog" in vars(self):
            await self._run(self._catalog.close)
