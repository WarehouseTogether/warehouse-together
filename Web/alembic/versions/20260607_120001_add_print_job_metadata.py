"""add print job metadata

Revision ID: 20260607_120001
Revises: 20260606_130001
Create Date: 2026-06-07 12:00:01.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260607_120001"
down_revision = "20260606_130001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "print_job",
        sa.Column("job_metadata", postgresql.JSON(astext_type=sa.Text()), nullable=True),
        schema="engine",
    )


def downgrade() -> None:
    op.drop_column("print_job", "job_metadata", schema="engine")
