"""add_sequence_registry_table

Revision ID: 9eeadad74e42
Revises: b15b19453c0a
Create Date: 2026-02-07 21:52:50.528741

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9eeadad74e42'
down_revision: Union[str, None] = 'b15b19453c0a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create sequence_registry table in engine schema
    op.create_table(
        'sequence_registry',
        sa.Column('id', sa.BigInteger(), nullable=False),
        sa.Column('code', sa.Text(), nullable=False),
        sa.Column('db_schema', sa.Text(), nullable=False, server_default='engine'),
        sa.Column('db_sequence_name', sa.Text(), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default='true'),

        # Sequence parameters
        sa.Column('start_value', sa.BigInteger(), nullable=False),
        sa.Column('increment_by', sa.BigInteger(), nullable=False, server_default='1'),
        sa.Column('min_value', sa.BigInteger(), nullable=True),
        sa.Column('max_value', sa.BigInteger(), nullable=True),
        sa.Column('cycle', sa.Boolean(), nullable=False, server_default='false'),

        # Formatting fields
        sa.Column('prefix', sa.Text(), nullable=False, server_default=''),
        sa.Column('suffix', sa.Text(), nullable=False, server_default=''),
        sa.Column('pad_width', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('pad_char', sa.String(1), nullable=False, server_default='0'),

        # Audit
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),

        # Constraints
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('code', name='uq_sequence_registry_code'),
        sa.UniqueConstraint('db_schema', 'db_sequence_name', name='uq_sequence_registry_db_seq'),
        sa.CheckConstraint('increment_by != 0', name='ck_sequence_registry_increment_nonzero'),
        sa.CheckConstraint('pad_width >= 0', name='ck_sequence_registry_pad_width_nonneg'),
        sa.CheckConstraint('length(pad_char) = 1', name='ck_sequence_registry_pad_char_len'),
        sa.CheckConstraint('min_value IS NULL OR max_value IS NULL OR min_value <= max_value',
                          name='ck_sequence_registry_min_max'),

        schema='engine'
    )

    # Create indexes for better query performance
    op.create_index('ix_sequence_registry_code', 'sequence_registry', ['code'], schema='engine')
    op.create_index('ix_sequence_registry_is_active', 'sequence_registry', ['is_active'], schema='engine')


def downgrade() -> None:
    # Drop indexes
    op.drop_index('ix_sequence_registry_is_active', table_name='sequence_registry', schema='engine')
    op.drop_index('ix_sequence_registry_code', table_name='sequence_registry', schema='engine')

    # Drop table
    op.drop_table('sequence_registry', schema='engine')
