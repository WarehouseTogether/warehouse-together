"""add_allocation_search_rules

Revision ID: 20260301_110001
Revises: 20260301_100001
Create Date: 2026-03-01 11:00:01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '20260301_110001'
down_revision: Union[str, None] = '20260301_100001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(inspector, table_name: str, column_name: str, schema: str) -> bool:
    return column_name in {column['name'] for column in inspector.get_columns(table_name, schema=schema)}


def _has_index(inspector, table_name: str, index_name: str, schema: str) -> bool:
    return index_name in {index['name'] for index in inspector.get_indexes(table_name, schema=schema)}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table('allocation_search_rules', schema='engine'):
        op.create_table(
            'allocation_search_rules',
            sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
            sa.Column('code', sa.Text(), nullable=False),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('usage_type', sa.Text(), nullable=False, server_default='ANY'),
            sa.Column('sql_query', sa.Text(), nullable=False),
            sa.Column('is_active', sa.Boolean(), nullable=False, server_default='true'),
            sa.Column('timeout_ms', sa.Integer(), nullable=False, server_default='1500'),
            sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
            sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('code', name='uq_allocation_search_rules_code'),
            sa.CheckConstraint('timeout_ms >= 100 AND timeout_ms <= 10000', name='ck_allocation_search_rules_timeout_ms'),
            schema='engine',
        )
        inspector = sa.inspect(bind)

    if not _has_index(inspector, 'allocation_search_rules', 'ix_allocation_search_rules_code', 'engine'):
        op.create_index('ix_allocation_search_rules_code', 'allocation_search_rules', ['code'], unique=False, schema='engine')

    if not _has_index(inspector, 'allocation_search_rules', 'ix_allocation_search_rules_is_active', 'engine'):
        op.create_index('ix_allocation_search_rules_is_active', 'allocation_search_rules', ['is_active'], unique=False, schema='engine')

    if not _has_column(inspector, 'allocation_template_rules', 'allocation_search_rule_code', 'wms'):
        op.add_column('allocation_template_rules', sa.Column('allocation_search_rule_code', sa.Text(), nullable=True), schema='wms')

    if not _has_column(inspector, 'allocation_queue', 'allocation_search_rule_code', 'wms'):
        op.add_column('allocation_queue', sa.Column('allocation_search_rule_code', sa.Text(), nullable=True), schema='wms')

    if not _has_column(inspector, 'allocations', 'allocation_queue_id', 'wms'):
        op.add_column('allocations', sa.Column('allocation_queue_id', sa.BigInteger(), nullable=True), schema='wms')
        op.create_foreign_key(
            'fk_allocations_allocation_queue_id',
            'allocations',
            'allocation_queue',
            ['allocation_queue_id'],
            ['id'],
            source_schema='wms',
            referent_schema='wms',
        )

    if not _has_index(inspector, 'allocations', 'ix_allocations_allocation_queue_id', 'wms'):
        op.create_index('ix_allocations_allocation_queue_id', 'allocations', ['allocation_queue_id'], unique=False, schema='wms')


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if _has_index(inspector, 'allocations', 'ix_allocations_allocation_queue_id', 'wms'):
        op.drop_index('ix_allocations_allocation_queue_id', table_name='allocations', schema='wms')

    if _has_column(inspector, 'allocations', 'allocation_queue_id', 'wms'):
        foreign_keys = {fk['name'] for fk in inspector.get_foreign_keys('allocations', schema='wms')}
        if 'fk_allocations_allocation_queue_id' in foreign_keys:
            op.drop_constraint('fk_allocations_allocation_queue_id', 'allocations', schema='wms', type_='foreignkey')
        op.drop_column('allocations', 'allocation_queue_id', schema='wms')

    if _has_column(inspector, 'allocation_queue', 'allocation_search_rule_code', 'wms'):
        op.drop_column('allocation_queue', 'allocation_search_rule_code', schema='wms')

    if _has_column(inspector, 'allocation_template_rules', 'allocation_search_rule_code', 'wms'):
        op.drop_column('allocation_template_rules', 'allocation_search_rule_code', schema='wms')

    if inspector.has_table('allocation_search_rules', schema='engine'):
        existing_indexes = {index['name'] for index in inspector.get_indexes('allocation_search_rules', schema='engine')}
        if 'ix_allocation_search_rules_is_active' in existing_indexes:
            op.drop_index('ix_allocation_search_rules_is_active', table_name='allocation_search_rules', schema='engine')
        if 'ix_allocation_search_rules_code' in existing_indexes:
            op.drop_index('ix_allocation_search_rules_code', table_name='allocation_search_rules', schema='engine')
        op.drop_table('allocation_search_rules', schema='engine')
