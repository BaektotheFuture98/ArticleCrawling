"""One-off staging of reviewed article corrections into a new Iceberg table."""

from collections.abc import Mapping
from typing import Any

import pyarrow as pa
from pyiceberg.catalog import Catalog

from article_crawler.models.articles import Article, ArticleCandidate
from article_crawler.models.policies import normalize_url
from article_crawler.repositories.iceberg import _ARTICLE_SCHEMA


def _candidate(row: dict[str, Any], correction: Mapping[str, Any]) -> ArticleCandidate:
    values = dict(row)
    values.pop("id", None)
    values.pop("ingested_at", None)
    for previous, current in (("title", "ar_title"), ("content", "ar_content")):
        if previous in values and current not in values:
            values[current] = values.pop(previous)
    if isinstance(values.get("reporter"), str):
        reporter = values["reporter"].strip()
        values["reporter"] = [reporter] if reporter else None
    if "canonical_url" in correction:
        raise ValueError("Corrections cannot replace article identity")
    values.update(correction)
    if not values.get("collected_at"):
        raise ValueError("Original collection time is required for migration")
    return ArticleCandidate.model_validate(values)


def stage_articles(
    catalog: Catalog,
    source: str,
    destination: str,
    corrections: Mapping[str, Mapping[str, Any]],
) -> int:
    """Read one source snapshot. Publish only to a previously unused catalog name."""
    if source == destination or catalog.table_exists(destination):
        raise ValueError("Choose a new destination table")
    patches = {normalize_url(key): value for key, value in corrections.items()}
    if len(patches) != len(corrections):
        raise ValueError("Duplicate correction identity")
    reader = catalog.load_table(source).scan().to_arrow_batch_reader()
    seen: set[str] = set()
    with catalog.create_table_transaction(destination, schema=_ARTICLE_SCHEMA) as transaction:
        for batch in reader:
            rows = []
            for row in batch.to_pylist():
                key = normalize_url(row["canonical_url"])
                if key in seen:
                    raise ValueError("Duplicate source identity")
                seen.add(key)
                candidate = _candidate(row, patches.pop(key, {}))
                rows.append(Article.for_insert(candidate).model_dump())
            if rows:
                transaction.append(pa.Table.from_pylist(rows, schema=_ARTICLE_SCHEMA))
        if patches:
            raise ValueError("Correction references an unknown article")
    return len(seen)
