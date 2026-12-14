from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from article_crawler.models.articles import ArticleCandidate
from article_crawler.models.monitoring import (
    CollectionResult,
    ConfigureTargetRequest,
)
from article_crawler.repositories.monitoring_memory import InMemoryMonitoringStore
from article_crawler.target_commands import CollectionQueryService


class Runner:
    async def run_target(self, target_id: int) -> CollectionResult:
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
                publisher="예시신문",
                canonical_url="https://example.com/a",
                ar_title="A",
                ar_content="large body",
                published_at=now,
            )
        )

    detail = await service.get_article(insertion.article.canonical_url)

    assert detail is not None and detail.ar_content == "large body"
