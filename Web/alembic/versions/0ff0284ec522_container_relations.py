"""container_relations

Revision ID: 0ff0284ec522
Revises: dd3ce5524716
Create Date: 2025-12-31 13:44:28.246520

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0ff0284ec522'
down_revision: Union[str, None] = 'dd3ce5524716'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 0. Ensure LPN type exists
    op.execute("INSERT INTO container_types (id, name) VALUES ('LPN', 'License Plate Number (Generic)') ON CONFLICT (id) DO NOTHING")

    # 1. Add new columns
    op.add_column('inbound_receipts', sa.Column('container_id', sa.String(), nullable=True))
    op.add_column('task_detail', sa.Column('from_container_id', sa.String(), nullable=True))
    op.add_column('task_detail', sa.Column('to_container_id', sa.String(), nullable=True))

    # 2. Backfill containers table from task_header
    op.execute("INSERT INTO containers (id, type_id, created_at) SELECT DISTINCT container_id, 'LPN', now() FROM task_header WHERE container_id IS NOT NULL AND container_id NOT IN (SELECT id FROM containers) ON CONFLICT (id) DO NOTHING")
    
    # 3. Backfill containers table from task_detail
    op.execute("INSERT INTO containers (id, type_id, created_at) SELECT DISTINCT from_container, 'LPN', now() FROM task_detail WHERE from_container IS NOT NULL AND from_container NOT IN (SELECT id FROM containers) ON CONFLICT (id) DO NOTHING")
    op.execute("INSERT INTO containers (id, type_id, created_at) SELECT DISTINCT to_container, 'LPN', now() FROM task_detail WHERE to_container IS NOT NULL AND to_container NOT IN (SELECT id FROM containers) ON CONFLICT (id) DO NOTHING")

    # 4. Copy data in task_detail
    op.execute("UPDATE task_detail SET from_container_id = from_container")
    op.execute("UPDATE task_detail SET to_container_id = to_container")

    # 5. Add FKs and drop legacy columns
    op.create_foreign_key(None, 'inbound_receipts', 'containers', ['container_id'], ['id'])
    op.drop_column('inventory', 'container')
    op.create_foreign_key(None, 'task_detail', 'containers', ['from_container_id'], ['id'])
    op.create_foreign_key(None, 'task_detail', 'containers', ['to_container_id'], ['id'])
    op.drop_column('task_detail', 'to_container')
    op.drop_column('task_detail', 'from_container')
    op.create_foreign_key(None, 'task_header', 'containers', ['container_id'], ['id'])


def downgrade() -> None:
    op.drop_constraint(None, 'task_header', type_='foreignkey')
    op.add_column('task_detail', sa.Column('from_container', sa.VARCHAR(), autoincrement=False, nullable=True))
    op.add_column('task_detail', sa.Column('to_container', sa.VARCHAR(), autoincrement=False, nullable=True))
    
    op.execute("UPDATE task_detail SET from_container = from_container_id")
    op.execute("UPDATE task_detail SET to_container = to_container_id")
    
    op.drop_constraint(None, 'task_detail', type_='foreignkey')
    op.drop_constraint(None, 'task_detail', type_='foreignkey')
    op.drop_column('task_detail', 'to_container_id')
    op.drop_column('task_detail', 'from_container_id')
    op.add_column('inventory', sa.Column('container', sa.VARCHAR(), autoincrement=False, nullable=True))
    op.drop_constraint(None, 'inbound_receipts', type_='foreignkey')
    op.drop_column('inbound_receipts', 'container_id')
