"""add_inventory_transaction_log_quantity_change

Revision ID: 20260308_150001
Revises: 20260308_130001
Create Date: 2026-03-08 15:00:01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '20260308_150001'
down_revision: Union[str, None] = '20260308_130001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(inspector, table_name: str, column_name: str, schema: str) -> bool:
    return column_name in {column['name'] for column in inspector.get_columns(table_name, schema=schema)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if inspector.has_table('inventory_transaction_log', schema='wms') and not _has_column(
        inspector,
        'inventory_transaction_log',
        'quantity_change',
        'wms',
    ):
        op.execute(
            """
            ALTER TABLE wms.inventory_transaction_log
            ADD COLUMN quantity_change bigint
            GENERATED ALWAYS AS (
                COALESCE(to_quantity, 0) - COALESCE(from_quantity, 0)
            ) STORED
            """
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if inspector.has_table('inventory_transaction_log', schema='wms') and _has_column(
        inspector,
        'inventory_transaction_log',
        'quantity_change',
        'wms',
    ):
        op.drop_column('inventory_transaction_log', 'quantity_change', schema='wms')
