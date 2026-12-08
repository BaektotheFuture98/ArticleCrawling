from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from crawling_mcp.adapters.outbound.persistence.monitoring_memory import InMemoryMonitoringStore
from crawling_mcp.domain.articles import ArticleCandidate
from crawling_mcp.domain.monitoring import CrawlTargetCreate


@pytest.mark.asyncio
async def test_target_crud_due_claim_and_manual_lease() -> None:
    store = InMemoryMonitoringStore()
    now = datetime(2026, 8, 10, 1, 0, tzinfo=UTC)
    async with store() as uow:
        due = await uow.targets.create(
            CrawlTargetCreate(url="https://example.com/due", interval_seconds=60)
        )
        await uow.targets.create(
            CrawlTargetCreate(
                url="https://example.com/disabled", interval_seconds=60, enabled=False
            )
        )
        claimed = await uow.targets.claim_due(
            now=now, limit=10, lease_owner="worker-1", lease_seconds=30
        )
    assert [item.id for item in claimed] == [due.id]

    async with store() as uow:
        assert (
            await uow.targets.claim(
                due.id,
                now=now,
                lease_owner="manual",
                lease_seconds=30,
                force=True,
            )
            is None
        )
        reclaimed = await uow.targets.claim(
            due.id,
            now=now + timedelta(seconds=30),
            lease_owner="manual",
            lease_seconds=30,
            force=True,
        )
    assert reclaimed is not None and reclaimed.lease_owner == "manual"


@pytest.mark.asyncio
async def test_stale_lease_owner_cannot_renew_or_finalize_target() -> None:
    store = InMemoryMonitoringStore()
    now = datetime(2026, 8, 10, 1, 0, tzinfo=UTC)
    async with store() as uow:
        target = await uow.targets.create(
            CrawlTargetCreate(url="https://example.com/leased", interval_seconds=60)
        )
        first = await uow.targets.claim(
            target.id,
            now=now,
            lease_owner="worker-a",
            lease_seconds=30,
            force=True,
        )
    assert first is not None
    expired_at = now + timedelta(seconds=31)
    async with store() as uow:
        second = await uow.targets.claim(
            target.id,
            now=expired_at,
            lease_owner="worker-b",
            lease_seconds=30,
            force=True,
        )
        assert second is not None
        assert not await uow.targets.renew_lease(
            target.id,
            lease_owner="worker-a",
            now=expired_at,
            lease_seconds=30,
        )
        assert not await uow.targets.mark_succeeded(
            target.id,
            lease_owner="worker-a",
            crawled_at=expired_at,
            next_crawl_at=expired_at + timedelta(seconds=60),
            discovery_watermark_at=expired_at,
        )
        assert not await uow.targets.mark_failed(
            target.id,
            lease_owner="worker-a",
            failed_at=expired_at,
            error="stale",
            next_retry_at=expired_at + timedelta(seconds=30),
        )
        assert await uow.targets.renew_lease(
            target.id,
            lease_owner="worker-b",
            now=expired_at,
            lease_seconds=30,
        )
        assert await uow.targets.mark_succeeded(
            target.id,
            lease_owner="worker-b",
            crawled_at=expired_at,
            next_crawl_at=expired_at + timedelta(seconds=60),
            discovery_watermark_at=expired_at,
        )
        stored = await uow.targets.get(target.id)
    assert stored is not None and stored.lease_owner is None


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
