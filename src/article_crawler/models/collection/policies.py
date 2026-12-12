from __future__ import annotations

from datetime import datetime, timedelta

from article_crawler.models.collection.entities import CollectionWindow, as_utc
from article_crawler.models.monitoring import CrawlTarget

_PUBLICATION_LAG = timedelta(seconds=30)
_COLLECTION_OVERLAP = timedelta(minutes=5)


class DiscoveryWindowPolicy:
    def calculate(self, *, target: CrawlTarget, now: datetime) -> CollectionWindow:
        current = as_utc(now)
        end = current - _PUBLICATION_LAG
        previous = as_utc(target.last_crawled_at) if target.last_crawled_at is not None else current
        start = previous - _PUBLICATION_LAG - _COLLECTION_OVERLAP
        if end < start:
            end = start
        return CollectionWindow(start=start, end=end)
