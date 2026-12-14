from __future__ import annotations

import builtins
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from types import TracebackType
from typing import Protocol

from article_crawler.models.articles import (
    Article,
    ArticleCandidate,
    ArticleInsertResult,
)
from article_crawler.models.models import CrawlExecution, CrawlRequest, CrawlResult
from article_crawler.models.monitoring import (
    CrawlTarget,
    CrawlTargetCreate,
)


class CrawlRunner(Protocol):
    async def crawl_site(
        self, request: CrawlRequest, *, execution: CrawlExecution | None = None
    ) -> CrawlResult: ...


class TargetRepository(Protocol):
    async def create(self, target: CrawlTargetCreate) -> CrawlTarget: ...

    async def create_or_get(self, target: CrawlTargetCreate) -> CrawlTarget: ...

    async def get(self, target_id: int, *, for_update: bool = False) -> CrawlTarget | None:
        """Fetch a target, optionally locking it until the unit of work ends."""
        ...

    async def list(
        self, *, enabled: bool | None = None, limit: int = 100
    ) -> builtins.list[CrawlTarget]: ...

    async def list_enabled_ids(self) -> builtins.list[int]: ...

    async def save(self, target: CrawlTarget) -> CrawlTarget: ...


class TargetClaim(Protocol):
    @property
    def target(self) -> CrawlTarget: ...

    async def ensure_active(self) -> None: ...

    async def finish(self, *, completed_at: datetime) -> None: ...


class ArticleRepository(Protocol):
    async def get_by_url(self, canonical_url: str) -> Article | None: ...

    async def insert_new(self, candidates: list[ArticleCandidate]) -> int:
        """Insert only previously unseen URLs under caller-held URL locks."""
        ...

    async def insert_or_get(self, candidate: ArticleCandidate) -> ArticleInsertResult: ...

    async def close(self) -> None: ...


class MonitoringUnitOfWork(Protocol):
    targets: TargetRepository
    articles: ArticleRepository

    async def __aenter__(self) -> MonitoringUnitOfWork: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool | None: ...

    async def commit(self) -> None: ...

    async def lock_article(self, canonical_url: str) -> None: ...


class MonitoringUnitOfWorkFactory(Protocol):
    def __call__(self) -> MonitoringUnitOfWork: ...

    def claim_target(self, target_id: int) -> AbstractAsyncContextManager[TargetClaim | None]: ...
