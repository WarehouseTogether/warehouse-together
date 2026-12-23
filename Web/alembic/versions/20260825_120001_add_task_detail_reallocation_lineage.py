"""Add task-detail lineage for inline short reallocation.

Revision ID: 20260825_120001
Revises: 20260823_130001
Create Date: 2026-08-25 12:00:01
"""

from alembic import op
import sqlalchemy as sa


revision = "20260825_120001"
down_revision = "20260823_130001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "task_detail",
        sa.Column("reallocated_from_task_detail_id", sa.BigInteger(), nullable=True),
        schema="wms",
    )
    op.create_foreign_key(
        "fk_task_detail_reallocated_from_task_detail",
        "task_detail",
        "task_detail",
        ["reallocated_from_task_detail_id"],
        ["id"],
        source_schema="wms",
        referent_schema="wms",
    )
    op.create_index(
        "ix_wms_task_detail_reallocated_from_task_detail_id",
        "task_detail",
        ["reallocated_from_task_detail_id"],
        schema="wms",
    )


def downgrade():
    op.drop_index(
        "ix_wms_task_detail_reallocated_from_task_detail_id",
        table_name="task_detail",
        schema="wms",
    )
    op.drop_constraint(
        "fk_task_detail_reallocated_from_task_detail",
        "task_detail",
        schema="wms",
        type_="foreignkey",
    )
    op.drop_column(
        "task_detail",
        "reallocated_from_task_detail_id",
        schema="wms",
    )
