"""Link article discoveries to canonical URLs independently of article storage."""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20261129_04"
down_revision = "20260817_03"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("article_discovery", sa.Column("canonical_url", sa.Text()))
    op.execute(
        sa.text(
            """
            DO $$
            DECLARE
                legacy_fk name;
            BEGIN
                IF to_regclass('article') IS NOT NULL THEN
                    UPDATE article_discovery AS discovery
                    SET canonical_url = article.url
                    FROM article
                    WHERE article.id = discovery.article_id;

                    FOR legacy_fk IN
                        SELECT conname FROM pg_constraint
                        WHERE contype = 'f'
                          AND conrelid = to_regclass('article_discovery')
                          AND confrelid = to_regclass('article')
                    LOOP
                        EXECUTE format(
                            'ALTER TABLE article_discovery DROP CONSTRAINT %I', legacy_fk
                        );
                    END LOOP;
                END IF;
            END
            $$;
            """
        )
    )
    op.create_unique_constraint(
        "uq_article_discovery_target_url", "article_discovery", ["target_id", "canonical_url"]
    )


def downgrade() -> None:
    op.drop_constraint("uq_article_discovery_target_url", "article_discovery", type_="unique")
    op.drop_column("article_discovery", "canonical_url")
