from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from unittest.mock import Mock

import pytest
from pyiceberg.catalog import Catalog
from pyiceberg.exceptions import NoSuchTableError
from pyiceberg.table import Table

from article_crawler.config import IcebergSettings
from article_crawler.models.articles import ArticleCandidate
from article_crawler.repositories.iceberg import (
    _ARTICLE_SCHEMA,
    IcebergArticleRepository,
)


@pytest.mark.asyncio
async def test_iceberg_preserves_first_article_by_canonical_url(
    iceberg_articles: IcebergArticleRepository,
) -> None:
    url = "https://example.com/news/a"
    article = ArticleCandidate(
        publisher="예시신문",
        canonical_url=url,
        ar_title="First headline",
        ar_content="First body",
        published_at=datetime.now(UTC),
    )
    try:
        first = await iceberg_articles.insert_or_get(article)
        duplicate = await iceberg_articles.insert_or_get(
            article.model_copy(update={"ar_content": "Edited body"})
        )
        assert first.inserted and not duplicate.inserted
        assert duplicate.article == first.article
        assert await iceberg_articles.get_by_url(first.article.canonical_url) == first.article
        summaries = await iceberg_articles.find_metadata_by_urls([url, "https://example.org"])
        assert list(summaries) == [url]
        assert summaries[url].ar_title == article.ar_title
        assert "ar_content" not in summaries[url].model_dump()
    finally:
        await iceberg_articles.close()


def test_iceberg_settings_load_dotenv_and_mask_secret(iceberg_settings: IcebergSettings) -> None:
    assert str(iceberg_settings.catalog_uri) == "http://catalog.example:8181/"
    assert iceberg_settings.table == "news.article"
    assert iceberg_settings.warehouse == "s3://warehouse/"
    assert iceberg_settings.s3_region == "garage"
    assert "fixture-secret" not in repr(iceberg_settings)


@pytest.mark.asyncio
async def test_iceberg_table_creation_honors_configured_s3_path(
    iceberg_settings: IcebergSettings,
) -> None:
    location = "s3://warehouse/news/custom"
    settings = iceberg_settings.model_copy(update={"table_location": location})
    catalog = Mock(spec=Catalog)
    table = Mock(spec=Table)
    table.schema.return_value.as_arrow.return_value = _ARTICLE_SCHEMA
    table.location.return_value = location
    table.scan.return_value.to_arrow.return_value.to_pylist.return_value = []
    catalog.load_table.side_effect = NoSuchTableError(settings.table)
    catalog.create_table_if_not_exists.return_value = table
    repository = IcebergArticleRepository(settings, catalog=catalog)

    await repository.insert_or_get(
        ArticleCandidate(
            publisher="예시신문",
            canonical_url="https://example.com/news/a",
            ar_title="Headline",
            ar_content="Body",
        )
    )

    catalog.create_table_if_not_exists.assert_called_once_with(
        settings.table, schema=_ARTICLE_SCHEMA, location=location
    )
    catalog.load_table.side_effect = None
    catalog.load_table.return_value = table
    table.schema.return_value.as_arrow.return_value = _ARTICLE_SCHEMA.remove(0)
    with pytest.raises(ValueError, match="Incompatible Iceberg"):
        await repository.get_by_url("https://example.com/news/a")
    table.location.return_value = "s3://warehouse/news/other"
    with pytest.raises(ValueError, match="does not match"):
        await repository.find_metadata_by_urls(["https://example.com/news/a"])


