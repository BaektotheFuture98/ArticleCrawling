from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import Mock

import pytest
from pyiceberg.catalog import Catalog
from pyiceberg.exceptions import NoSuchTableError
from pyiceberg.table import Table

from crawling_mcp.adapters.outbound.persistence.iceberg import (
    _ARTICLE_SCHEMA,
    IcebergArticleRepository,
)
from crawling_mcp.bootstrap.config import IcebergSettings
from crawling_mcp.domain.articles import ArticleCandidate


@pytest.mark.asyncio
async def test_iceberg_articles_upsert_by_canonical_url(
    iceberg_articles: IcebergArticleRepository,
) -> None:
    url = "https://example.com/news/a"
    article = ArticleCandidate(
        url=url, title="First headline", content="First body", published_at=datetime.now(UTC)
    )
    try:
        first = await iceberg_articles.insert_or_get(article)
        duplicate = await iceberg_articles.insert_or_get(article)
        assert first.inserted and not duplicate.inserted
        updated = await iceberg_articles.update(
            first.article.id, article.model_copy(update={"content": "Updated body"})
        )
        assert first.article.id == duplicate.article.id == updated.id
        assert await iceberg_articles.get_by_id(first.article.id) == updated
        summaries = await iceberg_articles.find_metadata_by_urls([url, "https://example.org"])
        assert list(summaries) == [url]
        assert summaries[url].title == article.title
        assert summaries[url].content == ""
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
    table.location.return_value = location
    table.scan.return_value.to_arrow.return_value.to_pylist.return_value = []
    catalog.load_table.side_effect = NoSuchTableError(settings.table)
    catalog.create_table_if_not_exists.return_value = table
    repository = IcebergArticleRepository(settings, catalog=catalog)

    await repository.insert_or_get(
        ArticleCandidate(url="https://example.com/news/a", title="Headline", content="Body")
    )

    catalog.create_table_if_not_exists.assert_called_once_with(
        settings.table, schema=_ARTICLE_SCHEMA, location=location
    )
    catalog.load_table.side_effect = None
    catalog.load_table.return_value = table
    table.location.return_value = "s3://warehouse/news/other"
    with pytest.raises(ValueError, match="does not match"):
        await repository.find_by_url("https://example.com/news/a")
