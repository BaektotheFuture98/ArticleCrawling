from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
import pytest_asyncio

from article_crawler.composition import build_container
from article_crawler.config import Settings
from article_crawler.crawler.browser import BrowserManager
from article_crawler.crawler.browser_engine import BrowserCrawlerEngine
from article_crawler.crawler.router import PageRouter
from article_crawler.crawler.security import UrlSecurityValidator
from article_crawler.extractors.pages.example import ExampleExtractor
from article_crawler.extractors.pages.generic import GenericExtractor
from article_crawler.extractors.pages.registry import ExtractorRegistry
from article_crawler.models.models import (
    CrawlContext,
    CrawlExecution,
    CrawlRequest,
    PageItem,
    PageSnapshot,
    ScrapePageRequest,
)


@pytest_asyncio.fixture
async def browser_engine() -> AsyncIterator[BrowserCrawlerEngine]:
    validator = UrlSecurityValidator(allow_private_networks=True)
    extractors = ExtractorRegistry(default=GenericExtractor())
    extractors.register("127.0.0.1", ExampleExtractor())
    browser = BrowserManager()
    await browser.start()
    try:
        yield BrowserCrawlerEngine(
            validator=validator, extractors=extractors, browser=browser, router=PageRouter()
        )
    finally:
        await browser.close()


@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "path", ["/test-site/dynamic-news", "/test-site/dynamic-news/story?semantic=true"]
)
async def test_browser_collects_an_article_with_delayed_body(test_site_url: str, path: str) -> None:
    container = build_container(
        Settings(_env_file=None, repository="memory", allow_private_networks=True)
    )
    bodies: list[str] = []

    async def observe(snapshot: PageSnapshot, items: list[PageItem]) -> None:
        extractor = container.article_extractor_registry.get("127.0.0.1")
        for article in await extractor.extract_articles(snapshot):
            assert article.canonical_url == snapshot.url
            bodies.append(article.ar_content)

    await container.start()
    try:
        result = await container.crawl_service.crawl_site(
            CrawlRequest(
                start_url=f"{test_site_url}{path}",
                max_pages=2,
                max_depth=1,
                request_delay_seconds=0,
            ),
            execution=CrawlExecution(
                persist_result=False, collect_items=False, page_handler=observe
            ),
        )
    finally:
        await container.close()

    assert result.succeeded_pages == (1 if "semantic" in path else 2)
    assert result.failed_pages == 0
    assert bodies == ["The full story becomes visible after rendering."]


@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("path", "reason"),
    [
        ("/test-site/dynamic-news/story?render_body=false", "article_body_unavailable"),
        ("/test-site/missing-page", "http_status"),
    ],
)
async def test_browser_reports_page_failures(test_site_url: str, path: str, reason: str) -> None:
    container = build_container(
        Settings(_env_file=None, repository="memory", allow_private_networks=True)
    )
    await container.start()
    try:
        result = await container.crawl_service.crawl_site(
            CrawlRequest(
                start_url=f"{test_site_url}{path}",
                max_pages=1,
                request_delay_seconds=0,
            ),
            execution=CrawlExecution(persist_result=False, collect_items=False),
        )
    finally:
        await container.close()

    assert result.visited_pages == result.failed_pages == 1
    assert result.succeeded_pages == 0
    assert result.failures[0].details["reason"] == reason


@pytest.mark.integration
@pytest.mark.asyncio
async def test_browser_page_handler_failure_propagates_to_caller(
    test_site_url: str, browser_engine: BrowserCrawlerEngine
) -> None:
    async def fail_persistence(snapshot: PageSnapshot, items: list[PageItem]) -> None:
        del snapshot, items
        raise ConnectionError("database unavailable")

    with pytest.raises(ConnectionError, match="database unavailable"):
        await browser_engine.crawl(
            CrawlRequest(
                start_url=f"{test_site_url}/test-site/login",
                max_pages=1,
                max_depth=0,
                max_request_retries=0,
                respect_robots_txt=False,
                request_delay_seconds=0,
            ),
            CrawlContext(
                domain="127.0.0.1",
                page_handler=fail_persistence,
            ),
        )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_public_login_page_can_be_scraped(
    test_site_url: str, browser_engine: BrowserCrawlerEngine
) -> None:
    context = CrawlContext(domain="127.0.0.1")

    snapshot = await browser_engine.scrape(
        ScrapePageRequest(url=f"{test_site_url}/test-site/login"),
        context,
    )

    assert snapshot.status_code == 200
    assert "개발용 로그인" in snapshot.html


@pytest.mark.integration
@pytest.mark.asyncio
async def test_browser_crawl_respects_max_pages(
    test_site_url: str, browser_engine: BrowserCrawlerEngine
) -> None:

    result = await browser_engine.crawl(
        CrawlRequest(
            start_url=f"{test_site_url}/test-site/login",
            max_pages=1,
            max_depth=2,
            respect_robots_txt=False,
            request_delay_seconds=0,
        ),
        CrawlContext(domain="127.0.0.1"),
    )

    assert len(result.items) == 1


@pytest.mark.integration
@pytest.mark.asyncio
async def test_default_page_budget_goes_to_articles_after_one_hundred_menus(
    test_site_url: str, browser_engine: BrowserCrawlerEngine
) -> None:
    result = await browser_engine.crawl(
        CrawlRequest(
            start_url=f"{test_site_url}/front",
            respect_robots_txt=False,
            request_delay_seconds=0,
        ),
        CrawlContext(domain="127.0.0.1"),
    )
    assert result.succeeded_pages == 20 and not result.failed_pages
    assert {item.url for item in result.items} == {
        f"{test_site_url}/front",
        *(f"{test_site_url}/article/{index}" for index in range(19)),
    }
