from __future__ import annotations

import asyncio
import builtins
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from itertools import count
from types import TracebackType

from article_crawler.models.articles import (
    Article,
    ArticleCandidate,
    ArticleInsertResult,
)
from article_crawler.models.monitoring import CrawlTarget, CrawlTargetCreate


class _Targets:
    def __init__(self, store: InMemoryMonitoringStore) -> None:
        self._store = store

    async def create(self, value: CrawlTargetCreate) -> CrawlTarget:
        if any(item.url == value.url for item in self._store._targets.values()):
            raise ValueError("target URL already exists")
        target = CrawlTarget(id=next(self._store._target_ids), **value.model_dump())
        self._store._targets[target.id] = target
        return target.model_copy(deep=True)

    async def create_or_get(self, value: CrawlTargetCreate) -> CrawlTarget:
        for target in self._store._targets.values():
            if target.url == value.url:
                return target.model_copy(deep=True)
        return await self.create(value)

    async def get(self, target_id: int, *, for_update: bool = False) -> CrawlTarget | None:
        target = self._store._targets.get(target_id)
        return target.model_copy(deep=True) if target else None

    async def list(
        self, *, enabled: bool | None = None, limit: int = 100
    ) -> builtins.list[CrawlTarget]:
        values = [
            item
            for item in self._store._targets.values()
            if enabled is None or item.enabled is enabled
        ]
        values.sort(key=lambda item: item.id)
        return [item.model_copy(deep=True) for item in values[:limit]]

    async def list_enabled_ids(self) -> builtins.list[int]:
        return sorted(item.id for item in self._store._targets.values() if item.enabled)

    async def save(self, target: CrawlTarget) -> CrawlTarget:
        self._store._targets[target.id] = target.model_copy(deep=True)
        return target.model_copy(deep=True)


class _TargetClaim:
    def __init__(self, store: InMemoryMonitoringStore, target: CrawlTarget) -> None:
        self._store = store
        self.target = target.model_copy(deep=True)
        self.active = True

    async def ensure_active(self) -> None:
        if not self.active:
            raise RuntimeError("target claim is closed")

    async def finish(self, *, completed_at: datetime) -> None:
        async with self._store:
            await self.ensure_active()
            current = self._store._targets[self.target.id]
            self._store._targets[current.id] = current.model_copy(
                update={"last_crawled_at": completed_at}
            )
            self.active = False


class _Articles:
    def __init__(self, store: InMemoryMonitoringStore) -> None:
        self._store = store

    async def close(self) -> None:
        return None

    async def get_by_url(self, canonical_url: str) -> Article | None:
        article = self._store._articles.get(canonical_url)
        return article.model_copy(deep=True) if article else None

    async def insert_new(self, candidates: list[ArticleCandidate]) -> int:
        count = 0
        for candidate in candidates:
            if (await self.insert_or_get(candidate)).inserted:
                count += 1
        return count

    async def insert_or_get(self, candidate: ArticleCandidate) -> ArticleInsertResult:
        existing = self._store._articles.get(candidate.canonical_url)
        if existing is not None:
            return ArticleInsertResult(article=existing.model_copy(deep=True), inserted=False)
        article = Article.for_insert(candidate)
        self._store._articles[article.canonical_url] = article
        return ArticleInsertResult(article=article.model_copy(deep=True), inserted=True)


class InMemoryMonitoringStore:
    """Concurrency-safe monitoring UoW for the in-memory repository."""

    def __init__(self) -> None:
        self._targets: dict[int, CrawlTarget] = {}
        self._target_ids = count(1)
        self._claimed_targets: set[int] = set()
        self._articles: dict[str, Article] = {}
        self._lock = asyncio.Lock()
        self.targets = _Targets(self)
        self.articles = _Articles(self)

    def __call__(self) -> InMemoryMonitoringStore:
        return self

    async def __aenter__(self) -> InMemoryMonitoringStore:
        await self._lock.acquire()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._lock.release()

    @asynccontextmanager
    async def claim_target(self, target_id: int) -> AsyncIterator[_TargetClaim | None]:
        async with self:
            target = self._targets.get(target_id)
            if target is None:
                raise KeyError(f"unknown crawl target: {target_id}")
            claim = None
            if target.enabled and target_id not in self._claimed_targets:
                claim = _TargetClaim(self, target)
                self._claimed_targets.add(target_id)
        try:
            yield claim
        finally:
            if claim is not None:
                claim.active = False
                self._claimed_targets.remove(claim.target.id)

    async def lock_article(self, canonical_url: str) -> None:
        # The unit of work already holds the store lock.
        return None

    async def commit(self) -> None:
        return None

    async def close(self) -> None:
        return None
