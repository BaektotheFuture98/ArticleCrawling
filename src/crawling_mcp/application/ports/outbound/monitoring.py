from __future__ import annotations

import builtins
from datetime import datetime
from types import TracebackType
from typing import Protocol
from uuid import UUID

from crawling_mcp.domain.articles import (
    Article,
    ArticleCandidate,
    ArticleInsertResult,
)
from crawling_mcp.domain.models import CrawlExecution, CrawlRequest, CrawlResult
from crawling_mcp.domain.monitoring import (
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

    async def get(self, target_id: UUID, *, for_update: bool = False) -> CrawlTarget | None:
        """Fetch a target, optionally locking it until the unit of work ends."""
        ...

    async def list(
        self, *, enabled: bool | None = None, limit: int = 100
    ) -> builtins.list[CrawlTarget]: ...

    async def save(self, target: CrawlTarget) -> CrawlTarget: ...

    async def claim_due(
        self,
        *,
        now: datetime,
        limit: int,
        lease_owner: str,
        lease_seconds: int,
    ) -> builtins.list[CrawlTarget]: ...

    async def claim(
        self,
        target_id: UUID,
        *,
        now: datetime,
        lease_owner: str,
        lease_seconds: int,
        force: bool,
    ) -> CrawlTarget | None: ...

    async def renew_lease(
        self,
        target_id: UUID,
        *,
        lease_owner: str,
        now: datetime,
        lease_seconds: int,
    ) -> bool: ...

    async def mark_succeeded(
        self,
        target_id: UUID,
        *,
        lease_owner: str,
        crawled_at: datetime,
        next_crawl_at: datetime,
        discovery_watermark_at: datetime,
    ) -> bool: ...

    async def mark_failed(
        self,
        target_id: UUID,
        *,
        lease_owner: str,
        failed_at: datetime,
        error: str,
        next_retry_at: datetime,
    ) -> bool: ...


class ArticleRepository(Protocol):
    async def get_by_id(self, article_id: UUID) -> Article | None: ...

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
