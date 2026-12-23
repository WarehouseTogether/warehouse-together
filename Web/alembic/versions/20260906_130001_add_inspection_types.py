"""Resolve inspections using configurable types, defaults and product overrides."""

from alembic import op
import sqlalchemy as sa

revision = '20260906_130001'
down_revision = '20260906_120001'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'inspection_types',
        sa.Column('id', sa.String(100), primary_key=True),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False, server_default=sa.text('true')),
        sa.Column('default_inspection_profile_id', sa.String(100), sa.ForeignKey('wms.inspection_profiles.id')),
        schema='wms',
    )
    op.create_table(
        'product_inspection_profiles',
        sa.Column('product_id', sa.Text(), sa.ForeignKey('wms.products.id'), primary_key=True),
        sa.Column('inspection_type_id', sa.String(100), sa.ForeignKey('wms.inspection_types.id'), primary_key=True),
        sa.Column('inspection_profile_id', sa.String(100), sa.ForeignKey('wms.inspection_profiles.id'), nullable=False),
        schema='wms',
    )
    op.execute(
        "INSERT INTO wms.inspection_types (id, name) VALUES ('INBOUND', 'Inbound'), ('RETURN', 'Returns'), ('QC', 'Quality control'), ('AD_HOC', 'Ad hoc')"
    )
    op.execute(
        "INSERT INTO wms.product_inspection_profiles SELECT id, 'INBOUND', inbound_inspection_profile_id FROM wms.products WHERE inbound_inspection_profile_id IS NOT NULL"
    )
    op.execute(
        "INSERT INTO wms.product_inspection_profiles SELECT id, 'RETURN', return_inspection_profile_id FROM wms.products WHERE return_inspection_profile_id IS NOT NULL"
    )
    # Preserve any historical context labels before introducing the FK.
    op.execute(
        'INSERT INTO wms.inspection_types (id, name) SELECT DISTINCT context, context FROM wms.inspections ON CONFLICT DO NOTHING'
    )
    op.drop_constraint('ck_inspections_context', 'inspections', schema='wms', type_='check')
    op.alter_column('inspections', 'context', type_=sa.String(100), existing_type=sa.String(20), schema='wms')
    op.create_foreign_key(
        'fk_inspections_context_type',
        'inspections',
        'inspection_types',
        ['context'],
        ['id'],
        source_schema='wms',
        referent_schema='wms',
    )
    op.add_column('inspections', sa.Column('revision', sa.Integer(), nullable=False, server_default='0'), schema='wms')
    # Do not silently cancel or discard existing duplicate work: fail for reconciliation.
    op.create_index(
        'uq_inspections_active_inventory_type',
        'inspections',
        ['inventory_id', 'context'],
        unique=True,
        schema='wms',
        postgresql_where=sa.text("status IN ('PENDING', 'IN_PROGRESS')"),
    )
    for name in ('inbound', 'return'):
        op.drop_constraint(f'fk_products_{name}_inspection_profile_id', 'products', schema='wms', type_='foreignkey')
        op.drop_column('products', f'{name}_inspection_profile_id', schema='wms')


def downgrade():
    # Extra types cannot be represented by the old context check; refuse data loss.
    op.execute(
        "DO $$ BEGIN IF EXISTS (SELECT 1 FROM wms.inspections WHERE context NOT IN ('INBOUND','RETURN','AD_HOC')) THEN RAISE EXCEPTION 'Additional inspection contexts exist; restore a backup for rollback'; END IF; END $$"
    )
    for name, context in (('inbound', 'INBOUND'), ('return', 'RETURN')):
        op.add_column('products', sa.Column(f'{name}_inspection_profile_id', sa.String(100)), schema='wms')
        op.create_foreign_key(
            f'fk_products_{name}_inspection_profile_id',
            'products',
            'inspection_profiles',
            [f'{name}_inspection_profile_id'],
            ['id'],
            source_schema='wms',
            referent_schema='wms',
        )
        op.execute(
            f"UPDATE wms.products p SET {name}_inspection_profile_id = COALESCE((SELECT inspection_profile_id FROM wms.product_inspection_profiles x WHERE x.product_id=p.id AND x.inspection_type_id='{context}'), (SELECT default_inspection_profile_id FROM wms.inspection_types WHERE id='{context}'))"
        )
    op.drop_index('uq_inspections_active_inventory_type', table_name='inspections', schema='wms')
    op.drop_column('inspections', 'revision', schema='wms')
    op.drop_constraint('fk_inspections_context_type', 'inspections', schema='wms', type_='foreignkey')
    op.alter_column('inspections', 'context', type_=sa.String(20), existing_type=sa.String(100), schema='wms')
    op.create_check_constraint(
        'ck_inspections_context', 'inspections', "context IN ('INBOUND','RETURN','AD_HOC')", schema='wms'
    )
    op.drop_table('product_inspection_profiles', schema='wms')
    op.drop_table('inspection_types', schema='wms')
