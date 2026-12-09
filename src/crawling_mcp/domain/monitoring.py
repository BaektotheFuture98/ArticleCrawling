from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from crawling_mcp.domain.models import CrawlRequest


class CrawlTarget(BaseModel):
    """Persisted bounded crawl schedule and operational state."""

    model_config = ConfigDict(extra="forbid")

    id: int
    url: str = Field(min_length=1, max_length=4096)
    publisher: str | None = None
    enabled: bool = True
    last_crawled_at: datetime | None = None

    def scheduled_crawl_at(self, collection_interval: timedelta) -> datetime | None:
        if self.last_crawled_at is None:
            return None
        return self.last_crawled_at + collection_interval

    def is_due(self, now: datetime, *, collection_interval: timedelta) -> bool:
        if not self.enabled:
            return False
        due_at = self.scheduled_crawl_at(collection_interval)
        return due_at is None or due_at <= now

    def to_crawl_request(self) -> CrawlRequest:
        return CrawlRequest(start_url=self.url)


class CrawlTargetStatus(CrawlTarget):
    next_crawl_at: datetime | None


class CrawlTargetCreate(BaseModel):
    """Client-owned target fields; PostgreSQL generates the target ID."""

    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=1, max_length=4096)
    publisher: str | None = None
    enabled: bool = True


class ConfigureTargetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_id: int | None = None
    url: str | None = Field(default=None, min_length=1, max_length=4096)
    publisher: str | None = None
    enabled: bool | None = None


class CollectionResult(BaseModel):
    target_id: int
    crawl_run_id: UUID
    visited_pages: int = 0
    discovered_articles: int = 0
    inserted_articles: int = 0
    duplicate_articles: int = 0
    failed_pages: int = 0

    @model_validator(mode="after")
    def validate_counts(self) -> CollectionResult:
        if self.discovered_articles != self.inserted_articles + self.duplicate_articles:
            raise ValueError("discovered articles must equal inserted plus duplicate articles")
        return self
