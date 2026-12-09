from __future__ import annotations

import pytest
from pydantic import ValidationError

from crawling_mcp.bootstrap.config import Settings


def test_postgres_and_worker_settings_have_safe_defaults() -> None:
    settings = Settings(_env_file=None)

    assert settings.postgres_dsn.startswith("postgresql+asyncpg://")
    assert settings.postgres_table == "crawl_target"
    assert settings.collection_interval_seconds == 300
    assert settings.worker_poll_interval_seconds == 5.0
    assert settings.worker_batch_size == 10


def test_postgres_repository_is_supported() -> None:
    settings = Settings(_env_file=None, repository="postgres")

    assert settings.repository == "postgres"


def test_database_url_alias_configures_existing_postgres(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARTICLE_CRAWLING_POSTGRES_DSN", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://app:secret@db.example/news")

    settings = Settings(_env_file=None)

    assert settings.postgres_dsn == "postgresql+asyncpg://app:secret@db.example/news"


def test_article_crawling_environment_configures_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    dsn = "postgresql+asyncpg://app:secret@db.example/collection"
    monkeypatch.setenv("ARTICLE_CRAWLING_POSTGRES_DSN", dsn)
    monkeypatch.setenv("ARTICLE_CRAWLING_POSTGRES_TABLE", "monitoring.news_targets")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://app:secret@db.example/other")
    monkeypatch.setenv("ARTICLE_CRAWLING_REPOSITORY", "postgres")
    monkeypatch.setenv("ARTICLE_CRAWLING_COLLECTION_INTERVAL_SECONDS", "600")
    monkeypatch.setenv("ARTICLE_CRAWLING_WORKER_BATCH_SIZE", "7")

    settings = Settings(_env_file=None)

    assert settings.postgres_dsn == dsn
    assert settings.postgres_table == "monitoring.news_targets"
    assert settings.repository == "postgres"
    assert settings.collection_interval_seconds == 600
    assert settings.worker_batch_size == 7


@pytest.mark.parametrize("table_name", ["", "a.b.c", "news targets", "a" * 64])
def test_postgres_table_rejects_invalid_identifier(table_name: str) -> None:
    with pytest.raises(ValidationError, match="postgres_table"):
        Settings(_env_file=None, postgres_table=table_name)
