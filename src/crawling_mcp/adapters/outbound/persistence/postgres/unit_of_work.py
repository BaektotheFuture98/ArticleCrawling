from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from types import TracebackType

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from crawling_mcp.adapters.outbound.persistence.postgres.schema import crawl_target
from crawling_mcp.adapters.outbound.persistence.postgres.target_repository import (
    PostgresTargetRepository,
)
from crawling_mcp.application.ports.outbound.monitoring import (
    ArticleRepository,
    TargetRepository,
)
from crawling_mcp.domain.monitoring import CrawlTarget


class PostgresMonitoringUnitOfWork:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        articles: ArticleRepository,
        target_table: sa.Table,
    ) -> None:
        self._sessions = sessions
        self._session: AsyncSession | None = None
        self._target_table = target_table
        self.targets: TargetRepository
        self.articles = articles

    async def __aenter__(self) -> PostgresMonitoringUnitOfWork:
        self._session = self._sessions()
        self.targets = PostgresTargetRepository(self._session, self._target_table)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self._session is None:
            return
        if exc_type is not None:
            await self._session.rollback()
        await self._session.close()
        self._session = None

    async def commit(self) -> None:
        if self._session is None:
            raise RuntimeError("unit of work is not active")
        await self._session.commit()

    async def lock_article(self, canonical_url: str) -> None:
        if self._session is None:
            raise RuntimeError("unit of work is not active")
        await self._session.execute(
            sa.select(sa.func.pg_advisory_xact_lock(sa.func.hashtextextended(canonical_url, 0)))
        )


class _TargetClaim:
    def __init__(
        self, session: AsyncSession, repository: PostgresTargetRepository, target: CrawlTarget
    ) -> None:
        self._session = session
        self._repository = repository
        self._lock = asyncio.Lock()
        self.target = target

    async def ensure_active(self) -> None:
        async with self._lock:
            if not self._session.in_transaction():
                raise RuntimeError("target claim is closed")
            await self._session.execute(sa.select(sa.literal(1)))

    async def finish(self, *, completed_at: datetime) -> None:
        async with self._lock:
            if not self._session.in_transaction():
                raise RuntimeError("target claim is closed")
            await self._repository.finish_attempt(self.target.id, completed_at=completed_at)
            await self._session.commit()


class PostgresMonitoringStore:
    def __init__(
        self, engine: AsyncEngine, articles: ArticleRepository, *, table_name: str = "crawl_target"
    ) -> None:
        self._engine = engine
        self._articles = articles
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)
        schema, _, name = table_name.rpartition(".")
        target_metadata = sa.MetaData()
        self._target_table = (
            crawl_target.to_metadata(target_metadata, schema=schema, name=name)
            if schema
            else crawl_target.to_metadata(target_metadata, name=name)
        )

    def __call__(self) -> PostgresMonitoringUnitOfWork:
        return PostgresMonitoringUnitOfWork(self._sessions, self._articles, self._target_table)

    @asynccontextmanager
    async def claim_target(
        self,
        target_id: int | None = None,
        *,
        now: datetime,
        collection_interval: timedelta,
        force: bool = False,
    ) -> AsyncIterator[_TargetClaim | None]:
        async with self._sessions() as session:
            repository = PostgresTargetRepository(session, self._target_table)
            if target_id is None:
                target = await repository.claim_due(
                    now=now, collection_interval=collection_interval
                )
            else:
                target = await repository.claim(
                    target_id, now=now, collection_interval=collection_interval, force=force
                )
            yield _TargetClaim(session, repository, target) if target is not None else None

    async def close(self) -> None:
        try:
            await self._articles.close()
        finally:
            await self._engine.dispose()
