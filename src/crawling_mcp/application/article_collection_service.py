from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from urllib.parse import urlsplit
from uuid import uuid4

import structlog

from crawling_mcp.application.ports.outbound.extractor import ArticleExtractorResolver
from crawling_mcp.application.ports.outbound.monitoring import (
    CrawlRunner,
    MonitoringUnitOfWorkFactory,
    TargetClaim,
)
from crawling_mcp.domain.collection import DiscoveryWindowPolicy
from crawling_mcp.domain.models import CrawlExecution, PageItem, PageSnapshot, utc_now
from crawling_mcp.domain.monitoring import CollectionResult
from crawling_mcp.domain.policies import normalize_url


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
        collection_interval_seconds: int = 300,
    ) -> None:
        self._crawler = crawler
        self._article_extractors = article_extractors
        self._uow_factory = uow_factory
        self._clock = clock
        self._window_policy = window_policy or DiscoveryWindowPolicy()
        self._collection_interval = timedelta(seconds=collection_interval_seconds)
        self._log = structlog.get_logger(__name__)

    async def run_target(self, target_id: int, *, force: bool = False) -> CollectionResult | None:
        async with self._uow_factory.claim_target(
            target_id,
            now=self._clock(),
            collection_interval=self._collection_interval,
            force=force,
        ) as claim:
            if claim is None:
                return None
            return await self._run_claimed_target(claim)

    async def _run_claimed_target(self, claim: TargetClaim) -> CollectionResult:
        target = claim.target
        run_id = uuid4()
        window = self._window_policy.calculate(target=target, now=self._clock())

        counters = {"discovered": 0, "inserted": 0, "duplicate": 0}
        extraction_failures = 0
        processed_urls: set[str] = set()
        processed_lock = asyncio.Lock()
        counter_lock = asyncio.Lock()

        async def reserve(url: str) -> bool:
            async with processed_lock:
                if url in processed_urls:
                    return False
                processed_urls.add(url)
                return True

        async def release(url: str) -> None:
            async with processed_lock:
                processed_urls.discard(url)

        async def observe(snapshot: PageSnapshot, items: list[PageItem]) -> None:
            del items
            nonlocal extraction_failures
            domain = (urlsplit(snapshot.url).hostname or "").lower().rstrip(".")
            extractor = self._article_extractors.get(domain)
            try:
                candidates = await extractor.extract_articles(snapshot)
            except Exception as error:
                async with counter_lock:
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
            for candidate in candidates:
                if not window.contains(candidate.published_at):
                    continue
                canonical = normalize_url(candidate.url, remove_tracking=True)
                if not await reserve(canonical):
                    continue
                normalized = candidate.model_copy(update={"url": canonical})
                try:
                    async with self._uow_factory() as uow:
                        await uow.lock_article(canonical)
                        await claim.ensure_active()
                        insertion = await uow.articles.insert_or_get(normalized)
                        await uow.commit()
                except Exception:
                    await release(canonical)
                    raise
                async with counter_lock:
                    counters["discovered"] += 1
                    counters["inserted" if insertion.inserted else "duplicate"] += 1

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
            crawl_result = await self._crawler.crawl_site(
                target.to_crawl_request(), execution=execution
            )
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
                failed_pages=getattr(error, "failed_pages", None),
            )
            await claim.finish(completed_at=self._clock())
            raise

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
            **result.model_dump(),
        )
        return result

    async def run_due_targets(self, *, batch_size: int) -> list[CollectionResult]:
        results: list[CollectionResult] = []
        for _ in range(batch_size):
            async with self._uow_factory.claim_target(
                now=self._clock(),
                collection_interval=self._collection_interval,
            ) as claim:
                if claim is None:
                    break
                try:
                    results.append(await self._run_claimed_target(claim))
                except Exception:
                    continue
        return results
