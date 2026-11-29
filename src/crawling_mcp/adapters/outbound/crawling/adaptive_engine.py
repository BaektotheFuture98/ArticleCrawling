from __future__ import annotations

from bs4 import BeautifulSoup

from crawling_mcp.adapters.outbound.extraction.articles.structured import StructuredArticleExtractor
from crawling_mcp.application.ports.outbound.crawler import CrawlerEngine
from crawling_mcp.application.ports.outbound.robots import RobotsPolicy
from crawling_mcp.domain.enums import CrawlMode
from crawling_mcp.domain.errors import CrawlError, NavigationError
from crawling_mcp.domain.models import (
    CrawlContext,
    CrawlRequest,
    CrawlResult,
    PageSnapshot,
    ScrapePageRequest,
)


class AdaptiveCrawlerEngine:
    """Try low-cost HTTP crawling and fall back to a browser when needed."""

    def __init__(
        self,
        *,
        http: CrawlerEngine,
        browser: CrawlerEngine,
        robots: RobotsPolicy | None = None,
    ) -> None:
        self._http = http
        self._browser = browser
        self._robots = robots
        self._articles = StructuredArticleExtractor()

    @staticmethod
    def _needs_browser(snapshot: PageSnapshot) -> bool:
        if snapshot.not_modified or snapshot.status_code == 304:
            return False
        soup = BeautifulSoup(snapshot.html, "lxml")
        for tag in soup.select("script, style, noscript"):
            tag.decompose()
        text = " ".join(soup.get_text(" ", strip=True).split())
        has_shell = soup.select_one("#root, #app, [data-reactroot]") is not None
        auth_redirect = "/login" in snapshot.url.lower()
        return auth_redirect or has_shell or len(text) < 80

    async def scrape(self, request: ScrapePageRequest, context: CrawlContext) -> PageSnapshot:
        """Fetch through HTTP and retry once with a browser for dynamic content."""
        snapshot = await self._http.scrape(request, context)
        if self._articles.needs_rendered_body(snapshot):
            return await self._render_article(snapshot, request.request_timeout_seconds, context)
        if self._needs_browser(snapshot):
            return await self._browser.scrape(request, context)
        return snapshot

    async def _render_article(
        self, snapshot: PageSnapshot, timeout_seconds: int, context: CrawlContext
    ) -> PageSnapshot:
        request = ScrapePageRequest(
            url=snapshot.url, crawl_mode=CrawlMode.BROWSER, request_timeout_seconds=timeout_seconds
        )
        browser_context = context.model_copy(update={"wait_for_article_body": True})
        try:
            rendered = await self._browser.scrape(request, browser_context)
        except CrawlError as error:
            raise NavigationError(url=snapshot.url, reason="article_body_unavailable") from error
        if not await self._articles.extract_articles(rendered):
            raise NavigationError(url=snapshot.url, reason="article_body_unavailable")
        return rendered.model_copy(
            update={"depth": snapshot.depth, "page_type": snapshot.page_type}
        )

    async def crawl(self, request: CrawlRequest, context: CrawlContext) -> CrawlResult:
        """Choose a traversal strategy and render HTTP article pages with missing bodies."""
        if request.respect_robots_txt:
            if self._robots is None:
                raise NavigationError(
                    url=request.start_url,
                    reason="robots_policy_not_configured",
                )
            if not await self._robots.allowed(request.start_url):
                raise NavigationError(url=request.start_url, reason="robots_disallowed")
        probe_request = ScrapePageRequest(
            url=request.start_url,
            crawl_mode=CrawlMode.HTTP,
            request_timeout_seconds=request.request_timeout_seconds,
        )
        try:
            probe = await self._http.scrape(probe_request, context)
        except CrawlError:
            return await self._browser.crawl(request, context)
        if self._needs_browser(probe) and not self._articles.needs_rendered_body(probe):
            return await self._browser.crawl(request, context)

        async def resolve_page(snapshot: PageSnapshot) -> PageSnapshot:
            if not self._articles.needs_rendered_body(snapshot):
                return snapshot
            if (
                request.respect_robots_txt
                and self._robots is not None
                and not await self._robots.allowed(snapshot.url)
            ):
                raise NavigationError(url=snapshot.url, reason="robots_disallowed")
            return await self._render_article(snapshot, request.request_timeout_seconds, context)

        http_context = context.model_copy(update={"resolve_page": resolve_page})
        result = await self._http.crawl(request, http_context)
        no_successful_output = (
            not result.items if context.collect_items else result.succeeded_pages == 0
        )
        if no_successful_output and any(
            failure.details.get("reason") not in {"article_body_unavailable", "robots_disallowed"}
            for failure in result.failures
        ):
            return await self._browser.crawl(request, context)
        return result
