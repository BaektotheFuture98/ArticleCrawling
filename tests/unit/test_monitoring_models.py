from __future__ import annotations

from uuid import uuid4

import pytest
from pydantic import ValidationError

from article_crawler.models.monitoring import CollectionResult, CrawlTarget


def target(**updates: object) -> CrawlTarget:
    values: dict[str, object] = {
        "id": 1,
        "url": "https://example.com",
    }
    values.update(updates)
    return CrawlTarget.model_validate(values)


def test_target_uses_public_crawl_with_default_limits() -> None:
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
