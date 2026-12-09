from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from crawling_mcp.adapters.outbound.persistence.monitoring_memory import InMemoryMonitoringStore
from crawling_mcp.domain.articles import ArticleCandidate
from crawling_mcp.domain.monitoring import CrawlTargetCreate


@pytest.mark.asyncio
async def test_claim_is_exclusive_and_cannot_finish_after_closing() -> None:
    store = InMemoryMonitoringStore()
    now = datetime(2026, 8, 10, 1, 0, tzinfo=UTC)
    interval = timedelta(minutes=5)
    async with store() as uow:
        target = await uow.targets.create(CrawlTargetCreate(url="https://example.com/new"))
        await uow.targets.create(
            CrawlTargetCreate(url="https://example.com/disabled", enabled=False)
        )

    async with store.claim_target(now=now, collection_interval=interval) as first:
        assert first is not None and first.target.id == target.id
        async with store.claim_target(
            target.id, now=now, collection_interval=interval, force=True
        ) as other:
            assert other is None
    with pytest.raises(RuntimeError, match="target claim is closed"):
        await first.finish(completed_at=now)

    async with store.claim_target(now=now, collection_interval=interval) as second:
        assert second is not None and second.target.id == target.id
        await second.finish(completed_at=now)
    async with store.claim_target(now=now, collection_interval=interval) as off_schedule:
        assert off_schedule is None
    async with store() as uow:
        stored = await uow.targets.get(target.id)
    assert stored is not None and stored.last_crawled_at == now


@pytest.mark.asyncio
async def test_insert_or_get_reuses_article_identity_for_one_url() -> None:
    store = InMemoryMonitoringStore()
    candidate = ArticleCandidate(url="https://example.com/a", title="A", content="body")

    async with store() as uow:
        first = await uow.articles.insert_or_get(candidate)
        second = await uow.articles.insert_or_get(
            candidate.model_copy(update={"content": "a concurrent candidate"})
        )

    assert first.inserted
    assert not second.inserted
    assert first.article.id == second.article.id
    assert len(store._articles) == 1
    assert second.article.content == "body"
