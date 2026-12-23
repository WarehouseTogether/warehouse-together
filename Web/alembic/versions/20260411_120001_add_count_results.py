"""add count results

Revision ID: 20260411_120001
Revises: 20260410_100001
Create Date: 2026-04-11 12:00:01.000000

"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "20260411_120001"
down_revision = "20260410_100001"
branch_labels = None
depends_on = None

SCHEMA = "wms"


def upgrade() -> None:
    op.create_table(
        "count_results",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("submission_id", sa.String(length=36), nullable=False),
        sa.Column("task_header_id", sa.BigInteger(), nullable=True),
        sa.Column("location_id", sa.Text(), nullable=False),
        sa.Column("product_id", sa.Text(), nullable=False),
        sa.Column("owner_id", sa.Text(), nullable=False),
        sa.Column("container_id", sa.String(), nullable=True),
        sa.Column("receipt_id", sa.Text(), nullable=True),
        sa.Column("lot_code", sa.Text(), nullable=True),
        sa.Column("expiry_date", sa.Date(), nullable=True),
        sa.Column("counted_quantity", sa.BigInteger(), nullable=False),
        sa.Column("expected_quantity", sa.BigInteger(), nullable=False),
        sa.Column("variance_quantity", sa.BigInteger(), nullable=False),
        sa.Column("counted_by_user_id", sa.Integer(), nullable=False),
        sa.Column("counted_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["container_id"],
            [f"{SCHEMA}.containers.id"],
        ),
        sa.ForeignKeyConstraint(
            ["counted_by_user_id"],
            ["user.id"],
        ),
        sa.ForeignKeyConstraint(
            ["location_id"],
            [f"{SCHEMA}.locations.id"],
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"],
            [f"{SCHEMA}.owners.id"],
        ),
        sa.ForeignKeyConstraint(
            ["product_id"],
            [f"{SCHEMA}.products.id"],
        ),
        sa.ForeignKeyConstraint(
            ["receipt_id"],
            [f"{SCHEMA}.inbound_receipts.id"],
        ),
        sa.ForeignKeyConstraint(
            ["task_header_id"],
            [f"{SCHEMA}.task_header.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_count_results_submission_id",
        "count_results",
        ["submission_id"],
        unique=False,
        schema=SCHEMA,
    )
    op.create_index(
        "ix_count_results_task_header_id",
        "count_results",
        ["task_header_id"],
        unique=False,
        schema=SCHEMA,
    )
    op.create_index(
        "ix_count_results_location_counted_at",
        "count_results",
        ["location_id", "counted_at"],
        unique=False,
        schema=SCHEMA,
    )
    op.create_index(
        "ix_wms_count_results_owner_id",
        "count_results",
        ["owner_id"],
        unique=False,
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_index("ix_wms_count_results_owner_id", table_name="count_results", schema=SCHEMA)
    op.drop_index("ix_count_results_location_counted_at", table_name="count_results", schema=SCHEMA)
    op.drop_index("ix_count_results_task_header_id", table_name="count_results", schema=SCHEMA)
    op.drop_index("ix_count_results_submission_id", table_name="count_results", schema=SCHEMA)
    op.drop_table("count_results", schema=SCHEMA)
