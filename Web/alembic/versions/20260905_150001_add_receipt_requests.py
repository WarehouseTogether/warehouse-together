"""Persist receipt retry results atomically with inventory changes."""

from alembic import op
import sqlalchemy as sa

revision = "20260905_150001"
down_revision = "20260905_140001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "receipt_requests",
        sa.Column("actor", sa.String(255), primary_key=True),
        sa.Column("request_key", sa.String(128), primary_key=True),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("response", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        schema="wms",
    )


def downgrade():
    op.drop_table("receipt_requests", schema="wms")
