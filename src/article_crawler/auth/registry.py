from __future__ import annotations

from article_crawler.models.errors import UnsupportedSiteError
from article_crawler.protocols.authentication import AuthenticationAdapter


class AuthRegistry:
    """Exact-domain authentication adapter registry."""

    def __init__(self, *, default: AuthenticationAdapter) -> None:
        self._default = default
        self._adapters: dict[str, AuthenticationAdapter] = {}

    def register(self, domain: str, adapter: AuthenticationAdapter) -> None:
        """Register a site adapter by normalized exact domain."""
        self._adapters[domain.lower().rstrip(".")] = adapter

    def get(self, domain: str, *, required: bool) -> AuthenticationAdapter:
        """Resolve an adapter or the public fallback."""
        normalized = domain.lower().rstrip(".")
        adapter = self._adapters.get(normalized)
        if adapter is not None:
            return adapter
        if required:
            raise UnsupportedSiteError(domain=normalized)
        return self._default
