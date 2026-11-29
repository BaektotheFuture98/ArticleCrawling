from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

from crawling_mcp.adapters.outbound.persistence.postgres.schema import metadata


def test_schema_has_only_three_postgres_state_tables() -> None:
    assert set(metadata.tables) == {"article_discovery", "crawl_run", "crawl_target"}


def test_migrations_have_one_head_and_do_not_own_legacy_article_table() -> None:
    script = ScriptDirectory.from_config(Config("alembic.ini"))
    assert script.get_heads() == ["20261129_04"]
    for revision in script.walk_revisions():
        migration = Path(revision.path).read_text()
        assert 'op.create_table(\n        "article"' not in migration
        assert 'op.drop_table("article")' not in migration


def test_only_crawler_owned_uuid_ids_have_database_defaults() -> None:
    for table_name in ("crawl_target", "crawl_run"):
        default = metadata.tables[table_name].c.id.server_default
        assert default is not None and "uuidv7()" in str(default.arg)


def test_article_discovery_identity_is_scoped_to_target_and_article() -> None:
    discovery = metadata.tables["article_discovery"]

    assert [column.name for column in discovery.primary_key.columns] == [
        "target_id",
        "article_id",
    ]
    assert set(discovery.columns.keys()) == {
        "target_id",
        "article_id",
        "canonical_url",
        "discovered_at",
    }
    assert {foreign_key.target_fullname for foreign_key in discovery.foreign_keys} == {
        "crawl_target.id"
    }
