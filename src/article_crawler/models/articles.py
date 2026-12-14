from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, field_validator

from article_crawler.models.models import utc_now
from article_crawler.models.policies import normalize_url

NonEmpty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class _ArticleFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    canonical_url: NonEmpty
    ar_title: NonEmpty
    reporter: list[NonEmpty] | None = None
    published_at: AwareDatetime | None = None
    category: NonEmpty | None = None
    subcategory: NonEmpty | None = None
    collected_at: AwareDatetime

    @field_validator("canonical_url")
    @classmethod
    def normalize_identity(cls, value: str) -> str:
        return normalize_url(value)

    @field_validator("category", "subcategory", "publisher", mode="before", check_fields=False)
    @classmethod
    def null_if_blank(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("reporter")
    @classmethod
    def unique_names(cls, names: list[str] | None) -> list[str] | None:
        return list(dict.fromkeys(names)) if names else None

    @field_validator("published_at", "collected_at", "ingested_at", check_fields=False)
    @classmethod
    def as_utc(cls, value: datetime | None) -> datetime | None:
        return value.astimezone(UTC) if value is not None else None


class ArticleCandidate(_ArticleFields):
    """Collected page data before resolving the target's publisher."""

    ar_content: NonEmpty
    publisher: NonEmpty | None = None
    collected_at: AwareDatetime = Field(default_factory=utc_now)


class ArticleMetadata(_ArticleFields):
    publisher: NonEmpty
    ingested_at: AwareDatetime


class Article(ArticleMetadata):
    ar_content: NonEmpty

    @classmethod
    def for_insert(cls, candidate: ArticleCandidate) -> Article:
        return cls(**candidate.model_dump(), ingested_at=utc_now())


class ArticleInsertResult(BaseModel):
    """Result of a conflict-safe insert by canonical URL."""

    model_config = ConfigDict(frozen=True)

    article: Article
    inserted: bool


class ArticleExtractionMetadata(BaseModel):
    """Optional adapter diagnostics kept outside final article persistence."""

    extractor: str
    values: dict[str, Any] = Field(default_factory=dict)
