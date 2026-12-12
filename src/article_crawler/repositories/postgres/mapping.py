from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy.engine import RowMapping

from article_crawler.models.monitoring import CrawlTarget

StorageRow = Mapping[str, Any] | RowMapping


def target_from_row(row: StorageRow) -> CrawlTarget:
    return CrawlTarget(
        id=row["id"],
        url=str(row["url"]),
        publisher=row["publisher"],
        enabled=bool(row["enabled"]),
        last_crawled_at=row["last_crawled_at"],
    )
