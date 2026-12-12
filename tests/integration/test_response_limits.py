from __future__ import annotations

import pytest

from article_crawler.crawler.browser import BrowserManager
from article_crawler.crawler.browser_engine import BrowserCrawlerEngine
from article_crawler.crawler.security import UrlSecurityValidator
from article_crawler.extractors.pages.generic import GenericExtractor
from article_crawler.extractors.pages.registry import ExtractorRegistry
from article_crawler.models.errors import NavigationError
from article_crawler.models.models import CrawlContext, ScrapePageRequest


@pytest.mark.integration
@pytest.mark.asyncio
async def test_browser_reject_oversized_html(test_site_url: str) -> None:
    validator = UrlSecurityValidator(allow_private_networks=True)
    extractors = ExtractorRegistry(default=GenericExtractor())
    browser_manager = BrowserManager()
    browser = BrowserCrawlerEngine(
        validator=validator,
        extractors=extractors,
        browser=browser_manager,
        max_content_bytes=100,
    )
    request = ScrapePageRequest(url=f"{test_site_url}/test-site/login")

    await browser_manager.start()
    try:
        with pytest.raises(NavigationError) as caught:
            await browser.scrape(
                request,
                CrawlContext(domain="127.0.0.1"),
            )
        assert caught.value.details["reason"] == "response_too_large"
    finally:
        await browser_manager.close()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_browser_bound_discovered_links(test_site_url: str) -> None:
    validator = UrlSecurityValidator(allow_private_networks=True)
    extractors = ExtractorRegistry(default=GenericExtractor())
    browser_manager = BrowserManager()
    browser = BrowserCrawlerEngine(
        validator=validator,
        extractors=extractors,
        browser=browser_manager,
        max_links_per_page=1,
    )
    request = ScrapePageRequest(url=f"{test_site_url}/test-site/many-links")

    await browser_manager.start()
    try:
        browser_snapshot = await browser.scrape(
            request,
            CrawlContext(domain="127.0.0.1"),
        )
    finally:
        await browser_manager.close()

    assert len(browser_snapshot.links) == 1
