from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from crawling_mcp.adapters.outbound.extraction.articles import ArticleExtractorRegistry
from crawling_mcp.adapters.outbound.persistence.monitoring_memory import InMemoryMonitoringStore
from crawling_mcp.application.article_collection_service import (
    ArticleCollectionService,
    IncompleteCollectionError,
)
from crawling_mcp.domain.articles import ArticleCandidate
from crawling_mcp.domain.models import CrawlExecution, CrawlRequest, CrawlResult, PageSnapshot
from crawling_mcp.domain.monitoring import CrawlTargetCreate


class FakeExtractor:
    name = "fake"

    def __init__(self, candidates: list[ArticleCandidate]) -> None:
        self.candidates = candidates

    async def extract_articles(self, snapshot: PageSnapshot) -> list[ArticleCandidate]:
        del snapshot
        return list(self.candidates)


class FakeRunner:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.fail: set[str] = set()

    async def crawl_site(
        self, request: CrawlRequest, *, execution: CrawlExecution | None = None
    ) -> CrawlResult:
        self.calls.append(request.start_url)
        if request.start_url in self.fail:
            raise TimeoutError
        assert execution is not None and execution.page_handler is not None
        await execution.page_handler(PageSnapshot(url=request.start_url, html="<html></html>"), [])
        return CrawlResult(
            job_id=execution.job_id,
            start_url=request.start_url,
            visited_pages=1,
            succeeded_pages=1,
        )


class BlockingRunner(FakeRunner):
    def __init__(self) -> None:
        super().__init__()
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def crawl_site(
        self, request: CrawlRequest, *, execution: CrawlExecution | None = None
    ) -> CrawlResult:
        self.started.set()
        await self.release.wait()
        return await super().crawl_site(request, execution=execution)


class PartialFailureRunner(FakeRunner):
    async def crawl_site(
        self, request: CrawlRequest, *, execution: CrawlExecution | None = None
    ) -> CrawlResult:
        result = await super().crawl_site(request, execution=execution)
        return result.model_copy(update={"failed_pages": 1})


class MutableClock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def __call__(self) -> datetime:
        return self.value


def candidate(url: str, published_at: datetime | None, content: str = "본문") -> ArticleCandidate:
    return ArticleCandidate(
        url=url,
        title="기사",
        content=content,
        published_at=published_at,
    )


def service(
    store: InMemoryMonitoringStore,
    runner: FakeRunner,
    clock: MutableClock,
    candidates: list[ArticleCandidate],
    collection_interval_seconds: int = 300,
) -> ArticleCollectionService:
    return ArticleCollectionService(
        crawler=runner,
        article_extractors=ArticleExtractorRegistry(default=FakeExtractor(candidates)),
        uow_factory=store,
        clock=clock,
        collection_interval_seconds=collection_interval_seconds,
    )


@pytest.mark.asyncio
async def test_collects_only_in_window_and_records_attempt() -> None:
    created_at = datetime(2026, 8, 10, 1, 0, tzinfo=UTC)
    now = created_at + timedelta(minutes=10)
    clock = MutableClock(now)
    store = InMemoryMonitoringStore()
    async with store() as uow:
        target = await uow.targets.create(
            CrawlTargetCreate(
                url="https://example.com/news",
            )
        )
        await uow.targets.save(target.model_copy(update={"last_crawled_at": created_at}))
    candidates = [
        candidate("https://example.com/new?utm_source=x", now - timedelta(minutes=1)),
        candidate("https://example.com/too-new", now - timedelta(seconds=10)),
        candidate("https://example.com/no-date", None),
    ]

    result = await service(store, FakeRunner(), clock, candidates).run_target(target.id, force=True)

    assert result is not None
    assert result.discovered_articles == result.inserted_articles == 1
    assert result.duplicate_articles == 0
    assert [item.url for item in store._articles.values()] == ["https://example.com/new"]
    async with store() as uow:
        stored = await uow.targets.get(target.id)
    assert stored is not None
    assert stored.last_crawled_at == now


