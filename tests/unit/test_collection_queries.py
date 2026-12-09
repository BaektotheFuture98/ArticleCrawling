from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from crawling_mcp.adapters.outbound.persistence.monitoring_memory import InMemoryMonitoringStore
from crawling_mcp.application.collection_query_service import CollectionQueryService
from crawling_mcp.domain.articles import ArticleCandidate
from crawling_mcp.domain.monitoring import (
    CollectionResult,
    ConfigureTargetRequest,
)


class Runner:
    async def run_target(self, target_id: int, *, force: bool = False) -> CollectionResult:
        assert force
        return CollectionResult(target_id=target_id, crawl_run_id=uuid4())


@pytest.mark.asyncio
async def test_configure_target_changes_url_without_changing_id() -> None:
    store = InMemoryMonitoringStore()
    service = CollectionQueryService(uow_factory=store, monitoring=Runner())
    created = await service.configure_target(
        ConfigureTargetRequest(
            url="https://example.com",
        )
    )
    updated = await service.configure_target(
        ConfigureTargetRequest(
            target_id=created.id,
            enabled=False,
            url="https://example.com/another",
        )
    )

    assert updated.id == created.id
    assert updated.url == "https://example.com/another"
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
