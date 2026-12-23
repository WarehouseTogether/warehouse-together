"""split orderline quantity into ordered and fulfilment targets

Revision ID: 20260823_120001
Revises: 20260822_140001
Create Date: 2026-08-23 12:00:01
"""

from alembic import op
import sqlalchemy as sa


revision = "20260823_120001"
down_revision = "20260822_140001"
branch_labels = None
depends_on = None


SCHEMA = "wms"
TABLE = "orderlines"


def upgrade() -> None:
    op.add_column(
        TABLE,
        sa.Column("ordered_quantity", sa.Integer(), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        TABLE,
        sa.Column("fulfilment_quantity", sa.Integer(), nullable=True),
        schema=SCHEMA,
    )

    # Historical null quantities have never represented executable demand.
    # Preserve them as zero while splitting the old ambiguous field.
    op.execute(
        sa.text(
            """
            UPDATE wms.orderlines
            SET ordered_quantity = COALESCE(quantity, 0),
                fulfilment_quantity = COALESCE(quantity, 0)
            """
        )
    )

    op.alter_column(TABLE, "ordered_quantity", nullable=False, schema=SCHEMA)
    op.alter_column(TABLE, "fulfilment_quantity", nullable=False, schema=SCHEMA)
    op.create_check_constraint(
        "ck_orderlines_ordered_quantity_nonnegative",
        TABLE,
        "ordered_quantity >= 0",
        schema=SCHEMA,
    )
    op.create_check_constraint(
        "ck_orderlines_fulfilment_quantity_nonnegative",
        TABLE,
        "fulfilment_quantity >= 0",
        schema=SCHEMA,
    )
    op.drop_column(TABLE, "quantity", schema=SCHEMA)
    op.create_table(
        "orderline_quantity_adjustments",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("orderline_id", sa.String(), nullable=False),
        sa.Column("previous_fulfilment_quantity", sa.Integer(), nullable=False),
        sa.Column("new_fulfilment_quantity", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=255), nullable=False),
        sa.Column("changed_by_user_id", sa.Integer(), nullable=True),
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "previous_fulfilment_quantity >= 0",
            name="ck_orderline_quantity_adjustments_previous_nonnegative",
        ),
        sa.CheckConstraint(
            "new_fulfilment_quantity >= 0",
            name="ck_orderline_quantity_adjustments_new_nonnegative",
        ),
        sa.ForeignKeyConstraint(
            ["changed_by_user_id"],
            ["user.id"],
        ),
        sa.ForeignKeyConstraint(
            ["orderline_id"],
            ["wms.orderlines.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_wms_orderline_quantity_adjustments_orderline_id",
        "orderline_quantity_adjustments",
        ["orderline_id"],
        unique=False,
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.add_column(
        TABLE,
        sa.Column("quantity", sa.Integer(), nullable=True),
        schema=SCHEMA,
    )
    op.execute(
        sa.text(
            """
            UPDATE wms.orderlines
            SET quantity = fulfilment_quantity
            """
        )
    )
    op.drop_index(
        "ix_wms_orderline_quantity_adjustments_orderline_id",
        table_name="orderline_quantity_adjustments",
        schema=SCHEMA,
    )
    op.drop_table("orderline_quantity_adjustments", schema=SCHEMA)
    op.drop_constraint(
        "ck_orderlines_fulfilment_quantity_nonnegative",
        TABLE,
        type_="check",
        schema=SCHEMA,
    )
    op.drop_constraint(
        "ck_orderlines_ordered_quantity_nonnegative",
        TABLE,
        type_="check",
        schema=SCHEMA,
    )
    op.drop_column(TABLE, "fulfilment_quantity", schema=SCHEMA)
    op.drop_column(TABLE, "ordered_quantity", schema=SCHEMA)
