"""engine_allocation_templates

Revision ID: 20260306_120001
Revises: 20260301_110001
Create Date: 2026-03-06 12:00:01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '20260306_120001'
down_revision: Union[str, None] = '20260301_110001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(inspector, table_name: str, column_name: str, schema: str) -> bool:
    return column_name in {column['name'] for column in inspector.get_columns(table_name, schema=schema)}


def _drop_foreign_key_if_exists(inspector, table_name: str, columns: list[str], schema: str) -> None:
    expected_columns = tuple(columns)
    for foreign_key in inspector.get_foreign_keys(table_name, schema=schema):
        constrained_columns = tuple(foreign_key.get('constrained_columns') or [])
        if constrained_columns == expected_columns and foreign_key.get('name'):
            op.drop_constraint(foreign_key['name'], table_name, schema=schema, type_='foreignkey')
            break


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table('allocation_templates', schema='engine'):
        op.create_table(
            'allocation_templates',
            sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
            sa.Column('code', sa.Text(), nullable=False),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('usage_type', sa.Text(), nullable=False, server_default='ANY'),
            sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.text('true')),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('CURRENT_TIMESTAMP')),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.text('CURRENT_TIMESTAMP')),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('code', name='uq_engine_allocation_templates_code'),
            schema='engine',
        )
        inspector = sa.inspect(bind)

    if not inspector.has_table('allocation_template_sequences', schema='engine'):
        op.create_table(
            'allocation_template_sequences',
            sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
            sa.Column('allocation_template_id', sa.BigInteger(), nullable=False),
            sa.Column('sequence', sa.Integer(), nullable=False),
            sa.Column('step_name', sa.Text(), nullable=True),
            sa.Column('allocation_search_rule_id', sa.BigInteger(), nullable=False),
            sa.Column('progression_mode', sa.Text(), nullable=False, server_default='CONTINUE_IF_REMAINING'),
            sa.Column('must_fully_allocate', sa.Boolean(), nullable=False, server_default=sa.text('false')),
            sa.ForeignKeyConstraint(
                ['allocation_search_rule_id'],
                ['engine.allocation_search_rules.id'],
                name='fk_engine_allocation_template_sequences_rule_id',
            ),
            sa.ForeignKeyConstraint(
                ['allocation_template_id'],
                ['engine.allocation_templates.id'],
                name='fk_engine_allocation_template_sequences_template_id',
                ondelete='CASCADE',
            ),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint(
                'allocation_template_id',
                'sequence',
                name='uq_allocation_template_sequences_template_sequence',
            ),
            sa.CheckConstraint('sequence > 0', name='ck_allocation_template_sequences_sequence_positive'),
            sa.CheckConstraint(
                "progression_mode IN ('CONTINUE_IF_REMAINING', 'CONTINUE_IF_NO_MATCH', 'STOP_ON_MATCH')",
                name='ck_allocation_template_sequences_progression_mode',
            ),
            schema='engine',
        )
        inspector = sa.inspect(bind)

    if _has_column(inspector, 'orders', 'allocation_template_id', 'wms'):
        _drop_foreign_key_if_exists(inspector, 'orders', ['allocation_template_id'], 'wms')
        op.drop_column('orders', 'allocation_template_id', schema='wms')
        inspector = sa.inspect(bind)

    if _has_column(inspector, 'allocation_queue', 'allocation_search_rule_code', 'wms'):
        op.drop_column('allocation_queue', 'allocation_search_rule_code', schema='wms')
        inspector = sa.inspect(bind)

    if _has_column(inspector, 'allocation_queue', 'allocation_template_id', 'wms'):
        _drop_foreign_key_if_exists(inspector, 'allocation_queue', ['allocation_template_id'], 'wms')
        op.drop_column('allocation_queue', 'allocation_template_id', schema='wms')
        inspector = sa.inspect(bind)

    if not _has_column(inspector, 'allocation_queue', 'allocation_template_id', 'wms'):
        op.add_column('allocation_queue', sa.Column('allocation_template_id', sa.BigInteger(), nullable=True), schema='wms')
        op.create_foreign_key(
            'fk_wms_allocation_queue_allocation_template_id',
            'allocation_queue',
            'allocation_templates',
            ['allocation_template_id'],
            ['id'],
            source_schema='wms',
            referent_schema='engine',
        )
        inspector = sa.inspect(bind)

    if _has_column(inspector, 'allocation_template_rules', 'allocation_search_rule_code', 'wms'):
        op.drop_column('allocation_template_rules', 'allocation_search_rule_code', schema='wms')
        inspector = sa.inspect(bind)

    if inspector.has_table('allocation_template_rules', schema='wms'):
        op.drop_table('allocation_template_rules', schema='wms')
        inspector = sa.inspect(bind)

    if inspector.has_table('allocation_templates', schema='wms'):
        op.drop_table('allocation_templates', schema='wms')


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if inspector.has_table('allocation_templates', schema='wms'):
        raise RuntimeError('Downgrade is blocked because legacy wms allocation template tables were intentionally removed.')

    if _has_column(inspector, 'allocation_queue', 'allocation_template_id', 'wms'):
        _drop_foreign_key_if_exists(inspector, 'allocation_queue', ['allocation_template_id'], 'wms')
        op.drop_column('allocation_queue', 'allocation_template_id', schema='wms')
        inspector = sa.inspect(bind)

    if not _has_column(inspector, 'allocation_queue', 'allocation_search_rule_code', 'wms'):
        op.add_column('allocation_queue', sa.Column('allocation_search_rule_code', sa.Text(), nullable=True), schema='wms')

    if not _has_column(inspector, 'allocation_queue', 'allocation_template_id', 'wms'):
        op.add_column('allocation_queue', sa.Column('allocation_template_id', sa.String(), nullable=True), schema='wms')

    if not inspector.has_table('allocation_templates', schema='wms'):
        op.create_table(
            'allocation_templates',
            sa.Column('id', sa.String(), nullable=False),
            sa.Column('description', sa.Text(), nullable=True),
            sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
            sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
            sa.PrimaryKeyConstraint('id'),
            schema='wms',
        )

    if not inspector.has_table('allocation_template_rules', schema='wms'):
        op.create_table(
            'allocation_template_rules',
            sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
            sa.Column('template_id', sa.String(), nullable=False),
            sa.Column('rule_name', sa.String(), nullable=False),
            sa.Column('must_fully_allocate', sa.Boolean(), nullable=True),
            sa.Column('sequence', sa.Integer(), nullable=False),
            sa.Column('area_id', sa.Text(), nullable=True),
            sa.Column('allocation_search_rule_code', sa.Text(), nullable=True),
            sa.ForeignKeyConstraint(['area_id'], ['wms.areas.id']),
            sa.ForeignKeyConstraint(['template_id'], ['wms.allocation_templates.id']),
            sa.PrimaryKeyConstraint('id'),
            schema='wms',
        )

    inspector = sa.inspect(bind)
    if _has_column(inspector, 'orders', 'allocation_template_id', 'wms') is False:
        op.add_column('orders', sa.Column('allocation_template_id', sa.String(), nullable=True), schema='wms')
        op.create_foreign_key(
            'fk_wms_orders_allocation_template_id',
            'orders',
            'allocation_templates',
            ['allocation_template_id'],
            ['id'],
            source_schema='wms',
            referent_schema='wms',
        )

    if _has_column(inspector, 'allocation_queue', 'allocation_template_id', 'wms'):
        op.create_foreign_key(
            'fk_wms_allocation_queue_legacy_template_id',
            'allocation_queue',
            'allocation_templates',
            ['allocation_template_id'],
            ['id'],
            source_schema='wms',
            referent_schema='wms',
        )

    if inspector.has_table('allocation_template_sequences', schema='engine'):
        op.drop_table('allocation_template_sequences', schema='engine')

    if inspector.has_table('allocation_templates', schema='engine'):
        op.drop_table('allocation_templates', schema='engine')
