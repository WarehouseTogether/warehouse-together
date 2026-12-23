"""add receipt tracking and negative location flags

Revision ID: 20260410_100001
Revises: 20260408_130001
Create Date: 2026-04-10 10:00:01.000000

"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "20260410_100001"
down_revision = "20260408_130001"
branch_labels = None
depends_on = None

SCHEMA = "wms"


def upgrade() -> None:
    op.add_column(
        "products",
        sa.Column("receipt_tracked", sa.Boolean(), nullable=False, server_default=sa.false()),
        schema=SCHEMA,
    )
    op.add_column(
        "location_types",
        sa.Column("allow_negative_inventory", sa.Boolean(), nullable=False, server_default=sa.false()),
        schema=SCHEMA,
    )

    op.alter_column("products", "receipt_tracked", server_default=None, schema=SCHEMA)
    op.alter_column("location_types", "allow_negative_inventory", server_default=None, schema=SCHEMA)


def downgrade() -> None:
    op.drop_column("location_types", "allow_negative_inventory", schema=SCHEMA)
    op.drop_column("products", "receipt_tracked", schema=SCHEMA)
