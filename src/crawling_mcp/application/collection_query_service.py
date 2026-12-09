from __future__ import annotations

from datetime import timedelta
from uuid import UUID

from crawling_mcp.application.ports.inbound.collection import CollectionRunner
from crawling_mcp.application.ports.outbound.monitoring import MonitoringUnitOfWorkFactory
from crawling_mcp.domain.articles import Article
from crawling_mcp.domain.monitoring import (
    CollectionResult,
    ConfigureTargetRequest,
    CrawlTarget,
    CrawlTargetCreate,
    CrawlTargetStatus,
)
from crawling_mcp.domain.policies import normalize_url


class CollectionQueryService:
    """Collection target commands and article lookup for transport adapters."""

    def __init__(
        self,
        *,
        uow_factory: MonitoringUnitOfWorkFactory,
        monitoring: CollectionRunner,
        collection_interval_seconds: int = 300,
    ) -> None:
        self._uow_factory = uow_factory
        self._monitoring = monitoring
        self._collection_interval = timedelta(seconds=collection_interval_seconds)

    async def register_targets(self, targets: list[CrawlTargetCreate]) -> list[CrawlTarget]:
        normalized = {
            normalize_url(target.url, remove_tracking=False): target for target in targets
        }
        async with self._uow_factory() as uow:
            stored = {}
            # Lock overlapping imports in a consistent URL order.
            for url in sorted(normalized):
                value = normalized[url].model_copy(update={"url": url})
                stored[url] = await uow.targets.create_or_get(value)
            await uow.commit()
        return [stored[url] for url in normalized]

    async def configure_target(self, request: ConfigureTargetRequest) -> CrawlTarget:
        values = request.model_dump(exclude={"target_id"}, exclude_unset=True, exclude_none=True)
        if "publisher" in request.model_fields_set:
            values["publisher"] = request.publisher
        async with self._uow_factory() as uow:
            if request.target_id is None:
                if request.url is None:
                    raise ValueError("url is required for target creation")
                stored = await uow.targets.create(CrawlTargetCreate.model_validate(values))
            else:
                current = await uow.targets.get(request.target_id, for_update=True)
                if current is None:
                    raise KeyError(f"unknown crawl target: {request.target_id}")
                payload = current.model_dump()
                payload.update(values)
                stored = await uow.targets.save(CrawlTarget.model_validate(payload))
            await uow.commit()
            return stored

    async def list_targets(
        self, *, enabled: bool | None = None, limit: int = 100
    ) -> list[CrawlTarget]:
        async with self._uow_factory() as uow:
            return await uow.targets.list(enabled=enabled, limit=min(max(limit, 1), 100))

    async def run_target(self, target_id: int) -> CollectionResult:
        result = await self._monitoring.run_target(target_id, force=True)
        if result is None:
            raise RuntimeError("target is disabled or already being collected")
        return result

    async def get_crawl_status(
        self, *, target_id: int | None = None, limit: int = 50
    ) -> list[CrawlTargetStatus]:
        if target_id is None:
            targets = await self.list_targets(limit=limit)
        else:
            async with self._uow_factory() as uow:
                target = await uow.targets.get(target_id)
            targets = [target] if target is not None else []
        return [
            CrawlTargetStatus(
                **target.model_dump(),
                next_crawl_at=target.scheduled_crawl_at(self._collection_interval),
            )
            for target in targets
        ]

    async def get_article(self, article_id: UUID) -> Article | None:
        async with self._uow_factory() as uow:
            return await uow.articles.get_by_id(article_id)
