"""default products active to true

Revision ID: 20260525_140001
Revises: 20260525_130001
Create Date: 2026-05-25 14:00:01.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "20260525_140001"
down_revision = "20260525_130001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "products",
        "active",
        schema="wms",
        server_default=sa.text("true"),
        existing_type=sa.Boolean(),
        existing_nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        "products",
        "active",
        schema="wms",
        server_default=None,
        existing_type=sa.Boolean(),
        existing_nullable=False,
    )
