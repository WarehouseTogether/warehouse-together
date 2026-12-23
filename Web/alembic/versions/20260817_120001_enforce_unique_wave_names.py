"""enforce unique wave names case-insensitively

Revision ID: 20260817_120001
Revises: 20260815_130001
Create Date: 2026-08-17 12:00:01
"""

from alembic import op


revision = "20260817_120001"
down_revision = "20260815_130001"
branch_labels = None
depends_on = None

SCHEMA = "wms"


def upgrade():
    op.execute(
        f"""
        UPDATE {SCHEMA}.waves w
        SET name = w.name || ' (' || w.id::text || ')'
        FROM (
            SELECT id,
                   ROW_NUMBER() OVER (
                       PARTITION BY lower(btrim(name))
                       ORDER BY id
                   ) AS rn
            FROM {SCHEMA}.waves
            WHERE name IS NOT NULL
              AND btrim(name) <> ''
        ) duplicates
        WHERE w.id = duplicates.id
          AND duplicates.rn > 1
        """
    )
    op.execute(
        f"""
        CREATE UNIQUE INDEX uq_waves_name_ci
        ON {SCHEMA}.waves (lower(btrim(name)))
        """
    )


def downgrade():
    op.execute(f"DROP INDEX IF EXISTS {SCHEMA}.uq_waves_name_ci")
