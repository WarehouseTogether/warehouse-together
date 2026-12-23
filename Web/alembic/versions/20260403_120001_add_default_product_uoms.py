"""add default product uom fields

Revision ID: 20260403_120001
Revises: 20260402_130001
Create Date: 2026-04-03 12:00:01

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '20260403_120001'
down_revision: Union[str, None] = '20260402_130001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


PRODUCT_DEFAULT_UOM_COLUMNS = (
    'default_uom',
    'default_inbound_uom',
    'default_pick_uom',
)

PRODUCT_DEFAULT_UOM_CONSTRAINTS = (
    ('fk_wms_products_default_uom', 'default_uom'),
    ('fk_wms_products_default_inbound_uom', 'default_inbound_uom'),
    ('fk_wms_products_default_pick_uom', 'default_pick_uom'),
)
PRODUCT_UOMS_UNIQUE_CONSTRAINT = 'uq_wms_product_uoms_product_id_uom_code'


def _has_column(inspector, table_name: str, column_name: str, schema: str) -> bool:
    return column_name in {column['name'] for column in inspector.get_columns(table_name, schema=schema)}


def _has_foreign_key(inspector, table_name: str, constraint_name: str, schema: str) -> bool:
    for foreign_key in inspector.get_foreign_keys(table_name, schema=schema):
        if foreign_key.get('name') == constraint_name:
            return True
    return False


def _has_unique_or_primary_key(inspector, table_name: str, columns: tuple[str, ...], schema: str) -> bool:
    primary_key = tuple(inspector.get_pk_constraint(table_name, schema=schema).get('constrained_columns') or [])
    if primary_key == columns:
        return True

    for unique_constraint in inspector.get_unique_constraints(table_name, schema=schema):
        if tuple(unique_constraint.get('column_names') or []) == columns:
            return True

    return False


def _has_unique_constraint(inspector, table_name: str, constraint_name: str, schema: str) -> bool:
    for unique_constraint in inspector.get_unique_constraints(table_name, schema=schema):
        if unique_constraint.get('name') == constraint_name:
            return True
    return False


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table('products', schema='wms') or not inspector.has_table('product_uoms', schema='wms'):
        return

    # Ensure every product already has the base mapping that the new defaults will point to.
    op.execute(
        """
        INSERT INTO wms.product_uoms (product_id, uom_code, conversion_factor)
        SELECT p.id, p.base_uom_code, 1
        FROM wms.products p
        WHERE NOT EXISTS (
            SELECT 1
            FROM wms.product_uoms pu
            WHERE pu.product_id = p.id
              AND pu.uom_code = p.base_uom_code
        )
        """
    )

    if not _has_unique_or_primary_key(inspector, 'product_uoms', ('product_id', 'uom_code'), 'wms'):
        op.create_unique_constraint(
            PRODUCT_UOMS_UNIQUE_CONSTRAINT,
            'product_uoms',
            ['product_id', 'uom_code'],
            schema='wms',
        )
        inspector = sa.inspect(bind)

    for column_name in PRODUCT_DEFAULT_UOM_COLUMNS:
        if not _has_column(inspector, 'products', column_name, 'wms'):
            op.add_column('products', sa.Column(column_name, sa.Text(), nullable=True), schema='wms')
            inspector = sa.inspect(bind)

    op.execute(
        """
        UPDATE wms.products
        SET default_uom = COALESCE(default_uom, base_uom_code),
            default_inbound_uom = COALESCE(default_inbound_uom, base_uom_code),
            default_pick_uom = COALESCE(default_pick_uom, base_uom_code)
        """
    )

    for column_name in PRODUCT_DEFAULT_UOM_COLUMNS:
        op.alter_column('products', column_name, existing_type=sa.Text(), nullable=False, schema='wms')

    inspector = sa.inspect(bind)
    for constraint_name, column_name in PRODUCT_DEFAULT_UOM_CONSTRAINTS:
        if not _has_foreign_key(inspector, 'products', constraint_name, 'wms'):
            op.create_foreign_key(
                constraint_name,
                'products',
                'product_uoms',
                ['id', column_name],
                ['product_id', 'uom_code'],
                source_schema='wms',
                referent_schema='wms',
            )
            inspector = sa.inspect(bind)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    if not inspector.has_table('products', schema='wms'):
        return

    for constraint_name, _column_name in PRODUCT_DEFAULT_UOM_CONSTRAINTS:
        if _has_foreign_key(inspector, 'products', constraint_name, 'wms'):
            op.drop_constraint(constraint_name, 'products', schema='wms', type_='foreignkey')
            inspector = sa.inspect(bind)

    if inspector.has_table('product_uoms', schema='wms') and _has_unique_constraint(inspector, 'product_uoms', PRODUCT_UOMS_UNIQUE_CONSTRAINT, 'wms'):
        op.drop_constraint(PRODUCT_UOMS_UNIQUE_CONSTRAINT, 'product_uoms', schema='wms', type_='unique')
        inspector = sa.inspect(bind)

    for column_name in PRODUCT_DEFAULT_UOM_COLUMNS:
        if _has_column(inspector, 'products', column_name, 'wms'):
            op.drop_column('products', column_name, schema='wms')
            inspector = sa.inspect(bind)
