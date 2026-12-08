from __future__ import annotations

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

    async def close(self) -> None:
        try:
            await self._articles.close()
        finally:
            await self._engine.dispose()
