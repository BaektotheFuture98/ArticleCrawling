from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from article_crawler.extractors.articles import ArticleExtractorRegistry
from article_crawler.models.articles import ArticleCandidate
from article_crawler.models.models import CrawlExecution, CrawlRequest, CrawlResult, PageSnapshot
from article_crawler.models.monitoring import CrawlTargetCreate
from article_crawler.pipeline import (
    ArticleCollectionService,
    IncompleteCollectionError,
)
from article_crawler.repositories.monitoring_memory import InMemoryMonitoringStore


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
        publisher="예시신문",
        canonical_url=url,
        ar_title="기사",
        ar_content=content,
        published_at=published_at,
    )


def service(
    store: InMemoryMonitoringStore,
    runner: FakeRunner,
    clock: MutableClock,
    candidates: list[ArticleCandidate],
) -> ArticleCollectionService:
    return ArticleCollectionService(
        crawler=runner,
        article_extractors=ArticleExtractorRegistry(default=FakeExtractor(candidates)),
        uow_factory=store,
        clock=clock,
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

    result = await service(store, FakeRunner(), clock, candidates).run_target(target.id)

    assert result is not None
    assert result.discovered_articles == result.inserted_articles == 1
    assert result.duplicate_articles == 0
    assert [item.canonical_url for item in store._articles.values()] == ["https://example.com/new"]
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
    first = await service(store, FakeRunner(), clock, [first_candidate]).run_target(target.id)
    clock.value += timedelta(minutes=1)
    edited = first_candidate.model_copy(update={"ar_content": "수정 본문"})
    second = await service(store, FakeRunner(), clock, [edited]).run_target(target.id)

    assert first is not None and first.inserted_articles == 1
    assert second is not None and second.duplicate_articles == 1
    assert len(store._articles) == 1
    assert next(iter(store._articles.values())).ar_content == "원문"


@pytest.mark.asyncio
async def test_manual_runs_do_not_overlap() -> None:
    now = datetime(2026, 8, 10, 1, 10, tzinfo=UTC)
    clock = MutableClock(now)
    store = InMemoryMonitoringStore()
    runner = BlockingRunner()
    async with store() as uow:
        target = await uow.targets.create(CrawlTargetCreate(url="https://example.com/news"))
    collection = service(store, runner, clock, [])
    first = asyncio.create_task(collection.run_target(target.id))
    await runner.started.wait()

    second = await collection.run_target(target.id)
    runner.release.set()

    assert second is None
    assert await first is not None


@pytest.mark.asyncio
async def test_batch_attempts_all_enabled_targets_once_and_reports_failures_and_locks() -> None:
    now = datetime(2026, 8, 10, 1, 10, tzinfo=UTC)
    store = InMemoryMonitoringStore()
    runner = FakeRunner()
    async with store() as uow:
        targets = [
            await uow.targets.create(CrawlTargetCreate(url=f"https://example.com/{index}"))
            for index in range(103)
        ]
        await uow.targets.create(
            CrawlTargetCreate(url="https://example.com/disabled", enabled=False)
        )
    failing, locked, *remaining = targets
    runner.fail.add(failing.url)
    collection = service(store, runner, MutableClock(now), [])

    async with store.claim_target(locked.id):
        batch = await collection.run_all_targets()

    assert [result.target_id for result in batch.completed] == [target.id for target in remaining]
    assert [(failure.target_id, failure.error_type) for failure in batch.failed] == [
        (failing.id, "TimeoutError")
    ]
    assert batch.skipped_target_ids == [locked.id]
    assert runner.calls == [failing.url, *(target.url for target in remaining)]

    runner.fail.clear()
    next_batch = await collection.run_all_targets()
    assert [result.target_id for result in next_batch.completed] == [
        target.id for target in targets
    ]


@pytest.mark.asyncio
async def test_partial_page_failure_records_attempt() -> None:
    now = datetime(2026, 8, 10, 1, 10, tzinfo=UTC)
    clock = MutableClock(now)
    store = InMemoryMonitoringStore()
    async with store() as uow:
        target = await uow.targets.create(CrawlTargetCreate(url="https://example.com/partial"))

    with pytest.raises(IncompleteCollectionError) as failure:
        await service(store, PartialFailureRunner(), clock, []).run_target(target.id)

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
    active = asyncio.create_task(collection.run_target(target.id))
    await runner.started.wait()
    active.cancel()
    with pytest.raises(asyncio.CancelledError):
        await active
    async with store() as uow:
        stored = await uow.targets.get(target.id)
    assert stored is not None and stored.last_crawled_at is None
    assert await service(store, FakeRunner(), clock, []).run_target(target.id) is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("publisher", ["등록신문", None])
async def test_resolve_required_publisher_before_insert(publisher: str | None) -> None:
    store = InMemoryMonitoringStore()
    clock = MutableClock(datetime(2026, 8, 17, 3, tzinfo=UTC))
    async with store() as uow:
        target = await uow.targets.create(
            CrawlTargetCreate(url="https://example.com/feed", publisher=publisher)
        )
    item = candidate("https://example.com/story", clock.value - timedelta(minutes=1)).model_copy(
        update={"publisher": None}
    )
    runner = service(store, FakeRunner(), clock, [item])
    if publisher is None:
        with pytest.raises(IncompleteCollectionError):
            await runner.run_target(target.id)
        assert not store._articles
    else:
        await runner.run_target(target.id)
        assert store._articles[item.canonical_url].publisher == publisher


@pytest.mark.asyncio
async def test_replay_locks_sorted_batches_and_preserves_cursor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from article_crawler.models.collection import CollectionWindow

    store = InMemoryMonitoringStore()
    now = datetime(2026, 8, 10, 12, tzinfo=UTC)
    start = now - timedelta(days=1)
    window = CollectionWindow(start=start, end=start + timedelta(hours=1))
    async with store() as uow:
        target = await uow.targets.create(CrawlTargetCreate(url="https://example.org/feed"))
        await uow.targets.save(target.model_copy(update={"last_crawled_at": now}))
    items = [candidate(f"https://example.org/article/{i}", start) for i in reversed(range(23))]
    items.extend([items[0], candidate("https://example.org/out", window.end)])
    locks: list[str] = []

    async def record(url: str) -> None:
        locks.append(url)

    monkeypatch.setattr(store, "lock_article", record)
    svc = service(store, FakeRunner(), MutableClock(now + timedelta(minutes=10)), items)
    result = await svc.replay(target.id, window)
    assert result.inserted_articles == 23 and len(locks) == 23
    assert locks[:20] == sorted(locks[:20]) and locks[20:] == sorted(locks[20:])
    assert (await svc.replay(target.id, window)).duplicate_articles == 23
    async with store() as uow:
        state = await uow.targets.get(target.id)
        assert state and state.last_crawled_at == now
