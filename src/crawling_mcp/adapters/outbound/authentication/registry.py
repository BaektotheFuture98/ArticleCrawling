from __future__ import annotations

from crawling_mcp.application.ports.outbound.authentication import AuthenticationAdapter
from crawling_mcp.domain.errors import UnsupportedSiteError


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
