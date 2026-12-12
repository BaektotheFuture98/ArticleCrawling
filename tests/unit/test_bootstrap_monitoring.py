from __future__ import annotations

import pytest

from article_crawler.composition import build_collection_container, build_container
from article_crawler.config import IcebergSettings, Settings
from article_crawler.repositories.memory_repository import InMemoryRepository
from article_crawler.repositories.monitoring_memory import InMemoryMonitoringStore
from article_crawler.repositories.postgres import PostgresMonitoringStore


def test_memory_container_wires_monitoring_services_without_changing_crawl_repository() -> None:
    container = build_container(Settings(_env_file=None, repository="memory"))

    assert isinstance(container.monitoring_store, InMemoryMonitoringStore)
    assert container.collection_service is not None
    assert container.collection_query_service is not None


def test_postgres_container_combines_postgres_state_and_iceberg_articles(
    iceberg_settings: IcebergSettings,
) -> None:
    container = build_container(
        Settings(_env_file=None, repository="postgres"), iceberg_settings=iceberg_settings
    )

    assert isinstance(container.crawl_service._repository, InMemoryRepository)
    assert isinstance(container.monitoring_store, PostgresMonitoringStore)


def test_collection_cli_requires_shared_postgres_storage() -> None:
    with pytest.raises(ValueError, match="postgres"):
        build_collection_container(Settings(_env_file=None, repository="file"))
