from __future__ import annotations

from datetime import UTC, datetime, timedelta

from article_crawler.models.collection.entities import CollectionWindow
from article_crawler.models.collection.policies import DiscoveryWindowPolicy
from article_crawler.models.monitoring import CrawlTarget


def test_first_crawl_looks_back_from_now() -> None:
    now = datetime(2026, 8, 10, 1, 0, tzinfo=UTC)
    target = CrawlTarget(id=1, url="https://example.com/news")
    window = DiscoveryWindowPolicy().calculate(target=target, now=now)

    assert window.start == now - timedelta(minutes=5, seconds=30)
    assert window.end == now - timedelta(seconds=30)


def test_window_looks_back_from_previous_attempt() -> None:
    last_attempt = datetime(2026, 8, 10, 1, 0, tzinfo=UTC)
    now = last_attempt + timedelta(minutes=10)
    target = CrawlTarget(id=1, url="https://example.com/news", last_crawled_at=last_attempt)
    window = DiscoveryWindowPolicy().calculate(target=target, now=now)

    assert window.start == last_attempt - timedelta(minutes=5, seconds=30)
    assert window.end == now - timedelta(seconds=30)


def test_collection_window_is_start_inclusive_end_exclusive_and_rejects_naive_time() -> None:
    start = datetime(2026, 8, 10, 1, 0, tzinfo=UTC)
    end = start + timedelta(hours=1)
    window = CollectionWindow(start=start, end=end)

    assert window.contains(start)
    assert not window.contains(datetime(2026, 8, 10, 1, 30))
    assert not window.contains(end)
    assert not window.contains(None)
