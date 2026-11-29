from __future__ import annotations

import builtins
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from crawling_mcp.adapters.outbound.persistence.postgres.schema import article_discovery
from crawling_mcp.application.ports.outbound.monitoring import ArticleRepository
from crawling_mcp.domain.collection import ArticleDiscoveryCreate, ArticleDiscoverySummary


class PostgresArticleDiscoveryRepository:
    """Idempotent target/article discovery persistence."""

    def __init__(self, session: AsyncSession, articles: ArticleRepository) -> None:
        self._session = session
        self._articles = articles

    async def record(self, discovery: ArticleDiscoveryCreate) -> bool:
        inserted = await self._session.execute(
            insert(article_discovery)
            .values(**discovery.model_dump())
            .on_conflict_do_nothing()
            .returning(article_discovery.c.article_id)
        )
        return inserted.scalar_one_or_none() is not None

    async def list_recent(
        self, *, target_id: UUID | None = None, limit: int = 50
    ) -> builtins.list[ArticleDiscoverySummary]:
        statement = (
            sa.select(article_discovery)
            .where(article_discovery.c.canonical_url.is_not(None))
            .order_by(article_discovery.c.discovered_at.desc())
            .limit(limit)
        )
        if target_id is not None:
            statement = statement.where(article_discovery.c.target_id == target_id)
        rows = (await self._session.execute(statement)).mappings().all()
        articles = await self._articles.find_metadata_by_urls(
            list({row["canonical_url"] for row in rows})
        )
        return [
            ArticleDiscoverySummary(
                target_id=row["target_id"],
                article_id=article.id,
                title=article.title,
                publisher=article.publisher,
                url=article.url,
                published_at=article.published_at,
                discovered_at=row["discovered_at"],
            )
            for row in rows
            if (article := articles.get(row["canonical_url"])) is not None
        ]
