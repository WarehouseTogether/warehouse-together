"""Add optional location geometry in metres.

Revision ID: 20260905_140001
Revises: 20260905_130001
"""

from alembic import op
import sqlalchemy as sa

revision = "20260905_140001"
down_revision = "20260905_130001"
branch_labels = None
depends_on = None


def upgrade():
    for name in ("x", "y", "z", "length", "width", "height"):
        op.add_column("locations", sa.Column(name, sa.Numeric(12, 3), nullable=True), schema="wms")
    for name in ("length", "width", "height"):
        op.create_check_constraint(
            f"ck_locations_{name}_positive", "locations", f"{name} IS NULL OR {name} > 0", schema="wms"
        )


def downgrade():
    for name in ("length", "width", "height"):
        op.drop_constraint(f"ck_locations_{name}_positive", "locations", schema="wms", type_="check")
    for name in ("height", "width", "length", "z", "y", "x"):
        op.drop_column("locations", name, schema="wms")
