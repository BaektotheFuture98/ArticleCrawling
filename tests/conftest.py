from pathlib import Path

import pytest
from pyiceberg.catalog.sql import SqlCatalog

from crawling_mcp.adapters.outbound.persistence.iceberg import (
    _ARTICLE_SCHEMA,
    IcebergArticleRepository,
)
from crawling_mcp.bootstrap.config import IcebergSettings


@pytest.fixture
def iceberg_settings(tmp_path: Path) -> IcebergSettings:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "ARTICLE_CRAWLING_ICEBERG_CATALOG_URI=http://catalog.example:8181\n"
        "ARTICLE_CRAWLING_ICEBERG_WAREHOUSE=s3://warehouse/\n"
        "ARTICLE_CRAWLING_ICEBERG_TABLE=news.article\n"
        "ARTICLE_CRAWLING_ICEBERG_S3_ENDPOINT=http://garage.example:3900\n"
        "ARTICLE_CRAWLING_ICEBERG_S3_REGION=garage\n"
        "ARTICLE_CRAWLING_ICEBERG_S3_ACCESS_KEY_ID=fixture-key\n"
        "ARTICLE_CRAWLING_ICEBERG_S3_SECRET_ACCESS_KEY=fixture-secret\n",
        encoding="utf-8",
    )
    return IcebergSettings(_env_file=env_file)


@pytest.fixture
def iceberg_articles(tmp_path: Path, iceberg_settings: IcebergSettings) -> IcebergArticleRepository:
    catalog = SqlCatalog(
        "testing",
        uri=f"sqlite:///{tmp_path / 'catalog.db'}",
        warehouse=(tmp_path / "warehouse").as_uri(),
    )
    catalog.create_namespace("news")
    catalog.create_table(iceberg_settings.table, schema=_ARTICLE_SCHEMA)
    return IcebergArticleRepository(iceberg_settings, catalog=catalog)
