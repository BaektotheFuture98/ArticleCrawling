from __future__ import annotations

from typing import Any, Protocol
from uuid import UUID

from article_crawler.models.errors import CrawlError
from article_crawler.models.models import ArtifactPaths


class FailureArtifactPort(Protocol):
    """Capture safe diagnostics for browser and authentication failures."""

    async def capture(
        self,
        job_id: UUID,
        error: CrawlError,
        *,
        page: Any | None = None,
        sensitive_values: tuple[str, ...] = (),
    ) -> ArtifactPaths: ...
