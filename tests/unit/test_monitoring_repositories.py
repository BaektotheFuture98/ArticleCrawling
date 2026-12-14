from __future__ import annotations

from datetime import UTC, datetime

import pytest

from article_crawler.models.articles import ArticleCandidate
from article_crawler.models.monitoring import CrawlTargetCreate
from article_crawler.repositories.monitoring_memory import InMemoryMonitoringStore


@pytest.mark.asyncio
async def test_claim_is_exclusive_and_cannot_finish_after_closing() -> None:
    store = InMemoryMonitoringStore()
    now = datetime(2026, 8, 10, 1, 0, tzinfo=UTC)
    async with store() as uow:
        target = await uow.targets.create(CrawlTargetCreate(url="https://example.com/new"))
        disabled = await uow.targets.create(
            CrawlTargetCreate(url="https://example.com/disabled", enabled=False)
        )

    async with store.claim_target(target.id) as first:
        assert first is not None and first.target.id == target.id
        async with store.claim_target(target.id) as other:
            assert other is None
    with pytest.raises(RuntimeError, match="target claim is closed"):
        await first.finish(completed_at=now)

    async with store.claim_target(target.id) as second:
        assert second is not None and second.target.id == target.id
        await second.finish(completed_at=now)
    async with store.claim_target(disabled.id) as skipped:
        assert skipped is None
    async with store() as uow:
        stored = await uow.targets.get(target.id)
    assert stored is not None and stored.last_crawled_at == now


@pytest.mark.asyncio
async def test_insert_or_get_reuses_article_identity_for_one_url() -> None:
    store = InMemoryMonitoringStore()
    candidate = ArticleCandidate(
        publisher="예시신문", canonical_url="https://example.com/a", ar_title="A", ar_content="body"
    )

    async with store() as uow:
        first = await uow.articles.insert_or_get(candidate)
        second = await uow.articles.insert_or_get(
            candidate.model_copy(update={"ar_content": "a concurrent candidate"})
        )

    assert first.inserted
    assert not second.inserted
    assert first.article.canonical_url == second.article.canonical_url
    assert len(store._articles) == 1
    assert second.article.ar_content == "body"
