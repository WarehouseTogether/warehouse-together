"""rename purchase orders to inbound orders

Revision ID: 20260509_120001
Revises: 20260508_120001
Create Date: 2026-05-09 12:00:01.000000

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision = "20260509_120001"
down_revision = "20260508_120001"
branch_labels = None
depends_on = None

SCHEMA = "wms"
PURCHASE_ORDER_TYPE = "PURCHASE_ORDER"


def _inspector():
    return inspect(op.get_bind())


def _table_exists(table_name: str) -> bool:
    return table_name in _inspector().get_table_names(schema=SCHEMA)


def _view_exists(view_name: str) -> bool:
    return view_name in _inspector().get_view_names(schema=SCHEMA)


def _column_exists(table_name: str, column_name: str) -> bool:
    if not _table_exists(table_name):
        return False
    return any(column["name"] == column_name for column in _inspector().get_columns(table_name, schema=SCHEMA))


def _row_count(table_name: str) -> int:
    return int(op.get_bind().execute(sa.text(f"SELECT COUNT(*) FROM {SCHEMA}.{table_name}")).scalar() or 0)


def _remove_empty_new_tables_if_old_tables_exist() -> None:
    old_tables_exist = _table_exists("purchase_orders") or _table_exists("purchase_order_lines")
    new_tables_exist = _table_exists("inbound_orders") or _table_exists("inbound_order_lines")
    if not old_tables_exist or not new_tables_exist:
        return

    new_counts = []
    if _table_exists("inbound_order_lines"):
        new_counts.append(("inbound_order_lines", _row_count("inbound_order_lines")))
    if _table_exists("inbound_orders"):
        new_counts.append(("inbound_orders", _row_count("inbound_orders")))
    populated = [name for name, count in new_counts if count > 0]
    if populated:
        raise RuntimeError(
            "Both purchase order and inbound order tables exist, and the inbound order tables contain data. "
            f"Resolve these tables manually before migrating: {', '.join(populated)}"
        )

    if _table_exists("inbound_order_lines"):
        op.drop_table("inbound_order_lines", schema=SCHEMA)
    if _table_exists("inbound_orders"):
        op.drop_table("inbound_orders", schema=SCHEMA)


def _drop_purchase_order_views() -> None:
    if _view_exists("purchase_order_lines"):
        op.execute(f"DROP VIEW {SCHEMA}.purchase_order_lines")
    if _view_exists("purchase_orders"):
        op.execute(f"DROP VIEW {SCHEMA}.purchase_orders")


def _create_purchase_order_views() -> None:
    op.execute(
        f"""
        CREATE OR REPLACE VIEW {SCHEMA}.purchase_orders AS
        SELECT
            id,
            owner_id,
            status,
            supplier,
            expected_arrival_date,
            creation_date,
            closure_date
        FROM {SCHEMA}.inbound_orders
        WHERE type = '{PURCHASE_ORDER_TYPE}'
        """
    )
    op.execute(
        f"""
        CREATE OR REPLACE VIEW {SCHEMA}.purchase_order_lines AS
        SELECT
            id,
            inbound_order_id AS purchase_order_id,
            product_id,
            expected_quantity,
            status
        FROM {SCHEMA}.inbound_order_lines
        """
    )


def upgrade() -> None:
    _drop_purchase_order_views()
    _remove_empty_new_tables_if_old_tables_exist()

    if _table_exists("purchase_order_lines") and not _table_exists("inbound_order_lines"):
        op.rename_table("purchase_order_lines", "inbound_order_lines", schema=SCHEMA)

    if _table_exists("purchase_orders") and not _table_exists("inbound_orders"):
        op.rename_table("purchase_orders", "inbound_orders", schema=SCHEMA)

    if _column_exists("inbound_order_lines", "purchase_order_id") and not _column_exists(
        "inbound_order_lines", "inbound_order_id"
    ):
        op.alter_column(
            "inbound_order_lines",
            "purchase_order_id",
            new_column_name="inbound_order_id",
            existing_type=sa.String(),
            schema=SCHEMA,
        )

    if _table_exists("inbound_orders") and not _column_exists("inbound_orders", "type"):
        op.add_column(
            "inbound_orders",
            sa.Column("type", sa.String(), nullable=False, server_default=PURCHASE_ORDER_TYPE),
            schema=SCHEMA,
        )

    if _table_exists("inbound_orders") and _table_exists("inbound_order_lines"):
        _create_purchase_order_views()


def downgrade() -> None:
    _drop_purchase_order_views()

    if _column_exists("inbound_order_lines", "inbound_order_id") and not _column_exists(
        "inbound_order_lines", "purchase_order_id"
    ):
        op.alter_column(
            "inbound_order_lines",
            "inbound_order_id",
            new_column_name="purchase_order_id",
            existing_type=sa.String(),
            schema=SCHEMA,
        )

    if _table_exists("inbound_order_lines") and not _table_exists("purchase_order_lines"):
        op.rename_table("inbound_order_lines", "purchase_order_lines", schema=SCHEMA)

    if _table_exists("inbound_orders") and not _table_exists("purchase_orders"):
        if _column_exists("inbound_orders", "type"):
            op.drop_column("inbound_orders", "type", schema=SCHEMA)
        op.rename_table("inbound_orders", "purchase_orders", schema=SCHEMA)
