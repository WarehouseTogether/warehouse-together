"""drop handset_process_versions

Revision ID: 20260331_01
Revises: 0840dfe93795, 20260207_163107, 6f45ddb0d0a7, a5c43d9f861a
Create Date: 2026-03-31

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "20260331_01"
down_revision = ("0840dfe93795", "20260207_163107", "6f45ddb0d0a7", "a5c43d9f861a")
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("handset_process_versions", schema="engine"):
        op.drop_table("handset_process_versions", schema="engine")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("handset_process_versions", schema="engine"):
        op.create_table(
            "handset_process_versions",
            sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
            sa.Column("process_id", sa.BigInteger(), sa.ForeignKey("engine.handset_processes.id"), nullable=False),
            sa.Column("version", sa.String(), nullable=False),
            sa.Column("design_json", sa.JSON(), nullable=True),
            sa.Column("generated_code", sa.Text(), nullable=True),
            sa.Column("live_version", sa.Boolean(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_by", sa.String(), nullable=True),
            sa.Column("notes", sa.Text(), nullable=True),
            schema="engine",
        )
