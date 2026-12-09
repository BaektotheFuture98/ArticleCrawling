from __future__ import annotations

import builtins
from datetime import datetime, timedelta

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import Insert, insert
from sqlalchemy.ext.asyncio import AsyncSession

from crawling_mcp.adapters.outbound.persistence.postgres.mapping import target_from_row
from crawling_mcp.domain.monitoring import CrawlTarget, CrawlTargetCreate


class PostgresTargetRepository:
    """SQLAlchemy async adapter for crawl targets and row locks."""

    def __init__(self, session: AsyncSession, table: sa.Table) -> None:
        self._session = session
        self._table = table

    def _insert(self, target: CrawlTargetCreate) -> Insert:
        return insert(self._table).values(
            url=target.url,
            publisher=target.publisher,
            enabled=target.enabled,
        )

    async def create(self, target: CrawlTargetCreate) -> CrawlTarget:
        statement = self._insert(target).returning(self._table)
        row = (await self._session.execute(statement)).mappings().one()
        return target_from_row(row)

    async def create_or_get(self, target: CrawlTargetCreate) -> CrawlTarget:
        statement = (
            self._insert(target)
            .on_conflict_do_nothing(index_elements=[self._table.c.url])
            .returning(self._table)
        )
        row = (await self._session.execute(statement)).mappings().one_or_none()
        if row is None:
            existing = sa.select(self._table).where(self._table.c.url == target.url)
            row = (await self._session.execute(existing)).mappings().one()
        return target_from_row(row)

    async def get(self, target_id: int, *, for_update: bool = False) -> CrawlTarget | None:
        statement = sa.select(self._table).where(self._table.c.id == target_id)
        if for_update:
            statement = statement.with_for_update()
        row = (await self._session.execute(statement)).mappings().one_or_none()
        return target_from_row(row) if row is not None else None

    async def list(
        self, *, enabled: bool | None = None, limit: int = 100
    ) -> builtins.list[CrawlTarget]:
        statement = sa.select(self._table).order_by(self._table.c.id).limit(limit)
        if enabled is not None:
            statement = statement.where(self._table.c.enabled.is_(enabled))
        rows = (await self._session.execute(statement)).mappings().all()
        return [target_from_row(row) for row in rows]

    async def save(self, target: CrawlTarget) -> CrawlTarget:
        statement = (
            sa.update(self._table)
            .where(self._table.c.id == target.id)
            .values(
                url=target.url,
                publisher=target.publisher,
                enabled=target.enabled,
            )
            .returning(self._table)
        )
        row = (await self._session.execute(statement)).mappings().one()
        return target_from_row(row)

    def _ready(self, now: datetime, collection_interval: timedelta) -> sa.ColumnElement[bool]:
        last_crawled_at = self._table.c.last_crawled_at
        return sa.or_(last_crawled_at.is_(None), last_crawled_at <= now - collection_interval)

    async def claim_due(
        self, *, now: datetime, collection_interval: timedelta
    ) -> CrawlTarget | None:
        statement = (
            sa.select(self._table)
            .where(self._table.c.enabled.is_(True), self._ready(now, collection_interval))
            .order_by(self._table.c.last_crawled_at.asc().nullsfirst(), self._table.c.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        row = (await self._session.execute(statement)).mappings().one_or_none()
        return target_from_row(row) if row is not None else None

    async def claim(
        self, target_id: int, *, now: datetime, collection_interval: timedelta, force: bool
    ) -> CrawlTarget | None:
        statement = sa.select(self._table).where(
            self._table.c.id == target_id, self._table.c.enabled.is_(True)
        )
        if not force:
            statement = statement.where(self._ready(now, collection_interval))
        row = (
            (await self._session.execute(statement.with_for_update(skip_locked=True)))
            .mappings()
            .one_or_none()
        )
        if row is not None:
            return target_from_row(row)
        exists = await self._session.scalar(
            sa.select(self._table.c.id).where(self._table.c.id == target_id)
        )
        if exists is None:
            raise KeyError(f"unknown crawl target: {target_id}")
        return None

    async def finish_attempt(self, target_id: int, *, completed_at: datetime) -> None:
        await self._session.execute(
            sa.update(self._table)
            .where(self._table.c.id == target_id)
            .values(last_crawled_at=completed_at)
        )
