"""Add handset_process_versions table

Revision ID: c9ff5b5b469b
Revises: f6d54a78cb8d
Create Date: 2026-01-10 22:10:36.649293

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.engine.reflection import Inspector


# revision identifiers, used by Alembic.
revision: str = 'c9ff5b5b469b'
down_revision: Union[str, None] = 'f6d54a78cb8d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Check if table already exists
    conn = op.get_bind()
    inspector = Inspector.from_engine(conn)
    existing_tables = inspector.get_table_names()
    
    if 'handset_process_versions' not in existing_tables:
        op.create_table(
            'handset_process_versions',
            sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
            sa.Column('process_id', sa.BigInteger(), nullable=False),
            sa.Column('version', sa.String(), nullable=False),
            sa.Column('design_json', sa.JSON(), nullable=True),
            sa.Column('generated_code', sa.Text(), nullable=True),
            sa.Column('live_version', sa.Boolean(), nullable=True, default=False),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.Column('created_by', sa.String(), nullable=True),
            sa.Column('notes', sa.Text(), nullable=True),
            sa.ForeignKeyConstraint(['process_id'], ['handset_processes.id'], ),
            sa.PrimaryKeyConstraint('id')
        )
    
    # Create indexes for task_header if they don't exist
    existing_indexes = [idx['name'] for idx in inspector.get_indexes('task_header')]
    
    if 'ix_task_header_container_id' not in existing_indexes:
        op.create_index('ix_task_header_container_id', 'task_header', ['container_id'], unique=False)
    if 'ix_task_header_equipment_id' not in existing_indexes:
        op.create_index('ix_task_header_equipment_id', 'task_header', ['equipment_id'], unique=False)
    if 'ix_task_header_status_priority' not in existing_indexes:
        op.create_index('ix_task_header_status_priority', 'task_header', ['status', 'priority'], unique=False)
    if 'ix_task_header_user_id' not in existing_indexes:
        op.create_index('ix_task_header_user_id', 'task_header', ['user_id'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_task_header_user_id', table_name='task_header')
    op.drop_index('ix_task_header_status_priority', table_name='task_header')
    op.drop_index('ix_task_header_equipment_id', table_name='task_header')
    op.drop_index('ix_task_header_container_id', table_name='task_header')
    op.drop_table('handset_process_versions')
