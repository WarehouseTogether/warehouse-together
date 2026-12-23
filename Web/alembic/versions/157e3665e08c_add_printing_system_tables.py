"""add_printing_system_tables

Revision ID: 157e3665e08c
Revises: fb89fa903d1a
Create Date: 2025-12-06 15:13:26.024254

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '157e3665e08c'
down_revision: Union[str, None] = 'fb89fa903d1a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create printer table
    op.create_table('printer',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('code', sa.String(length=50), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('connection_type', sa.String(length=20), nullable=False),
        sa.Column('host', sa.String(length=255), nullable=True),
        sa.Column('port', sa.Integer(), nullable=True),
        sa.Column('queue_name', sa.String(length=100), nullable=True),
        sa.Column('driver', sa.String(length=50), nullable=False),
        sa.Column('dpi', sa.Integer(), nullable=True),
        sa.Column('media_width_mm', sa.Numeric(precision=8, scale=2), nullable=True),
        sa.Column('media_height_mm', sa.Numeric(precision=8, scale=2), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('settings', sa.JSON(), nullable=False, server_default='{}'),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('code')
    )

    # Create print_template table
    op.create_table('print_template',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('code', sa.String(length=100), nullable=False),
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('category', sa.String(length=50), nullable=True),
        sa.Column('engine', sa.String(length=50), nullable=False),
        sa.Column('default_printer_kind', sa.String(length=20), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('code')
    )

    # Create print_template_version table
    op.create_table('print_template_version',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('template_id', sa.Integer(), nullable=False),
        sa.Column('version_number', sa.Integer(), nullable=False),
        sa.Column('param_schema', sa.JSON(), nullable=False, server_default='[]'),
        sa.Column('layout', sa.JSON(), nullable=False, server_default='{}'),
        sa.Column('raw_template', sa.Text(), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.Column('created_by', sa.String(length=100), nullable=True),
        sa.ForeignKeyConstraint(['template_id'], ['print_template.id'], ),
        sa.PrimaryKeyConstraint('id')
    )

    # Create print_job table
    op.create_table('print_job',
        sa.Column('id', sa.BigInteger(), nullable=False),
        sa.Column('job_type', sa.String(length=20), nullable=False),
        sa.Column('content_type', sa.String(length=50), nullable=True),
        sa.Column('printer_id', sa.Integer(), nullable=True),
        sa.Column('template_version_id', sa.Integer(), nullable=True),
        sa.Column('payload', sa.JSON(), nullable=True),
        sa.Column('overrides', sa.JSON(), nullable=True),
        sa.Column('raw_content', sa.LargeBinary(), nullable=True),
        sa.Column('raw_content_size', sa.Integer(), nullable=True),
        sa.Column('copies', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('priority', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('status', sa.String(length=20), nullable=False, server_default='queued'),
        sa.Column('scheduled_at', sa.DateTime(), nullable=True),
        sa.Column('started_at', sa.DateTime(), nullable=True),
        sa.Column('completed_at', sa.DateTime(), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.Column('requested_by', sa.String(length=100), nullable=True),
        sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['printer_id'], ['printer.id'], ),
        sa.ForeignKeyConstraint(['template_version_id'], ['print_template_version.id'], ),
        sa.PrimaryKeyConstraint('id')
    )

    # Create indexes for better query performance
    op.create_index('ix_print_template_category', 'print_template', ['category'])
    op.create_index('ix_print_job_status', 'print_job', ['status'])
    op.create_index('ix_print_job_created_at', 'print_job', ['created_at'])


def downgrade() -> None:
    # Drop indexes
    op.drop_index('ix_print_job_created_at', table_name='print_job')
    op.drop_index('ix_print_job_status', table_name='print_job')
    op.drop_index('ix_print_template_category', table_name='print_template')

    # Drop tables in reverse order (respecting foreign keys)
    op.drop_table('print_job')
    op.drop_table('print_template_version')
    op.drop_table('print_template')
    op.drop_table('printer')
