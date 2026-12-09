from __future__ import annotations

import sqlalchemy as sa

from crawling_mcp.adapters.outbound.persistence.postgres.schema import crawl_target, metadata


def test_schema_has_only_crawl_target() -> None:
    assert set(metadata.tables) == {"crawl_target"}
    assert set(crawl_target.c.keys()) == {"id", "url", "publisher", "enabled", "last_crawled_at"}


def test_crawl_target_id_is_bigint_identity() -> None:
    assert isinstance(crawl_target.c.id.type, sa.BigInteger)
    identity = crawl_target.c.id.identity
    assert identity is not None and identity.always
