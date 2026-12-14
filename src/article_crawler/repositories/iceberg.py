from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import suppress
from functools import cached_property

import pyarrow as pa
from pyiceberg.catalog import Catalog, load_catalog
from pyiceberg.exceptions import CommitFailedException, NoSuchTableError
from pyiceberg.expressions import BooleanExpression, EqualTo, In, Reference
from pyiceberg.expressions.literals import literal
from pyiceberg.table import Table

from article_crawler.config import IcebergSettings
from article_crawler.models.articles import (
    Article,
    ArticleCandidate,
    ArticleInsertResult,
    ArticleMetadata,
)

_ARTICLE_SCHEMA = pa.schema(
    [
        pa.field("canonical_url", pa.large_string(), nullable=False),
        pa.field("ar_title", pa.large_string(), nullable=False),
        pa.field("ar_content", pa.large_string(), nullable=False),
        pa.field("reporter", pa.large_list(pa.field("element", pa.large_string(), nullable=False))),
        pa.field("publisher", pa.large_string(), nullable=False),
        pa.field("published_at", pa.timestamp("us", tz="UTC")),
        pa.field("category", pa.large_string()),
        pa.field("subcategory", pa.large_string()),
        pa.field("collected_at", pa.timestamp("us", tz="UTC"), nullable=False),
        pa.field("ingested_at", pa.timestamp("us", tz="UTC"), nullable=False),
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
        if not table.schema().as_arrow().equals(_ARTICLE_SCHEMA):
            raise ValueError(
                "Incompatible Iceberg article schema. Migrate the table before writing."
            )
        return table

    @staticmethod
    def _scan(table: Table, predicate: BooleanExpression) -> list[Article]:
        rows = (
            table.scan(row_filter=predicate, selected_fields=_ARTICLE_FIELDS).to_arrow().to_pylist()
        )
        return [Article.model_validate(row) for row in rows]

    def _read(self, predicate: BooleanExpression) -> list[Article]:
        try:
            table = self._load_table()
        except NoSuchTableError:
            return []
        return self._scan(table, predicate)

    @staticmethod
    def _first(rows: list[Article]) -> Article | None:
        if len(rows) > 1:
            raise ValueError("multiple articles match an Iceberg article identity")
        return rows[0] if rows else None

    async def find_metadata_by_urls(self, urls: list[str]) -> dict[str, ArticleMetadata]:
        if not urls:
            return {}
        predicate = In(term=_CANONICAL_URL, values={literal(url) for url in urls})

        def read_metadata() -> dict[str, ArticleMetadata]:
            try:
                table = self._load_table()
            except NoSuchTableError:
                return {}
            fields = tuple(ArticleMetadata.model_fields)
            rows = table.scan(row_filter=predicate, selected_fields=fields).to_arrow().to_pylist()
            return {row["canonical_url"]: ArticleMetadata.model_validate(row) for row in rows}

        return await self._run(read_metadata)

    async def get_by_url(self, canonical_url: str) -> Article | None:
        predicate = EqualTo(term=_CANONICAL_URL, value=literal(canonical_url))
        return await self._run(lambda: self._first(self._read(predicate)))

    async def insert_new(self, candidates: list[ArticleCandidate]) -> int:
        if not candidates:
            return 0
        return await self._run(lambda: self._insert_new(candidates))

    def _insert_new(self, candidates: list[ArticleCandidate]) -> int:
        unique: dict[str, ArticleCandidate] = {}
        for candidate in candidates:
            unique.setdefault(candidate.canonical_url, candidate)
        predicate = In(term=_CANONICAL_URL, values={literal(url) for url in unique})
        for attempt in range(3):
            table = self._load_table(create=True)
            # Read only keys for repeat observations. Never rewrite the original article.
            rows = table.scan(row_filter=predicate, selected_fields=("canonical_url",)).to_arrow()
            existing = rows.column("canonical_url").to_pylist()
            if len(existing) != len(set(existing)):
                raise ValueError("multiple articles match an Iceberg article identity")
            fresh = [
                Article.for_insert(c).model_dump()
                for url, c in unique.items()
                if url not in existing
            ]
            if not fresh:
                return 0
            try:
                outcome = table.upsert(
                    pa.Table.from_pylist(fresh, schema=_ARTICLE_SCHEMA),
                    join_cols=["canonical_url"],
                    when_matched_update_all=False,
                )
                return int(outcome.rows_inserted)
            except CommitFailedException:
                if attempt == 2:
                    raise
        raise AssertionError("Iceberg write retry exhausted without an outcome")

    def _insert_or_get(self, candidate: ArticleCandidate) -> ArticleInsertResult:
        predicate = EqualTo(term=_CANONICAL_URL, value=literal(candidate.canonical_url))
        for attempt in range(3):
            table = self._load_table(create=True)
            found = self._first(self._scan(table, predicate))
            if found is not None:
                return ArticleInsertResult(article=found, inserted=False)
            article = Article.for_insert(candidate)
            try:
                outcome = table.upsert(
                    pa.Table.from_pylist([article.model_dump()], schema=_ARTICLE_SCHEMA),
                    join_cols=["canonical_url"],
                    when_matched_update_all=False,
                )
            except CommitFailedException:
                if attempt == 2:
                    raise
                continue
            if not outcome.rows_inserted:
                existing = self._first(self._read(predicate))
                if existing is None:
                    raise ValueError("Iceberg article conflict could not be resolved")
                return ArticleInsertResult(article=existing, inserted=False)
            return ArticleInsertResult(article=article, inserted=True)
        raise AssertionError("Iceberg write retry exhausted without an outcome")

    async def insert_or_get(self, candidate: ArticleCandidate) -> ArticleInsertResult:
        return await self._run(lambda: self._insert_or_get(candidate))

    async def close(self) -> None:
        if "_catalog" in vars(self):
            await self._run(self._catalog.close)
