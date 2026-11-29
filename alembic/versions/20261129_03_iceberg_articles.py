"""Detach existing crawler state from PostgreSQL article storage."""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20261129_03"
down_revision = "20260817_02"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for constraint in sa.inspect(op.get_bind()).get_foreign_keys("article_crawl_state"):
        if constraint["referred_table"] == "article":
            name = constraint.get("name")
            if name is None:
                raise RuntimeError("could not resolve the legacy article foreign key")
            op.drop_constraint(name, "article_crawl_state", type_="foreignkey")

    # A legacy 304 cannot populate an Iceberg table that has not seen the article.
    op.execute(
        sa.text(
            "UPDATE article_crawl_state SET etag = NULL, last_modified = NULL "
            "WHERE etag IS NOT NULL OR last_modified IS NOT NULL"
        )
    )


def downgrade() -> None:
    # Fresh installs no longer depend on the legacy table in the earlier revision either.
    # Iceberg identities may have no corresponding PostgreSQL row.
    pass
