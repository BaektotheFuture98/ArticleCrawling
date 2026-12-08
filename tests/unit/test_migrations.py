from __future__ import annotations

from crawling_mcp.adapters.outbound.persistence.postgres.schema import crawl_target, metadata


def test_schema_has_only_crawl_target() -> None:
    assert set(metadata.tables) == {"crawl_target"}


def test_crawl_target_id_has_database_default() -> None:
    default = crawl_target.c.id.server_default
    assert default is not None and "uuidv7()" in str(default.arg)
