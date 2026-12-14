from __future__ import annotations

import asyncio
import time
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from hashlib import sha256
from urllib.parse import urlsplit
from uuid import uuid4

import structlog

from article_crawler.models.articles import ArticleCandidate
from article_crawler.models.collection import CollectionWindow, DiscoveryWindowPolicy
from article_crawler.models.models import CrawlExecution, PageItem, PageSnapshot, utc_now
from article_crawler.models.monitoring import (
    CollectionBatchResult,
    CollectionFailure,
    CollectionResult,
)
from article_crawler.protocols.extractor import ArticleExtractorResolver
from article_crawler.protocols.monitoring import (
    CrawlRunner,
    MonitoringUnitOfWorkFactory,
    TargetClaim,
)


class IncompleteCollectionError(RuntimeError):
    """Raised when any page or extraction failed inside a discovery window."""

    def __init__(self, failed_pages: int) -> None:
        super().__init__(f"collection had {failed_pages} failed page(s)")
        self.failed_pages = failed_pages


class ArticleCollectionService:
    """Collect newly published articles through an owner-fenced discovery window."""

    def __init__(
        self,
        *,
        crawler: CrawlRunner,
        article_extractors: ArticleExtractorResolver,
        uow_factory: MonitoringUnitOfWorkFactory,
        clock: Callable[[], datetime] = utc_now,
        window_policy: DiscoveryWindowPolicy | None = None,
    ) -> None:
        self._crawler = crawler
        self._article_extractors = article_extractors
        self._uow_factory = uow_factory
        self._clock = clock
        self._window_policy = window_policy or DiscoveryWindowPolicy()
        self._log = structlog.get_logger(__name__)

    async def run_all_targets(self) -> CollectionBatchResult:
        async with self._uow_factory() as uow:
            target_ids = await uow.targets.list_enabled_ids()

        batch = CollectionBatchResult()
        for target_id in target_ids:
            try:
                result = await self.run_target(target_id)
            except Exception as error:
                batch.failed.append(
                    CollectionFailure(target_id=target_id, error_type=type(error).__name__)
                )
                continue
            if result is None:
                batch.skipped_target_ids.append(target_id)
            else:
                batch.completed.append(result)
        return batch

    async def run_target(self, target_id: int) -> CollectionResult | None:
        async with self._uow_factory.claim_target(target_id) as claim:
            if claim is None:
                return None
            return await self._run_claimed_target(claim)

    async def replay(self, target_id: int, window: CollectionWindow) -> CollectionResult:
        """Revisit the registered source without moving the scheduled attempt cursor."""
        async with self._uow_factory.claim_target(target_id) as claim:
            if claim is None:
                raise RuntimeError("target is disabled or already being collected")
            return await self._run_claimed_target(claim, window)

    async def _run_claimed_target(
        self, claim: TargetClaim, replay: CollectionWindow | None = None
    ) -> CollectionResult:
        target = claim.target
        run_id = uuid4()
        window = replay or self._window_policy.calculate(target=target, now=self._clock())

        counters = {"discovered": 0, "inserted": 0, "duplicate": 0}
        quality: Counter[str] = Counter()
        extraction_failures = 0
        pending: dict[str, ArticleCandidate] = {}
        seen: set[str] = set()
        fingerprints: set[bytes] = set()
        write_lock = asyncio.Lock()

        async def flush() -> None:
            async with write_lock:
                if not pending:
                    return
                batch = list(pending.values())
                pending.clear()
                async with self._uow_factory() as uow:
                    # Consistent lock order when different targets share several URLs.
                    for url in sorted(item.canonical_url for item in batch):
                        await uow.lock_article(url)
                    await claim.ensure_active()
                    inserted = await uow.articles.insert_new(batch)
                    await uow.commit()
                counters["discovered"] += len(batch)
                counters["inserted"] += inserted
                counters["duplicate"] += len(batch) - inserted

        async def observe(snapshot: PageSnapshot, items: list[PageItem]) -> None:
            del items
            nonlocal extraction_failures
            domain = (urlsplit(snapshot.url).hostname or "").lower().rstrip(".")
            extractor = self._article_extractors.get(domain)
            try:
                candidates = await extractor.extract_articles(snapshot)
            except Exception as error:
                extraction_failures += 1
                self._log.warning(
                    "article_extraction_failed",
                    target_id=str(target.id),
                    crawl_run_id=str(run_id),
                    url=snapshot.url,
                    extractor=extractor.name,
                    error_type=type(error).__name__,
                )
                return
            if not candidates:
                quality["pages_without_candidate"] += 1
            for candidate in candidates:
                quality["candidates"] += 1
                for field in ("published_at", "category", "subcategory", "reporter"):
                    if getattr(candidate, field) is None:
                        quality["missing_" + field] += 1
                if not window.contains(candidate.published_at):
                    continue
                publisher = candidate.publisher or target.publisher
                if not publisher or not publisher.strip():
                    quality["missing_publisher"] += 1
                    extraction_failures += 1
                    self._log.warning(
                        "article_publisher_missing",
                        target_id=str(target.id),
                        url=candidate.canonical_url,
                    )
                    continue
                canonical = candidate.canonical_url
                if canonical in seen:
                    continue
                seen.add(canonical)
                # Identical text can be syndicated. Only canonical URLs determine identity.
                fingerprint = sha256(" ".join(candidate.ar_content.split()).encode()).digest()
                if fingerprint in fingerprints:
                    quality["repeated_body"] += 1
                fingerprints.add(fingerprint)
                pending[canonical] = candidate.model_copy(update={"publisher": publisher})
                if len(pending) >= 20:
                    await flush()

        execution = CrawlExecution(
            job_id=run_id,
            persist_result=False,
            collect_items=False,
            page_handler=observe,
        )
        timer = time.perf_counter()
        self._log.info(
            "article_collection_started",
            target_id=str(target.id),
            crawl_run_id=str(run_id),
            window_start=window.start.isoformat(),
            window_end=window.end.isoformat(),
        )
        try:
            try:
                crawl_result = await self._crawler.crawl_site(
                    target.to_crawl_request(), execution=execution
                )
            finally:
                await flush()
            failed_pages = crawl_result.failed_pages + extraction_failures
            if failed_pages:
                raise IncompleteCollectionError(failed_pages)
        except Exception as error:
            self._log.error(
                "article_collection_failed",
                target_id=str(target.id),
                crawl_run_id=str(run_id),
                duration=time.perf_counter() - timer,
                error_type=type(error).__name__,
                quality=dict(quality),
                inserted_articles=counters["inserted"],
                failed_pages=getattr(error, "failed_pages", None),
            )
            if replay is None:
                await claim.finish(completed_at=self._clock())
            raise

        if replay is None:
            await claim.finish(completed_at=self._clock())
        result = CollectionResult(
            target_id=target.id,
            crawl_run_id=run_id,
            visited_pages=crawl_result.visited_pages,
            discovered_articles=counters["discovered"],
            inserted_articles=counters["inserted"],
            duplicate_articles=counters["duplicate"],
            failed_pages=failed_pages,
        )
        self._log.info(
            "article_collection_completed",
            duration=time.perf_counter() - timer,
            quality=dict(quality),
            **result.model_dump(),
        )
        return result
