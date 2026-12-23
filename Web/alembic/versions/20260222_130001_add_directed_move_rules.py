"""add_directed_move_rules

Revision ID: 20260222_130001
Revises: 576134f729a5
Create Date: 2026-02-22 13:00:01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '20260222_130001'
down_revision: Union[str, None] = '576134f729a5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if inspector.has_table('directed_move_rules', schema='engine'):
        # Table already exists (for example from model-driven create_all in a dev env).
        # Treat this migration as applied without re-creating objects.
        return

    op.create_table(
        'directed_move_rules',
        sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('code', sa.Text(), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('subject_type', sa.Text(), nullable=False, server_default='either'),
        sa.Column('sql_query', sa.Text(), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('timeout_ms', sa.Integer(), nullable=False, server_default='1500'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('CURRENT_TIMESTAMP'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('code', name='uq_directed_move_rules_code'),
        sa.CheckConstraint("subject_type IN ('container', 'inventory', 'either')", name='ck_directed_move_rules_subject_type'),
        sa.CheckConstraint('timeout_ms >= 100 AND timeout_ms <= 10000', name='ck_directed_move_rules_timeout_ms'),
        schema='engine'
    )

    op.create_index('ix_directed_move_rules_code', 'directed_move_rules', ['code'], schema='engine')
    op.create_index('ix_directed_move_rules_is_active', 'directed_move_rules', ['is_active'], schema='engine')


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table('directed_move_rules', schema='engine'):
        return

    existing_indexes = {idx['name'] for idx in inspector.get_indexes('directed_move_rules', schema='engine')}
    if 'ix_directed_move_rules_is_active' in existing_indexes:
        op.drop_index('ix_directed_move_rules_is_active', table_name='directed_move_rules', schema='engine')
    if 'ix_directed_move_rules_code' in existing_indexes:
        op.drop_index('ix_directed_move_rules_code', table_name='directed_move_rules', schema='engine')

    op.drop_table('directed_move_rules', schema='engine')
