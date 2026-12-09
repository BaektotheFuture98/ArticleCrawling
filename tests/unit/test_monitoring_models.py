from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from pydantic import ValidationError

from crawling_mcp.domain.monitoring import CollectionResult, CrawlTarget


def target(**updates: object) -> CrawlTarget:
    values: dict[str, object] = {
        "id": 1,
        "url": "https://example.com",
    }
    values.update(updates)
    return CrawlTarget.model_validate(values)


def test_enabled_target_is_due_at_next_crawl_time() -> None:
    now = datetime(2026, 8, 10, 1, 0, tzinfo=UTC)
    interval = timedelta(minutes=5)
    last_crawled_at = now - interval

    assert target().is_due(now, collection_interval=interval)
    assert target(last_crawled_at=last_crawled_at).is_due(now, collection_interval=interval)
    assert not target(last_crawled_at=last_crawled_at + timedelta(seconds=1)).is_due(
        now, collection_interval=interval
    )
    assert not target(enabled=False).is_due(now, collection_interval=interval)


def test_target_uses_public_auto_crawl_with_default_limits() -> None:
    request = target().to_crawl_request()

    assert request.start_url == "https://example.com"
    assert request.auth_profile is None
    assert request.max_pages == 20
    assert request.max_depth == 2


def test_collection_result_enforces_discovery_counter_invariant() -> None:
    result = CollectionResult(
        target_id=1,
        crawl_run_id=uuid4(),
        discovered_articles=3,
        inserted_articles=1,
        duplicate_articles=2,
    )

    assert result.discovered_articles == result.inserted_articles + result.duplicate_articles

    with pytest.raises(ValidationError):
        CollectionResult(
            target_id=1,
            crawl_run_id=uuid4(),
            discovered_articles=3,
            inserted_articles=1,
            duplicate_articles=1,
        )
