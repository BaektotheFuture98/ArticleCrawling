from __future__ import annotations

from typing import Any

from article_crawler.models.models import Credentials


class NoAuthAdapter:
    """Authentication strategy for public pages."""

    @property
    def profile_name(self) -> str:
        """Return the profile configuration adapter key."""
        return "no_auth"

    async def is_authenticated(self, context: Any) -> bool:
        """Public pages are always considered authenticated."""
        return True

    async def authenticate(self, context: Any, credentials: Credentials) -> None:
        """No login action is required for public pages."""
