"""trim reason code types to enforced contexts only

Revision ID: 20260426_150001
Revises: 20260426_140001
Create Date: 2026-04-26 15:00:01.000000

Keeps only reason_code_types used where codes are validated today:
adjust_inventory (increase/decrease), location locks, and the SHORT_PICK code.

Removes audit-only types (receipt, move, merge, shipment, traceability,
suspense, reconciliation) and cleans up over-broad SHORT_PICK type links.

"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision = "20260426_150001"
down_revision = "20260426_140001"
branch_labels = None
depends_on = None

SCHEMA = "wms"

REMOVE_TYPE_CODES = (
    "RECEIPT",
    "MOVE",
    "MERGE",
    "SHIPMENT",
    "TRACEABILITY_UPDATE",
    "SUSPENSE_MOVE",
    "RECONCILIATION_ADJUSTMENT",
)


def _inspector():
    return inspect(op.get_bind())


def _table_exists(table_name: str, schema: str) -> bool:
    return table_name in _inspector().get_table_names(schema=schema)


def upgrade() -> None:
    if not _table_exists("reason_code_type_links", SCHEMA) or not _table_exists(
        "reason_code_types", SCHEMA
    ):
        return

    bind = op.get_bind()
    bind.execute(
        sa.text(
            f"""
            DELETE FROM {SCHEMA}.reason_code_type_links
            WHERE type_code = ANY(:remove_types)
            """
        ),
        {"remove_types": list(REMOVE_TYPE_CODES)},
    )
    bind.execute(
        sa.text(
            f"""
            DELETE FROM {SCHEMA}.reason_code_type_links
            WHERE type_code = 'SHORT_PICK'
              AND reason_code <> 'SHORT_PICK'
            """
        )
    )
    bind.execute(
        sa.text(
            f"""
            DELETE FROM {SCHEMA}.reason_code_types
            WHERE code = ANY(:remove_types)
            """
        ),
        {"remove_types": list(REMOVE_TYPE_CODES)},
    )


def downgrade() -> None:
    pass