@pytest.mark.asyncio
async def test_article_contract_and_concurrent_insert(
    iceberg_articles: IcebergArticleRepository,
) -> None:
    collected = datetime(2026, 1, 2, tzinfo=UTC)
    article = ArticleCandidate(
        canonical_url="https://example.com/read?idxno=1",
        ar_title="A",
        ar_content="Body",
        reporter=["김가", "이을"],
        publisher="예시신문",
        collected_at=collected,
        category="경제",
        subcategory="산업",
    )
    before = datetime.now(UTC)
    try:
        results = await asyncio.gather(*(iceberg_articles.insert_or_get(article) for _ in range(3)))
        assert sum(r.inserted for r in results) == 1
        stored = await iceberg_articles.get_by_url(article.canonical_url)
        assert stored is not None and all(r.article == stored for r in results)
        assert stored.collected_at == collected
        assert before <= stored.ingested_at <= datetime.now(UTC)
        assert stored.ingested_at.tzinfo is UTC
        assert stored.reporter == ["김가", "이을"]
        assert stored.published_at is None
        assert (stored.category, stored.subcategory) == ("경제", "산업")
        assert _ARTICLE_SCHEMA.names == [
            "canonical_url",
            "ar_title",
            "ar_content",
            "reporter",
            "publisher",
            "published_at",
            "category",
            "subcategory",
            "collected_at",
            "ingested_at",
        ]
        assert set(stored.model_dump(mode="json")) == set(_ARTICLE_SCHEMA.names)
        assert {f.name for f in _ARTICLE_SCHEMA if f.nullable} == {
            "reporter",
            "published_at",
            "category",
            "subcategory",
        }
        other = ArticleCandidate(
            canonical_url="https://example.com/read?idxno=2",
            ar_title="B",
            ar_content="Body",
            publisher="예시신문",
            reporter=[],
            category=" ",
        )
        assert (await iceberg_articles.insert_or_get(other)).inserted
        second = await iceberg_articles.get_by_url(other.canonical_url)
        assert (
            second is not None and second.reporter is second.category is second.subcategory is None
        )
    finally:
        await iceberg_articles.close()


@pytest.mark.asyncio
async def test_batch_mixed_existing_new_and_repeated_keys(
    iceberg_articles: IcebergArticleRepository,
) -> None:
    def make(i: int) -> ArticleCandidate:
        return ArticleCandidate(
            canonical_url=f"https://example.org/?id={i}",
            ar_title=f"제목 {i}",
            ar_content="동일한 원문",
            publisher="예시신문",
            reporter=["김가"] if i % 2 else None,
        )

    a, b, c = map(make, range(3))
    edited = a.model_copy(update={"ar_content": "수정본"})
    try:
        assert await iceberg_articles.insert_new([a, edited, b]) == 2
        first = await iceberg_articles.get_by_url(a.canonical_url)
        assert first and first.ar_content == a.ar_content
        assert await iceberg_articles.insert_new([edited, c]) == 1
        assert await iceberg_articles.insert_new([a, b, c]) == 0
        assert await iceberg_articles.get_by_url(a.canonical_url) == first
        assert await iceberg_articles.get_by_url(c.canonical_url) is not None
    finally:
        await iceberg_articles.close()


def test_migration_stages_corrected_legacy_rows_only_in_new_table(tmp_path) -> None:
    import pyarrow as pa
    from pyiceberg.catalog.sql import SqlCatalog

    from article_crawler.repositories.article_migration import stage_articles

    catalog = SqlCatalog(
        "test", uri=f"sqlite:///{tmp_path}/catalog.db", warehouse=(tmp_path / "warehouse").as_uri()
    )
    catalog.create_namespace("news")
    key = "https://example.org/story?id=42"
    legacy = pa.Table.from_pylist(
        [
            dict(
                id="old",
                canonical_url=key,
                title="제목",
                content="메뉴",
                reporter="기자",
                publisher="예시신문",
            )
        ]
    )
    source = catalog.create_table("news.old", schema=legacy.schema)
    source.append(legacy)
    with pytest.raises(ValueError, match="collection time"):
        stage_articles(catalog, "news.old", "news.new", {})
    assert not catalog.table_exists("news.new")
    changes = {key: {"ar_content": "검증한 본문", "collected_at": "2026-08-10T01:00:00+09:00"}}
    with pytest.raises(ValueError, match="unknown article"):
        stage_articles(
            catalog, "news.old", "news.new", {**changes, "https://example.org/missing": {}}
        )
    assert not catalog.table_exists("news.new")
    assert stage_articles(catalog, "news.old", "news.new", changes) == 1
    assert source.scan().to_arrow().to_pylist()[0]["content"] == "메뉴"
    migrated = catalog.load_table("news.new").scan().to_arrow().to_pylist()[0]
    assert migrated["ar_content"] == "검증한 본문"
    assert migrated["reporter"] == ["기자"]
    assert migrated["collected_at"] == datetime(2026, 8, 9, 16, tzinfo=UTC)
    with pytest.raises(ValueError, match="new destination"):
        stage_articles(catalog, "news.old", "news.new", changes)
    catalog.close()
