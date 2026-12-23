"""drop handset process contract columns

Revision ID: 20260401_01
Revises: 20260331_01
Create Date: 2026-04-01

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "20260401_01"
down_revision = "20260331_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("handset_processes", schema="engine")}

    if "interface_in" in columns:
        op.drop_column("handset_processes", "interface_in", schema="engine")
    if "interface_out" in columns:
        op.drop_column("handset_processes", "interface_out", schema="engine")
    if "exit_types" in columns:
        op.drop_column("handset_processes", "exit_types", schema="engine")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("handset_processes", schema="engine")}

    if "exit_types" not in columns:
        op.add_column("handset_processes", sa.Column("exit_types", sa.JSON(), nullable=True), schema="engine")
    if "interface_out" not in columns:
        op.add_column("handset_processes", sa.Column("interface_out", sa.JSON(), nullable=True), schema="engine")
    if "interface_in" not in columns:
        op.add_column("handset_processes", sa.Column("interface_in", sa.JSON(), nullable=True), schema="engine")
