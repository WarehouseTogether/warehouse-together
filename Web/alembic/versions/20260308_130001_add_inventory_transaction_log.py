"""add_inventory_transaction_log

Revision ID: 20260308_130001
Revises: 20260308_120001
Create Date: 2026-03-08 13:00:01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = '20260308_130001'
down_revision: Union[str, None] = '20260308_120001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_index(inspector, table_name: str, index_name: str, schema: str) -> bool:
    return index_name in {index['name'] for index in inspector.get_indexes(table_name, schema=schema)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table('inventory_transaction_log', schema='wms'):
        op.create_table(
            'inventory_transaction_log',
            sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
            sa.Column('transaction_id', sa.BigInteger(), nullable=False),
            sa.Column('changed_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
            sa.Column('event_type', sa.String(length=10), nullable=False),
            sa.Column('inventory_id', sa.BigInteger(), nullable=False),
            sa.Column('change_type', sa.String(length=50), nullable=True),
            sa.Column('reason_code', sa.String(length=100), nullable=True),
            sa.Column('changed_by_username', sa.String(length=255), nullable=True),
            sa.Column('change_source', sa.String(length=100), nullable=True),
            sa.Column('db_username', sa.String(length=255), nullable=True),
            sa.Column('application_name', sa.String(length=255), nullable=True),
            sa.Column('from_product_id', sa.Text(), nullable=True),
            sa.Column('to_product_id', sa.Text(), nullable=True),
            sa.Column('from_location_id', sa.String(), nullable=True),
            sa.Column('to_location_id', sa.String(), nullable=True),
            sa.Column('from_container_id', sa.String(), nullable=True),
            sa.Column('to_container_id', sa.String(), nullable=True),
            sa.Column('from_receipt_id', sa.Text(), nullable=True),
            sa.Column('to_receipt_id', sa.Text(), nullable=True),
            sa.Column('from_quantity', sa.BigInteger(), nullable=True),
            sa.Column('to_quantity', sa.BigInteger(), nullable=True),
            sa.Column('old_row', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.Column('new_row', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
            sa.CheckConstraint(
                "event_type IN ('INSERT', 'UPDATE', 'DELETE')",
                name='ck_inventory_transaction_log_event_type',
            ),
            sa.PrimaryKeyConstraint('id'),
            schema='wms',
        )
        inspector = sa.inspect(bind)

    if not _has_index(inspector, 'inventory_transaction_log', 'ix_inventory_transaction_log_transaction_id', 'wms'):
        op.create_index(
            'ix_inventory_transaction_log_transaction_id',
            'inventory_transaction_log',
            ['transaction_id'],
            unique=False,
            schema='wms',
        )

    if not _has_index(inspector, 'inventory_transaction_log', 'ix_inventory_transaction_log_inventory_id', 'wms'):
        op.create_index(
            'ix_inventory_transaction_log_inventory_id',
            'inventory_transaction_log',
            ['inventory_id'],
            unique=False,
            schema='wms',
        )

    if not _has_index(inspector, 'inventory_transaction_log', 'ix_inventory_transaction_log_changed_at', 'wms'):
        op.create_index(
            'ix_inventory_transaction_log_changed_at',
            'inventory_transaction_log',
            ['changed_at'],
            unique=False,
            schema='wms',
        )


def downgrade() -> None:
    op.drop_index('ix_inventory_transaction_log_changed_at', table_name='inventory_transaction_log', schema='wms')
    op.drop_index('ix_inventory_transaction_log_inventory_id', table_name='inventory_transaction_log', schema='wms')
    op.drop_index('ix_inventory_transaction_log_transaction_id', table_name='inventory_transaction_log', schema='wms')
    op.drop_table('inventory_transaction_log', schema='wms')
