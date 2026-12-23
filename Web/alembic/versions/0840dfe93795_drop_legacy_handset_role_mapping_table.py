"""drop legacy handset role mapping table

Revision ID: 0840dfe93795
Revises: 20260125_01
Create Date: 2026-01-28

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '0840dfe93795'
down_revision = '20260125_01'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_table("roles_handset_processes", schema="engine")


def downgrade() -> None:
    op.create_table(
        "roles_handset_processes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("process_id", sa.Integer(), sa.ForeignKey("engine.handset_processes.id")),
        sa.Column("role_id", sa.Integer(), sa.ForeignKey("role.id")),
        schema="engine",
    )
