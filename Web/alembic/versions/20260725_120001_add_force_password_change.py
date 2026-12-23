"""add required password change flag

Revision ID: 20260725_120001
Revises: 20260719_120001
Create Date: 2026-07-25 12:00:01
"""

from alembic import op
import sqlalchemy as sa


revision = "20260725_120001"
down_revision = "20260719_120001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "user",
        sa.Column(
            "force_password_change",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )


def downgrade():
    op.drop_column("user", "force_password_change")