@pytest.mark.asyncio
async def test_overlap_reobservation_is_duplicate_and_does_not_update_article() -> None:
    created_at = datetime(2026, 8, 10, 1, 0, tzinfo=UTC)
    clock = MutableClock(created_at + timedelta(minutes=10))
    store = InMemoryMonitoringStore()
    async with store() as uow:
        target = await uow.targets.create(
            CrawlTargetCreate(
                url="https://example.com/news",
            )
        )
        await uow.targets.save(target.model_copy(update={"last_crawled_at": created_at}))
    first_candidate = candidate(
        "https://example.com/article", clock.value - timedelta(minutes=1), "원문"
    )
    first = await service(store, FakeRunner(), clock, [first_candidate]).run_target(
        target.id, force=True
    )
    clock.value += timedelta(minutes=1)
    edited = first_candidate.model_copy(update={"content": "수정 본문"})
    second = await service(store, FakeRunner(), clock, [edited]).run_target(target.id, force=True)

    assert first is not None and first.inserted_articles == 1
    assert second is not None and second.duplicate_articles == 1
    assert len(store._articles) == 1
    assert next(iter(store._articles.values())).content == "원문"


@pytest.mark.asyncio
async def test_manual_runs_do_not_overlap() -> None:
    now = datetime(2026, 8, 10, 1, 10, tzinfo=UTC)
    clock = MutableClock(now)
    store = InMemoryMonitoringStore()
    runner = BlockingRunner()
    async with store() as uow:
        target = await uow.targets.create(CrawlTargetCreate(url="https://example.com/news"))
    collection = service(store, runner, clock, [])
    first = asyncio.create_task(collection.run_target(target.id, force=True))
    await runner.started.wait()

    second = await collection.run_target(target.id, force=True)
    runner.release.set()

    assert second is None
    assert await first is not None


@pytest.mark.asyncio
async def test_failed_target_waits_for_the_common_interval() -> None:
    now = datetime(2026, 8, 10, 1, 10, tzinfo=UTC)
    clock = MutableClock(now)
    store = InMemoryMonitoringStore()
    runner = FakeRunner()
    async with store() as uow:
        target = await uow.targets.create(CrawlTargetCreate(url="https://example.com/fail"))
    runner.fail.add(target.url)

    collection = service(store, runner, clock, [], collection_interval_seconds=600)
    assert await collection.run_due_targets(batch_size=1) == []

    async with store() as uow:
        stored = await uow.targets.get(target.id)
    assert stored is not None
    assert stored.last_crawled_at == now

    runner.fail.clear()
    clock.value += timedelta(seconds=599)
    assert await collection.run_due_targets(batch_size=1) == []
    clock.value += timedelta(seconds=1)
    retried = await collection.run_due_targets(batch_size=1)

    assert [result.target_id for result in retried] == [target.id]
    assert runner.calls == [target.url, target.url]
    async with store() as uow:
        stored = await uow.targets.get(target.id)
    assert stored is not None
    assert stored.last_crawled_at == clock.value

    clock.value += timedelta(seconds=599)
    assert await collection.run_due_targets(batch_size=1) == []
    clock.value += timedelta(seconds=1)
    assert [result.target_id for result in await collection.run_due_targets(batch_size=1)] == [
        target.id
    ]


@pytest.mark.asyncio
async def test_partial_page_failure_records_attempt() -> None:
    now = datetime(2026, 8, 10, 1, 10, tzinfo=UTC)
    clock = MutableClock(now)
    store = InMemoryMonitoringStore()
    async with store() as uow:
        target = await uow.targets.create(CrawlTargetCreate(url="https://example.com/partial"))

    with pytest.raises(IncompleteCollectionError) as failure:
        await service(store, PartialFailureRunner(), clock, []).run_target(target.id, force=True)

    async with store() as uow:
        stored = await uow.targets.get(target.id)
    assert stored is not None and stored.last_crawled_at == now
    assert failure.value.failed_pages == 1


@pytest.mark.asyncio
async def test_cancelled_crawl_releases_target_without_finishing_attempt() -> None:
    now = datetime(2026, 8, 10, 1, 10, tzinfo=UTC)
    clock = MutableClock(now)
    store = InMemoryMonitoringStore()
    async with store() as uow:
        target = await uow.targets.create(CrawlTargetCreate(url="https://example.com/news"))
    runner = BlockingRunner()
    collection = service(store, runner, clock, [])
    active = asyncio.create_task(collection.run_target(target.id, force=True))
    await runner.started.wait()
    active.cancel()
    with pytest.raises(asyncio.CancelledError):
        await active
    async with store() as uow:
        stored = await uow.targets.get(target.id)
    assert stored is not None and stored.last_crawled_at is None
    assert await service(store, FakeRunner(), clock, []).run_target(target.id) is not None
