"""Add container_types and containers tables with dual-write support

Revision ID: 98cbe7a9ee31
Revises: b05e13fb78e4
Create Date: 2025-10-05 23:36:31.582610

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '98cbe7a9ee31'
down_revision: Union[str, None] = 'b05e13fb78e4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Use raw SQL to check and create tables/columns as needed
    from sqlalchemy import inspect
    conn = op.get_bind()
    inspector = inspect(conn)
    
    # Create container_types table if it doesn't exist
    if 'container_types' not in inspector.get_table_names():
        op.create_table(
            'container_types',
            sa.Column('id', sa.Text(), nullable=False),
            sa.Column('name', sa.String(), nullable=True),
            sa.Column('length', sa.Integer(), nullable=True),
            sa.Column('width', sa.Integer(), nullable=True),
            sa.Column('height', sa.Integer(), nullable=True),
            sa.Column('cube', sa.BigInteger(), nullable=True),
            sa.PrimaryKeyConstraint('id')
        )
    
    # Create containers table if it doesn't exist
    if 'containers' not in inspector.get_table_names():
        op.create_table(
            'containers',
            sa.Column('id', sa.String(), nullable=False),
            sa.Column('type_id', sa.Text(), nullable=True),
            sa.Column('location_id', sa.Text(), nullable=True),
            sa.Column('parent_container_id', sa.String(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=True),
            sa.Column('updated_at', sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(['type_id'], ['container_types.id'], ),
            sa.ForeignKeyConstraint(['location_id'], ['locations.id'], ),
            sa.ForeignKeyConstraint(['parent_container_id'], ['containers.id'], ),
            sa.CheckConstraint('parent_container_id IS NULL OR parent_container_id <> id', name='ck_container_no_self_parent'),
            sa.PrimaryKeyConstraint('id')
        )
        
        # Create indexes on containers (only if table was just created)
        op.create_index('ix_containers_type_id', 'containers', ['type_id'], unique=False)
        op.create_index('ix_containers_location_id', 'containers', ['location_id'], unique=False)
        op.create_index('ix_containers_parent_container_id', 'containers', ['parent_container_id'], unique=False)
        op.create_index('ix_containers_type_location', 'containers', ['type_id', 'location_id'], unique=False)
    
    # Check if container_id column exists in inventory
    inventory_columns = [col['name'] for col in inspector.get_columns('inventory')]
    if 'container_id' not in inventory_columns:
        # Add container_id column to inventory table (nullable FK to containers)
        op.add_column('inventory', sa.Column('container_id', sa.String(), nullable=True))
        op.create_index('ix_inventory_container_id', 'inventory', ['container_id'], unique=False)
        op.create_foreign_key('fk_inventory_container_id', 'inventory', 'containers', ['container_id'], ['id'])
    
    # Backfill containers table from existing inventory.container values
    # This uses a raw SQL query to insert distinct container IDs
    op.execute("""
        INSERT INTO containers (id, location_id, created_at)
        SELECT DISTINCT 
            inv.container AS id,
            inv.location_id AS location_id,
            NOW() AS created_at
        FROM inventory inv
        WHERE inv.container IS NOT NULL
        ON CONFLICT (id) DO NOTHING
    """)
    
    # Dual-write: populate inventory.container_id from inventory.container
    op.execute("""
        UPDATE inventory
        SET container_id = container
        WHERE container IS NOT NULL
    """)


def downgrade() -> None:
    # Remove FK and column from inventory
    op.drop_constraint('fk_inventory_container_id', 'inventory', type_='foreignkey')
    op.drop_index('ix_inventory_container_id', table_name='inventory')
    op.drop_column('inventory', 'container_id')
    
    # Drop indexes on containers
    op.drop_index('ix_containers_type_location', table_name='containers')
    op.drop_index('ix_containers_parent_container_id', table_name='containers')
    op.drop_index('ix_containers_location_id', table_name='containers')
    op.drop_index('ix_containers_type_id', table_name='containers')
    
    # Drop containers table
    op.drop_table('containers')
    
    # Drop container_types table
    op.drop_table('container_types')
