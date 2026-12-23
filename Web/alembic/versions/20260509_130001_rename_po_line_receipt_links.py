"""rename purchase order line receipt links

Revision ID: 20260509_130001
Revises: 20260509_120001
Create Date: 2026-05-09 13:00:01.000000

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


# revision identifiers, used by Alembic.
revision = "20260509_130001"
down_revision = "20260509_120001"
branch_labels = None
depends_on = None

SCHEMA = "wms"


def _inspector():
    return inspect(op.get_bind())


def _table_exists(table_name: str) -> bool:
    return table_name in _inspector().get_table_names(schema=SCHEMA)


def _column_exists(table_name: str, column_name: str) -> bool:
    if not _table_exists(table_name):
        return False
    return any(column["name"] == column_name for column in _inspector().get_columns(table_name, schema=SCHEMA))


def _constraint_exists(table_name: str, constraint_name: str) -> bool:
    constraints = _inspector().get_foreign_keys(table_name, schema=SCHEMA)
    constraints += _inspector().get_unique_constraints(table_name, schema=SCHEMA)
    return any(constraint.get("name") == constraint_name for constraint in constraints)


def _rename_column_if_needed(table_name: str, old_name: str, new_name: str) -> None:
    if _column_exists(table_name, old_name) and not _column_exists(table_name, new_name):
        op.alter_column(
            table_name,
            old_name,
            new_column_name=new_name,
            existing_type=sa.Text(),
            schema=SCHEMA,
        )


def _rename_constraint_if_needed(table_name: str, old_name: str, new_name: str) -> None:
    if _constraint_exists(table_name, old_name) and not _constraint_exists(table_name, new_name):
        op.execute(f'ALTER TABLE {SCHEMA}.{table_name} RENAME CONSTRAINT "{old_name}" TO "{new_name}"')


def upgrade() -> None:
    _rename_column_if_needed("inbound_receipts", "purchase_order_line_id", "inbound_order_line_id")
    _rename_column_if_needed("inbound_shipment_lines", "purchase_order_line_id", "inbound_order_line_id")

    _rename_constraint_if_needed(
        "inbound_receipts",
        "inbound_receipts_purchase_order_line_id_fkey",
        "inbound_receipts_inbound_order_line_id_fkey",
    )
    _rename_constraint_if_needed(
        "inbound_shipment_lines",
        "inbound_shipment_lines_purchase_order_line_id_fkey",
        "inbound_shipment_lines_inbound_order_line_id_fkey",
    )


def downgrade() -> None:
    _rename_constraint_if_needed(
        "inbound_receipts",
        "inbound_receipts_inbound_order_line_id_fkey",
        "inbound_receipts_purchase_order_line_id_fkey",
    )
    _rename_constraint_if_needed(
        "inbound_shipment_lines",
        "inbound_shipment_lines_inbound_order_line_id_fkey",
        "inbound_shipment_lines_purchase_order_line_id_fkey",
    )

    _rename_column_if_needed("inbound_receipts", "inbound_order_line_id", "purchase_order_line_id")
    _rename_column_if_needed("inbound_shipment_lines", "inbound_order_line_id", "purchase_order_line_id")
