from __future__ import annotations

from typing import Protocol

from crawling_mcp.domain.monitoring import CollectionResult


class CollectionRunner(Protocol):
    async def run_target(self, target_id: int) -> CollectionResult | None: ...
