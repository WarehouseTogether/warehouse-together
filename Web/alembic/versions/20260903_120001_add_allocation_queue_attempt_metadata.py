"""Add attempt metadata for stable replenishment queue rows.

Revision ID: 20260903_120001
Revises: 20260825_120001
Create Date: 2026-09-03 12:00:01
"""

from alembic import op
import sqlalchemy as sa


revision = "20260903_120001"
down_revision = "20260825_120001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "allocation_queue",
        sa.Column(
            "attempt_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        schema="wms",
    )
    op.add_column(
        "allocation_queue",
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        schema="wms",
    )
    op.execute(
        """
        UPDATE wms.allocation_queue
        SET attempt_count = 1,
            last_attempt_at = created_at
        WHERE status IN ('PROCESSING', 'COMPLETED', 'FAILED', 'ERROR')
        """
    )


def downgrade():
    op.drop_column("allocation_queue", "last_attempt_at", schema="wms")
    op.drop_column("allocation_queue", "attempt_count", schema="wms")
