from __future__ import annotations

import builtins
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from crawling_mcp.adapters.storage.postgres.mapping import state_from_row
from crawling_mcp.adapters.storage.postgres.schema import article_crawl_state
from crawling_mcp.domain.articles import (
    ArticleChangeSummary,
    ArticleCrawlState,
    ArticleCrawlStateCreate,
)
from crawling_mcp.domain.enums import ChangeType
from crawling_mcp.ports.monitoring import ArticleRepository


class PostgresArticleCrawlStateRepository:
    """Async adapter for validators and latest meaningful article state."""

    def __init__(self, session: AsyncSession, articles: ArticleRepository) -> None:
        self._session = session
        self._articles = articles

    async def find_by_url(self, target_id: UUID, url: str) -> ArticleCrawlState | None:
        row = (
            (
                await self._session.execute(
                    sa.select(article_crawl_state).where(
                        article_crawl_state.c.target_id == target_id,
                        article_crawl_state.c.url == url,
                    )
                )
            )
            .mappings()
            .one_or_none()
        )
        return state_from_row(row) if row is not None else None

    async def list_by_target(self, target_id: UUID) -> builtins.list[ArticleCrawlState]:
        rows = (
            (
                await self._session.execute(
                    sa.select(article_crawl_state).where(
                        article_crawl_state.c.target_id == target_id
                    )
                )
            )
            .mappings()
            .all()
        )
        return [state_from_row(row) for row in rows]

    async def create(self, state: ArticleCrawlStateCreate) -> ArticleCrawlState:
        values = state.model_dump()
        values["last_change_type"] = (
            state.last_change_type.value if state.last_change_type else None
        )
        row = (
            (
                await self._session.execute(
                    sa.insert(article_crawl_state).values(**values).returning(article_crawl_state)
                )
            )
            .mappings()
            .one()
        )
        return state_from_row(row)

    async def save(self, state: ArticleCrawlState) -> ArticleCrawlState:
        values = state.model_dump(exclude={"target_id", "url"})
        values["last_change_type"] = (
            state.last_change_type.value if state.last_change_type else None
        )
        row = (
            (
                await self._session.execute(
                    sa.update(article_crawl_state)
                    .where(
                        article_crawl_state.c.target_id == state.target_id,
                        article_crawl_state.c.url == state.url,
                    )
                    .values(**values)
                    .returning(article_crawl_state)
                )
            )
            .mappings()
            .one()
        )
        return state_from_row(row)

    async def recent_changes(
        self, *, target_id: UUID | None = None, limit: int = 50
    ) -> builtins.list[ArticleChangeSummary]:
        statement = (
            sa.select(article_crawl_state)
            .where(
                article_crawl_state.c.last_change_type.in_(
                    [ChangeType.NEW.value, ChangeType.UPDATED.value]
                ),
                article_crawl_state.c.last_changed_at.is_not(None),
            )
            .order_by(article_crawl_state.c.last_changed_at.desc())
            .limit(limit)
        )
        if target_id is not None:
            statement = statement.where(article_crawl_state.c.target_id == target_id)
        rows = (await self._session.execute(statement)).mappings().all()
        articles = await self._articles.find_metadata_by_urls(list({row["url"] for row in rows}))
        return [
            ArticleChangeSummary(
                article_id=article.id,
                target_id=row["target_id"],
                change_type=ChangeType(row["last_change_type"]),
                title=article.title,
                publisher=article.publisher,
                url=article.url,
                published_at=article.published_at,
                last_changed_at=row["last_changed_at"],
            )
            for row in rows
            if (article := articles.get(row["url"])) is not None
        ]
