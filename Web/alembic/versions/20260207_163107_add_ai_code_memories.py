"""Add AI code memories table

Revision ID: 20260207_163107
Revises:
Create Date: 2026-02-07 16:31:07

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '20260207_163107'
down_revision = None  # Update this to the latest migration revision
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'ai_code_memories',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('title', sa.String(length=200), nullable=False),
        sa.Column('description', sa.Text(), nullable=False),
        sa.Column('source', sa.String(length=50), nullable=False, server_default='user'),
        sa.Column('active', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.text('CURRENT_TIMESTAMP')),
        sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.text('CURRENT_TIMESTAMP')),
        sa.PrimaryKeyConstraint('id'),
        schema='engine'
    )
    op.create_index('ix_ai_code_memories_active', 'ai_code_memories', ['active'], schema='engine')
    op.create_index('ix_ai_code_memories_source', 'ai_code_memories', ['source'], schema='engine')


def downgrade():
    op.drop_index('ix_ai_code_memories_source', table_name='ai_code_memories', schema='engine')
    op.drop_index('ix_ai_code_memories_active', table_name='ai_code_memories', schema='engine')
    op.drop_table('ai_code_memories', schema='engine')
