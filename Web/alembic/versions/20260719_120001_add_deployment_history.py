"""add deployment lifecycle history

Revision ID: 20260719_120001
Revises: 20260718_120001
Create Date: 2026-07-19 12:00:01
"""

from alembic import op
import sqlalchemy as sa


revision = "20260719_120001"
down_revision = "20260718_120001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "deployment_history",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("operation", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("from_version", sa.String(length=64), nullable=True),
        sa.Column("target_version", sa.String(length=64), nullable=False),
        sa.Column("schema_version", sa.String(length=64), nullable=True),
        sa.Column("page_catalog_version", sa.String(length=64), nullable=True),
        sa.Column("process_catalog_version", sa.String(length=64), nullable=True),
        sa.Column("engine_catalog_version", sa.String(length=64), nullable=True),
        sa.Column("backup_file", sa.Text(), nullable=True),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        schema="engine",
    )
    op.create_index(
        "ix_deployment_history_finished_at",
        "deployment_history",
        ["finished_at"],
        unique=False,
        schema="engine",
    )
    op.create_table(
        "engine_setup_catalog_state",
        sa.Column("item_type", sa.String(length=32), nullable=False),
        sa.Column("item_key", sa.Text(), nullable=False),
        sa.Column("catalog_version", sa.String(length=64), nullable=False),
        sa.Column("metadata_hash", sa.String(length=71), nullable=False),
        sa.Column("applied_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("item_type", "item_key"),
        schema="engine",
    )


def downgrade():
    op.drop_table("engine_setup_catalog_state", schema="engine")
    op.drop_index("ix_deployment_history_finished_at", table_name="deployment_history", schema="engine")
    op.drop_table("deployment_history", schema="engine")
