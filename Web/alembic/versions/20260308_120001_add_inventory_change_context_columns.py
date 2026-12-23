"""add_inventory_change_context_columns

Revision ID: 20260308_120001
Revises: 20260306_120001
Create Date: 2026-03-08 12:00:01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '20260308_120001'
down_revision: Union[str, None] = '20260306_120001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(inspector, table_name: str, column_name: str, schema: str) -> bool:
    return column_name in {column['name'] for column in inspector.get_columns(table_name, schema=schema)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not _has_column(inspector, 'inventory', 'last_change_type', 'wms'):
        op.add_column('inventory', sa.Column('last_change_type', sa.String(length=50), nullable=True), schema='wms')
        inspector = sa.inspect(bind)

    if not _has_column(inspector, 'inventory', 'last_reason_code', 'wms'):
        op.add_column('inventory', sa.Column('last_reason_code', sa.String(length=100), nullable=True), schema='wms')
        inspector = sa.inspect(bind)

    if not _has_column(inspector, 'inventory', 'last_username', 'wms'):
        op.add_column('inventory', sa.Column('last_username', sa.String(length=255), nullable=True), schema='wms')
        inspector = sa.inspect(bind)

    if not _has_column(inspector, 'inventory', 'last_change_source', 'wms'):
        op.add_column('inventory', sa.Column('last_change_source', sa.String(length=100), nullable=True), schema='wms')


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if _has_column(inspector, 'inventory', 'last_change_source', 'wms'):
        op.drop_column('inventory', 'last_change_source', schema='wms')
        inspector = sa.inspect(bind)

    if _has_column(inspector, 'inventory', 'last_username', 'wms'):
        op.drop_column('inventory', 'last_username', schema='wms')
        inspector = sa.inspect(bind)

    if _has_column(inspector, 'inventory', 'last_reason_code', 'wms'):
        op.drop_column('inventory', 'last_reason_code', schema='wms')
        inspector = sa.inspect(bind)

    if _has_column(inspector, 'inventory', 'last_change_type', 'wms'):
        op.drop_column('inventory', 'last_change_type', schema='wms')
