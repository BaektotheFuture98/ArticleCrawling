from __future__ import annotations

from types import TracebackType

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from crawling_mcp.adapters.outbound.persistence.postgres.discovery_repository import (
    PostgresArticleDiscoveryRepository,
)
from crawling_mcp.adapters.outbound.persistence.postgres.run_repository import (
    PostgresCrawlRunRepository,
)
from crawling_mcp.adapters.outbound.persistence.postgres.target_repository import (
    PostgresTargetRepository,
)
from crawling_mcp.application.ports.outbound.monitoring import (
    ArticleDiscoveryRepository,
    ArticleRepository,
    CrawlRunRepository,
    TargetRepository,
)


class PostgresMonitoringUnitOfWork:
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], articles: ArticleRepository
    ) -> None:
        self._sessions = sessions
        self._session: AsyncSession | None = None
        self.targets: TargetRepository
        self.articles = articles
        self.discoveries: ArticleDiscoveryRepository
        self.runs: CrawlRunRepository

    async def __aenter__(self) -> PostgresMonitoringUnitOfWork:
        self._session = self._sessions()
        self.targets = PostgresTargetRepository(self._session)
        self.discoveries = PostgresArticleDiscoveryRepository(self._session, self.articles)
        self.runs = PostgresCrawlRunRepository(self._session)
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
    def __init__(self, engine: AsyncEngine, articles: ArticleRepository) -> None:
        self._engine = engine
        self._articles = articles
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)

    def __call__(self) -> PostgresMonitoringUnitOfWork:
        return PostgresMonitoringUnitOfWork(self._sessions, self._articles)

    async def close(self) -> None:
        try:
            await self._articles.close()
        finally:
            await self._engine.dispose()
