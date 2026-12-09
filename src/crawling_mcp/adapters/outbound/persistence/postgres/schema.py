from __future__ import annotations

import sqlalchemy as sa

metadata = sa.MetaData(
    naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_name)s",
        "uq": "uq_%(table_name)s_%(column_0_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    }
)


crawl_target = sa.Table(
    "crawl_target",
    metadata,
    sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
    sa.Column("url", sa.Text(), nullable=False, unique=True),
    sa.Column("publisher", sa.Text(), nullable=True),
    sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
    sa.Column("last_crawled_at", sa.DateTime(timezone=True), nullable=True),
)
sa.Index(
    "ix_crawl_target_due",
    crawl_target.c.enabled,
    crawl_target.c.last_crawled_at,
)
