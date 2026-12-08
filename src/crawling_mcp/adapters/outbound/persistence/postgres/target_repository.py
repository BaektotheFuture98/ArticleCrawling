from __future__ import annotations

import builtins
from datetime import datetime, timedelta
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import Insert, insert
from sqlalchemy.ext.asyncio import AsyncSession

from crawling_mcp.adapters.outbound.persistence.postgres.mapping import target_from_row
from crawling_mcp.domain.monitoring import CrawlTarget, CrawlTargetCreate


def _options(value: CrawlTarget | CrawlTargetCreate) -> dict[str, object]:
    names = (
        "max_pages",
        "max_depth",
        "include_patterns",
        "exclude_patterns",
        "same_domain_only",
        "max_request_retries",
        "request_timeout_seconds",
        "job_timeout_seconds",
        "max_concurrency",
        "respect_robots_txt",
        "request_delay_seconds",
        "remove_tracking_parameters",
    )
    return {name: getattr(value, name) for name in names}


class PostgresTargetRepository:
    """SQLAlchemy async adapter for targets, schedules, retries, and leases."""

    def __init__(self, session: AsyncSession, table: sa.Table) -> None:
        self._session = session
        self._table = table

    def _insert(self, target: CrawlTargetCreate) -> Insert:
        return insert(self._table).values(
            url=target.url,
            interval_seconds=target.interval_seconds,
            enabled=target.enabled,
            crawl_mode=target.crawl_mode.value,
            auth_profile=target.auth_profile,
            crawl_options=_options(target),
            discovery_lag_seconds=target.discovery_lag_seconds,
            discovery_overlap_seconds=target.discovery_overlap_seconds,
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

    async def get(self, target_id: UUID, *, for_update: bool = False) -> CrawlTarget | None:
        statement = sa.select(self._table).where(self._table.c.id == target_id)
        if for_update:
            statement = statement.with_for_update()
        row = (await self._session.execute(statement)).mappings().one_or_none()
        return target_from_row(row) if row is not None else None

    async def list(
        self, *, enabled: bool | None = None, limit: int = 100
    ) -> builtins.list[CrawlTarget]:
        statement = sa.select(self._table).order_by(self._table.c.created_at).limit(limit)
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
                interval_seconds=target.interval_seconds,
                enabled=target.enabled,
                crawl_mode=target.crawl_mode.value,
                auth_profile=target.auth_profile,
                crawl_options=_options(target),
                updated_at=target.updated_at,
                next_crawl_at=target.next_crawl_at,
                discovery_watermark_at=target.discovery_watermark_at,
                discovery_lag_seconds=target.discovery_lag_seconds,
                discovery_overlap_seconds=target.discovery_overlap_seconds,
            )
            .returning(self._table)
        )
        row = (await self._session.execute(statement)).mappings().one()
        return target_from_row(row)

    async def claim_due(
        self,
        *,
        now: datetime,
        limit: int,
        lease_owner: str,
        lease_seconds: int,
    ) -> builtins.list[CrawlTarget]:
        due_at = sa.case(
            (self._table.c.next_retry_at.is_not(None), self._table.c.next_retry_at),
            else_=self._table.c.next_crawl_at,
        )
        statement = (
            sa.select(self._table.c.id)
            .where(
                self._table.c.enabled.is_(True),
                sa.or_(
                    self._table.c.lease_expires_at.is_(None),
                    self._table.c.lease_expires_at <= now,
                ),
                sa.or_(due_at.is_(None), due_at <= now),
            )
            .order_by(due_at.asc().nullsfirst(), self._table.c.created_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        ids = list((await self._session.execute(statement)).scalars())
        if not ids:
            return []
        update = (
            sa.update(self._table)
            .where(self._table.c.id.in_(ids))
            .values(
                lease_owner=lease_owner,
                lease_expires_at=now + timedelta(seconds=lease_seconds),
                updated_at=now,
            )
            .returning(self._table)
        )
        rows = (await self._session.execute(update)).mappings().all()
        by_id = {row["id"]: target_from_row(row) for row in rows}
        return [by_id[target_id] for target_id in ids]

    async def claim(
        self,
        target_id: UUID,
        *,
        now: datetime,
        lease_owner: str,
        lease_seconds: int,
        force: bool,
    ) -> CrawlTarget | None:
        due_at = sa.case(
            (self._table.c.next_retry_at.is_not(None), self._table.c.next_retry_at),
            else_=self._table.c.next_crawl_at,
        )
        conditions = [
            self._table.c.id == target_id,
            self._table.c.enabled.is_(True),
            sa.or_(
                self._table.c.lease_expires_at.is_(None),
                self._table.c.lease_expires_at <= now,
            ),
        ]
        if not force:
            conditions.append(sa.or_(due_at.is_(None), due_at <= now))
        selected = (
            await self._session.execute(
                sa.select(self._table.c.id).where(*conditions).with_for_update(skip_locked=True)
            )
        ).scalar_one_or_none()
        if selected is None:
            exists = (
                await self._session.execute(
                    sa.select(self._table.c.id).where(self._table.c.id == target_id)
                )
            ).scalar_one_or_none()
            if exists is None:
                raise KeyError(f"unknown crawl target: {target_id}")
            return None
        row = (
            (
                await self._session.execute(
                    sa.update(self._table)
                    .where(self._table.c.id == target_id)
                    .values(
                        lease_owner=lease_owner,
                        lease_expires_at=now + timedelta(seconds=lease_seconds),
                        updated_at=now,
                    )
                    .returning(self._table)
                )
            )
            .mappings()
            .one()
        )
        return target_from_row(row)

    async def mark_succeeded(
        self,
        target_id: UUID,
        *,
        lease_owner: str,
        crawled_at: datetime,
        next_crawl_at: datetime,
        discovery_watermark_at: datetime,
    ) -> bool:
        updated = await self._session.execute(
            sa.update(self._table)
            .where(
                self._table.c.id == target_id,
                self._table.c.lease_owner == lease_owner,
                self._table.c.lease_expires_at > crawled_at,
            )
            .values(
                last_crawled_at=crawled_at,
                next_crawl_at=next_crawl_at,
                discovery_watermark_at=sa.case(
                    (
                        sa.or_(
                            self._table.c.discovery_watermark_at.is_(None),
                            self._table.c.discovery_watermark_at < discovery_watermark_at,
                        ),
                        discovery_watermark_at,
                    ),
                    else_=self._table.c.discovery_watermark_at,
                ),
                failure_count=0,
                last_error=None,
                next_retry_at=None,
                lease_owner=None,
                lease_expires_at=None,
                updated_at=crawled_at,
            )
            .returning(self._table.c.id)
        )
        return updated.scalar_one_or_none() is not None

    async def renew_lease(
        self,
        target_id: UUID,
        *,
        lease_owner: str,
        now: datetime,
        lease_seconds: int,
    ) -> bool:
        updated = await self._session.execute(
            sa.update(self._table)
            .where(
                self._table.c.id == target_id,
                self._table.c.lease_owner == lease_owner,
                self._table.c.lease_expires_at > now,
            )
            .values(
                lease_expires_at=now + timedelta(seconds=lease_seconds),
                updated_at=now,
            )
            .returning(self._table.c.id)
        )
        return updated.scalar_one_or_none() is not None

    async def mark_failed(
        self,
        target_id: UUID,
        *,
        lease_owner: str,
        failed_at: datetime,
        error: str,
        next_retry_at: datetime,
    ) -> bool:
        updated = await self._session.execute(
            sa.update(self._table)
            .where(
                self._table.c.id == target_id,
                self._table.c.lease_owner == lease_owner,
                self._table.c.lease_expires_at > failed_at,
            )
            .values(
                failure_count=self._table.c.failure_count + 1,
                last_error=error,
                last_failed_at=failed_at,
                next_retry_at=next_retry_at,
                lease_owner=None,
                lease_expires_at=None,
                updated_at=failed_at,
            )
            .returning(self._table.c.id)
        )
        return updated.scalar_one_or_none() is not None
