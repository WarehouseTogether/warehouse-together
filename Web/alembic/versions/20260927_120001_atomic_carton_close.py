"""Retain atomic carton close results for recovery and label reprinting."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '20260927_120001'
down_revision = '20260926_120001'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('containers', sa.Column('packed_from_container_id', sa.Text()), schema='wms')
    op.add_column('containers', sa.Column('packing_close', postgresql.JSONB()), schema='wms')
    op.create_index('ix_containers_packed_from_container_id', 'containers', ['packed_from_container_id'], schema='wms')


def downgrade():
    if (
        op.get_bind()
        .execute(sa.text('SELECT EXISTS (SELECT 1 FROM wms.containers WHERE packing_close IS NOT NULL)'))
        .scalar()
    ):
        raise RuntimeError('Cannot discard carton recovery history; restore a verified backup instead')
    op.drop_index('ix_containers_packed_from_container_id', table_name='containers', schema='wms')
    op.drop_column('containers', 'packing_close', schema='wms')
    op.drop_column('containers', 'packed_from_container_id', schema='wms')
