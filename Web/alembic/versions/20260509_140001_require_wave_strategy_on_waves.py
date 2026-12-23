"""require wave strategy on waves

Revision ID: 20260509_140001
Revises: 20260509_130001
Create Date: 2026-05-09 14:00:01.000000

"""

from alembic import op
import sqlalchemy as sa


revision = "20260509_140001"
down_revision = "20260509_130001"
branch_labels = None
depends_on = None

SCHEMA = "wms"


def upgrade() -> None:
    bind = op.get_bind()

    bind.execute(
        sa.text(
            f"""
            UPDATE {SCHEMA}.waves AS w
            SET wave_strategy_id = wp.wave_strategy_id
            FROM {SCHEMA}.wave_profiles AS wp
            WHERE w.wave_profile_id = wp.id
              AND w.wave_strategy_id IS NULL
              AND wp.wave_strategy_id IS NOT NULL
            """
        )
    )

    bind.execute(
        sa.text(
            f"""
            UPDATE {SCHEMA}.waves
            SET wave_strategy_id = 'default'
            WHERE wave_strategy_id IS NULL
              AND EXISTS (
                  SELECT 1
                  FROM {SCHEMA}.wave_strategies
                  WHERE id = 'default'
              )
            """
        )
    )

    remaining_nulls = bind.execute(
        sa.text(f"SELECT COUNT(*) FROM {SCHEMA}.waves WHERE wave_strategy_id IS NULL")
    ).scalar()
    if remaining_nulls:
        raise RuntimeError(
            "Cannot make wms.waves.wave_strategy_id NOT NULL while waves remain without a strategy."
        )

    op.alter_column(
        "waves",
        "wave_strategy_id",
        existing_type=sa.String(length=100),
        nullable=False,
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.alter_column(
        "waves",
        "wave_strategy_id",
        existing_type=sa.String(length=100),
        nullable=True,
        schema=SCHEMA,
    )
