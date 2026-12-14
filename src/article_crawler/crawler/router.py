from __future__ import annotations

import re
from typing import Protocol
from urllib.parse import urlsplit

from article_crawler.models.enums import PageType
from article_crawler.models.models import PageSnapshot


class PageNavigationAdapter(Protocol):
    """Site-specific page classification and link-discovery strategy."""

    def classify(self, snapshot: PageSnapshot) -> PageType: ...

    def links(self, snapshot: PageSnapshot) -> list[str]: ...


_DETAIL = re.compile(
    r"/(?:article(?:view)?|newsview|readnews|view|read|article_detail)(?:[./?]|$)"
    r"|/(?:articles|story)/[^/?#]+|[?&](?:idxno|newsid|aid|articleid)="
    r"|/20\d{2}/\d{2}/\d{2}/|/news/(?:[\w-]+/)?\d{5,}|/\d{8,}",
    re.I,
)
_LIST = re.compile(
    r"/(?:[\w-]*list|categor(?:y|ies)|section|search|series|login|register|event|ad)(?:[./?]|$)",
    re.I,
)
_ACCOUNT = re.compile(r"/(?:login|signin|signup|register|oauth2?|auth)(?:[./?]|$)", re.I)


def link_priority(url: str) -> int:
    if _LIST.search(url):
        return 2
    return 0 if _DETAIL.search(url) else 1


class GenericNavigationAdapter:
    """Conservative public-site navigation heuristics."""

    def classify(self, snapshot: PageSnapshot) -> PageType:
        """Classify common root, list and detail URL shapes."""
        if snapshot.page_type is not PageType.DETAIL:
            return snapshot.page_type
        path = urlsplit(snapshot.url).path.rstrip("/")
        if link_priority(snapshot.url) == 0:
            return PageType.DETAIL
        if path in {"", "/"}:
            return PageType.START
        lowered = path.lower()
        if _LIST.search(lowered) or any(
            part in lowered for part in ("/list", "/products", "/search", "/category")
        ):
            return PageType.LIST
        return PageType.DETAIL

    def links(self, snapshot: PageSnapshot) -> list[str]:
        """Rank likely detail links first, preserving page order within each group."""
        return sorted(
            (link for link in snapshot.links if not _ACCOUNT.search(link)), key=link_priority
        )


class ExampleNavigationAdapter(GenericNavigationAdapter):
    """Explicit page and link rules for the local development site."""

    def classify(self, snapshot: PageSnapshot) -> PageType:
        """Classify the local login, list and detail routes."""
        path = urlsplit(snapshot.url).path.rstrip("/")
        if path in {"/test-site/login", ""}:
            return PageType.START
        if path in {"/test-site/list", "/test-site/concurrency-list"}:
            return PageType.LIST
        return PageType.DETAIL

    def links(self, snapshot: PageSnapshot) -> list[str]:
        """Follow only routes owned by the local test site."""
        return [link for link in snapshot.links if urlsplit(link).path.startswith("/test-site/")]


class NavigationRegistry:
    """Exact-domain registry for page navigation strategies."""

    def __init__(self, *, default: PageNavigationAdapter | None = None) -> None:
        self._default = default or GenericNavigationAdapter()
        self._adapters: dict[str, PageNavigationAdapter] = {}

    def register(self, domain: str, adapter: PageNavigationAdapter) -> None:
        """Register one explicit site navigation strategy."""
        self._adapters[domain.lower().rstrip(".")] = adapter

    def get(self, domain: str | None) -> PageNavigationAdapter:
        """Resolve an exact-domain adapter or the generic fallback."""
        if domain is None:
            return self._default
        return self._adapters.get(domain.lower().rstrip("."), self._default)


class PageRouter:
    """Route page classification and link discovery through site adapters."""

    def __init__(self, *, registry: NavigationRegistry | None = None) -> None:
        self._registry = registry or NavigationRegistry()

    def classify(self, snapshot: PageSnapshot, *, domain: str | None = None) -> PageType:
        """Classify a page with its registered site strategy."""
        return self._registry.get(domain).classify(snapshot)

    def links(self, snapshot: PageSnapshot, *, domain: str | None = None) -> list[str]:
        """Discover candidate links with its registered site strategy."""
        return self._registry.get(domain).links(snapshot)
