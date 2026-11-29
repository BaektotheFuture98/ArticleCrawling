from __future__ import annotations

from pathlib import Path

import pytest

from crawling_mcp.adapters.outbound.crawling.http_engine import HttpCrawlerEngine
from crawling_mcp.adapters.outbound.crawling.router import PageRouter
from crawling_mcp.adapters.outbound.extraction.pages.example import ExampleExtractor
from crawling_mcp.adapters.outbound.extraction.pages.generic import GenericExtractor
from crawling_mcp.adapters.outbound.extraction.pages.registry import ExtractorRegistry
from crawling_mcp.adapters.outbound.network.security import UrlSecurityValidator
from crawling_mcp.bootstrap import build_container
from crawling_mcp.bootstrap.config import Settings
from crawling_mcp.domain.models import (
    CrawlCacheEntry,
    CrawlContext,
    CrawlExecution,
    CrawlRequest,
    PageItem,
    PageSnapshot,
    ScrapePageRequest,
)


def make_engine() -> HttpCrawlerEngine:
    validator = UrlSecurityValidator(allow_private_networks=True)
    extractors = ExtractorRegistry(default=GenericExtractor())
    extractors.register("127.0.0.1", ExampleExtractor())
    return HttpCrawlerEngine(validator=validator, extractors=extractors, router=PageRouter())


@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.parametrize(("mode", "expected_bodies"), [("auto", 1), ("http", 0)])
async def test_dynamic_article_body_is_retried_only_in_auto_mode(
    test_site_url: str, mode: str, expected_bodies: int
) -> None:
    container = build_container(
        Settings(_env_file=None, repository="memory", allow_private_networks=True)
    )
    bodies: list[str] = []

    async def observe(snapshot: PageSnapshot, items: list[PageItem]) -> None:
        extractor = container.article_extractor_registry.get("127.0.0.1")
        bodies.extend(article.content for article in await extractor.extract_articles(snapshot))

    await container.start()
    try:
        result = await container.crawl_service.crawl_site(
            CrawlRequest(
                start_url=f"{test_site_url}/test-site/dynamic-news",
                crawl_mode=mode,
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

    assert result.succeeded_pages == 2
    assert result.failed_pages == 0
    assert bodies == ["The full story becomes visible after rendering."] * expected_bodies


@pytest.mark.integration
@pytest.mark.asyncio
async def test_auto_counts_article_as_failed_when_rendering_cannot_supply_body(
    test_site_url: str,
) -> None:
    container = build_container(
        Settings(_env_file=None, repository="memory", allow_private_networks=True)
    )
    await container.start()
    try:
        result = await container.crawl_service.crawl_site(
            CrawlRequest(
                start_url=f"{test_site_url}/test-site/dynamic-news/story?render_body=false",
                max_pages=1,
                request_delay_seconds=0,
            ),
            execution=CrawlExecution(persist_result=False, collect_items=False),
        )
    finally:
        await container.close()

    assert result.visited_pages == result.failed_pages == 1
    assert result.succeeded_pages == 0
    assert result.failures[0].details["reason"] == "article_body_unavailable"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_http_page_handler_failure_propagates_to_caller(test_site_url: str) -> None:
    async def fail_persistence(snapshot: PageSnapshot, items: list[PageItem]) -> None:
        del snapshot, items
        raise ConnectionError("database unavailable")

    with pytest.raises(ConnectionError, match="database unavailable"):
        await make_engine().crawl(
            CrawlRequest(
                start_url=f"{test_site_url}/test-site/login",
                crawl_mode="http",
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
async def test_public_login_page_can_be_scraped(test_site_url: str) -> None:
    engine = make_engine()
    context = CrawlContext(domain="127.0.0.1")

    snapshot = await engine.scrape(
        ScrapePageRequest(url=f"{test_site_url}/test-site/login", crawl_mode="http"),
        context,
    )

    assert snapshot.status_code == 200
    assert "개발용 로그인" in snapshot.html
    assert not (Path("storage/request_queues") / f"scrape-{context.job_id}").exists()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_http_crawl_respects_max_pages(test_site_url: str) -> None:
    engine = make_engine()

    result = await engine.crawl(
        CrawlRequest(
            start_url=f"{test_site_url}/test-site/login",
            crawl_mode="http",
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
@pytest.mark.parametrize("max_pages", [2, 5])
async def test_http_crawl_prioritizes_discovery_over_cached_pages(
    test_site_url: str, max_pages: int
) -> None:
    cached_url = f"{test_site_url}/test-site/cacheable"
    result = await make_engine().crawl(
        CrawlRequest(
            start_url=f"{test_site_url}/test-site/many-links",
            crawl_mode="http",
            max_pages=max_pages,
            max_depth=1,
            respect_robots_txt=False,
            request_delay_seconds=0,
        ),
        CrawlContext(
            domain="127.0.0.1",
            cache_entries={cached_url: CrawlCacheEntry(url=cached_url, depth=1)},
        ),
    )

    urls = {item.url for item in result.items}
    assert f"{test_site_url}/test-site/login?item=1" in urls
    assert (cached_url in urls) == (max_pages == 5)
    assert result.visited_pages == max_pages


@pytest.mark.integration
@pytest.mark.asyncio
async def test_http_conditional_request_returns_not_modified_observation(
    test_site_url: str,
) -> None:
    engine = make_engine()
    url = f"{test_site_url}/test-site/cacheable"
    first = await engine.scrape(
        ScrapePageRequest(url=url, crawl_mode="http"),
        CrawlContext(domain="127.0.0.1"),
    )
    observed: list[PageSnapshot] = []

    async def not_modified(snapshot: PageSnapshot) -> None:
        observed.append(snapshot)

    second = await engine.scrape(
        ScrapePageRequest(url=url, crawl_mode="http"),
        CrawlContext(
            domain="127.0.0.1",
            cache_entries={
                url: CrawlCacheEntry(
                    url=url,
                    etag=first.headers["etag"],
                    last_modified=first.headers["last-modified"],
                )
            },
            not_modified_handler=not_modified,
        ),
    )

    assert second.status_code == 304
    assert second.not_modified
    assert observed == [second]


@pytest.mark.integration
@pytest.mark.asyncio
async def test_http_not_modified_handler_failure_propagates_to_caller(
    test_site_url: str,
) -> None:
    engine = make_engine()
    url = f"{test_site_url}/test-site/cacheable"
    first = await engine.scrape(
        ScrapePageRequest(url=url, crawl_mode="http"),
        CrawlContext(domain="127.0.0.1"),
    )

    async def fail_persistence(snapshot: PageSnapshot) -> None:
        del snapshot
        raise ConnectionError("database unavailable")

    with pytest.raises(ConnectionError, match="database unavailable"):
        await engine.scrape(
            ScrapePageRequest(url=url, crawl_mode="http"),
            CrawlContext(
                domain="127.0.0.1",
                cache_entries={
                    url: CrawlCacheEntry(
                        url=url,
                        etag=first.headers["etag"],
                        last_modified=first.headers["last-modified"],
                    )
                },
                not_modified_handler=fail_persistence,
            ),
        )
