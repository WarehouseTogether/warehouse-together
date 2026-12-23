"""enforce one live page version

Revision ID: 20260716_120001
Revises: 20260613_130001
Create Date: 2026-07-16 12:00:01.000000
"""

from alembic import op


revision = "20260716_120001"
down_revision = "20260613_130001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Keep the newest live row when legacy/concurrent writes have produced more
    # than one. Repairing first lets the constraint deploy safely on old data.
    op.execute(
        """
        WITH ranked_live_versions AS (
            SELECT
                id,
                ROW_NUMBER() OVER (PARTITION BY page_id ORDER BY id DESC) AS live_rank
            FROM engine.page_versions
            WHERE live_version IS TRUE
        )
        UPDATE engine.page_versions AS page_version
        SET live_version = FALSE
        FROM ranked_live_versions AS ranked
        WHERE page_version.id = ranked.id
          AND ranked.live_rank > 1
        """
    )
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_engine_page_versions_live_page
        ON engine.page_versions (page_id)
        WHERE live_version IS TRUE
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS engine.uq_engine_page_versions_live_page")
