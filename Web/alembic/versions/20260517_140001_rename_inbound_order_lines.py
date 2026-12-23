"""rename inbound order lines table

Revision ID: 20260517_140001
Revises: 20260517_130001
Create Date: 2026-05-17 14:00:01.000000

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision = "20260517_140001"
down_revision = "20260517_130001"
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


def _row_count(table_name: str) -> int:
    return int(op.get_bind().execute(sa.text(f"SELECT COUNT(*) FROM {SCHEMA}.{table_name}")).scalar() or 0)


def _drop_purchase_order_lines_view() -> None:
    if _view_exists("purchase_order_lines"):
        op.execute(f"DROP VIEW {SCHEMA}.purchase_order_lines")


def _create_purchase_order_lines_view() -> None:
    op.execute(
        f"""
        CREATE OR REPLACE VIEW {SCHEMA}.purchase_order_lines AS
        SELECT
            id,
            inbound_order_id AS purchase_order_id,
            product_id,
            expected_quantity,
            status
        FROM {SCHEMA}.inbound_orderlines
        """
    )


def _create_purchase_order_lines_view_legacy() -> None:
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
    _drop_purchase_order_lines_view()

    if _table_exists("inbound_order_lines") and not _table_exists("inbound_orderlines"):
        op.rename_table("inbound_order_lines", "inbound_orderlines", schema=SCHEMA)
    elif _table_exists("inbound_order_lines") and _table_exists("inbound_orderlines"):
        if _row_count("inbound_orderlines") > 0:
            raise RuntimeError(
                "Both inbound_order_lines and inbound_orderlines exist, and inbound_orderlines contains data. "
                "Resolve these tables manually before migrating."
            )
        op.drop_table("inbound_orderlines", schema=SCHEMA)
        op.rename_table("inbound_order_lines", "inbound_orderlines", schema=SCHEMA)

    if _table_exists("inbound_orderlines"):
        _create_purchase_order_lines_view()


def downgrade() -> None:
    _drop_purchase_order_lines_view()

    if _table_exists("inbound_orderlines") and not _table_exists("inbound_order_lines"):
        op.rename_table("inbound_orderlines", "inbound_order_lines", schema=SCHEMA)
    elif _table_exists("inbound_orderlines") and _table_exists("inbound_order_lines"):
        if _row_count("inbound_order_lines") > 0:
            raise RuntimeError(
                "Both inbound_orderlines and inbound_order_lines exist, and inbound_order_lines contains data. "
                "Resolve these tables manually before downgrading."
            )
        op.drop_table("inbound_order_lines", schema=SCHEMA)
        op.rename_table("inbound_orderlines", "inbound_order_lines", schema=SCHEMA)

    if _table_exists("inbound_order_lines"):
        _create_purchase_order_lines_view_legacy()
