"""remove container_id from inbound_receipts

Revision ID: 20260402_120001
Revises: 20260308_150001
Create Date: 2026-04-02 12:00:01.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '20260402_120001'
down_revision: Union[str, None] = '20260308_150001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _drop_receipt_container_fk(inspector) -> None:
    for fk in inspector.get_foreign_keys('inbound_receipts', schema='wms'):
        constrained = fk.get('constrained_columns') or []
        if constrained == ['container_id']:
            op.drop_constraint(fk['name'], 'inbound_receipts', schema='wms', type_='foreignkey')
            break


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {column['name'] for column in inspector.get_columns('inbound_receipts', schema='wms')}

    if 'container_id' in columns:
        _drop_receipt_container_fk(inspector)
        op.drop_column('inbound_receipts', 'container_id', schema='wms')


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {column['name'] for column in inspector.get_columns('inbound_receipts', schema='wms')}

    if 'container_id' not in columns:
        op.add_column('inbound_receipts', sa.Column('container_id', sa.String(), nullable=True), schema='wms')
        op.create_foreign_key(
            'fk_inbound_receipts_container_id',
            'inbound_receipts',
            'containers',
            ['container_id'],
            ['id'],
            source_schema='wms',
            referent_schema='wms',
        )
