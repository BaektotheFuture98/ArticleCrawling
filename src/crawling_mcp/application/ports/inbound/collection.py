from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from crawling_mcp.domain.monitoring import CollectionResult


class CollectionRunner(Protocol):
    async def run_target(
        self, target_id: int, *, force: bool = False
    ) -> CollectionResult | None: ...


class DueTargetRunner(Protocol):
    async def run_due_targets(self, *, batch_size: int) -> Sequence[CollectionResult]: ...
