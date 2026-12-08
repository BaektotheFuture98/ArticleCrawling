from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from crawling_mcp.adapters.outbound.persistence.monitoring_memory import InMemoryMonitoringStore
from crawling_mcp.application.collection_query_service import CollectionQueryService
from crawling_mcp.domain.articles import ArticleCandidate
from crawling_mcp.domain.enums import CrawlMode
from crawling_mcp.domain.monitoring import (
    CollectionResult,
    ConfigureTargetRequest,
)


class Runner:
    async def run_target(self, target_id: UUID, *, force: bool = False) -> CollectionResult:
        assert force
        return CollectionResult(target_id=target_id, crawl_run_id=uuid4())


@pytest.mark.asyncio
async def test_configure_target_creates_and_updates_discovery_fields() -> None:
    store = InMemoryMonitoringStore()
    service = CollectionQueryService(uow_factory=store, monitoring=Runner())
    created = await service.configure_target(
        ConfigureTargetRequest(
            url="https://example.com",
            interval_seconds=60,
            crawl_mode=CrawlMode.HTTP,
            discovery_lag_seconds=15,
        )
    )
    updated = await service.configure_target(
        ConfigureTargetRequest(
            target_id=created.id,
            enabled=False,
            interval_seconds=120,
            discovery_overlap_seconds=600,
        )
    )

    assert updated.crawl_mode is CrawlMode.HTTP
    assert updated.discovery_lag_seconds == 15
    assert updated.discovery_overlap_seconds == 600
    assert not updated.enabled


@pytest.mark.asyncio
async def test_article_detail_reads_content_from_article_repository() -> None:
    store = InMemoryMonitoringStore()
    service = CollectionQueryService(uow_factory=store, monitoring=Runner())
    now = datetime(2026, 8, 10, tzinfo=UTC)
    async with store() as uow:
        insertion = await uow.articles.insert_or_get(
            ArticleCandidate(
                url="https://example.com/a",
                title="A",
                content="large body",
                published_at=now,
            )
        )

    detail = await service.get_article(insertion.article.id)

    assert detail is not None and detail.content == "large body"
