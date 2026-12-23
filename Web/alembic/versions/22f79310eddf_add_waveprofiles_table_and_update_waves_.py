"""Add WaveProfiles table and update Waves table

Revision ID: 22f79310eddf
Revises: a832cd5d3568
Create Date: 2025-05-25 13:02:48.068298

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '22f79310eddf'
down_revision: Union[str, None] = 'a832cd5d3568'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create wave_profiles table
    op.create_table('wave_profiles',
        sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('filter_criteria', sa.JSON(), nullable=True),
        sa.Column('default_strategy', sa.Enum('BULK', 'MULTI', 'SINGLE', name='wave_profile_strategy_enum'), nullable=True),
        sa.Column('max_orders_per_wave', sa.Integer(), nullable=True),
        sa.Column('max_lines_per_wave', sa.Integer(), nullable=True),
        sa.Column('max_units_per_wave', sa.Integer(), nullable=True),
        sa.Column('active', sa.Boolean(), nullable=True),
        sa.Column('created_by', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['created_by'], ['user.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name')
    )
    
    # Add columns to waves table
    op.add_column('waves', sa.Column('wave_profile_id', sa.BigInteger(), nullable=True))
    op.add_column('waves', sa.Column('created_by', sa.Integer(), nullable=True))
    
    # Add foreign key constraints
    op.create_foreign_key(None, 'waves', 'wave_profiles', ['wave_profile_id'], ['id'])
    op.create_foreign_key(None, 'waves', 'user', ['created_by'], ['id'])


def downgrade() -> None:
    # Remove foreign key constraints
    op.drop_constraint(None, 'waves', type_='foreignkey')
    op.drop_constraint(None, 'waves', type_='foreignkey')
    
    # Remove columns from waves table
    op.drop_column('waves', 'created_by')
    op.drop_column('waves', 'wave_profile_id')
    
    # Drop wave_profiles table
    op.drop_table('wave_profiles')
    
    # Drop enum type
    op.execute('DROP TYPE IF EXISTS wave_profile_strategy_enum')
