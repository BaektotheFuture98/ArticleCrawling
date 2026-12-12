from __future__ import annotations

from typing import Protocol

from article_crawler.models.models import (
    CrawlContext,
    CrawlRequest,
    CrawlResult,
    PageSnapshot,
    ScrapePageRequest,
    ValidatedUrl,
)


class UrlValidator(Protocol):
    """URL security validation port."""

    async def validate(self, url: str) -> ValidatedUrl: ...


class CrawlerEngine(Protocol):
    """Browser-backed page fetch and traversal."""

    async def scrape(self, request: ScrapePageRequest, context: CrawlContext) -> PageSnapshot: ...

    async def crawl(self, request: CrawlRequest, context: CrawlContext) -> CrawlResult: ...
