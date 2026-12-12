from __future__ import annotations

from typing import Any

import pytest

from article_crawler.auth.no_auth import NoAuthAdapter
from article_crawler.auth.registry import AuthRegistry
from article_crawler.models.errors import UnsupportedSiteError


def test_auth_registry_resolves_registered_adapter_and_public_fallback() -> None:
    fallback = NoAuthAdapter()
    registry = AuthRegistry(default=fallback)
    registered = NoAuthAdapter()
    registry.register("example.com", registered)

    assert registry.get("example.com", required=True) is registered
    assert registry.get("public.example", required=False) is fallback
    with pytest.raises(UnsupportedSiteError):
        registry.get("unknown.example", required=True)


@pytest.mark.asyncio
async def test_no_auth_adapter_is_always_authenticated() -> None:
    assert await NoAuthAdapter().is_authenticated(context=Any) is True
