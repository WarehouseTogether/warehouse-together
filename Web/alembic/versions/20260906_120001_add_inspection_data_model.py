"""Add inspection profiles, product assignments and execution results.

Additive schema only; no stock backfill or automatic inspection execution.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20260906_120001"
down_revision = "20260905_150001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'inspection_profiles',
        sa.Column('id', sa.String(length=100), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('created_by', sa.Integer(), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_by', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ['created_by'],
            ['user.id'],
        ),
        sa.ForeignKeyConstraint(
            ['updated_by'],
            ['user.id'],
        ),
        sa.PrimaryKeyConstraint('id'),
        schema='wms',
    )
    op.create_table(
        'inspection_profile_steps',
        sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('inspection_profile_id', sa.String(length=100), nullable=False),
        sa.Column('step_code', sa.String(length=100), nullable=False),
        sa.Column('sequence', sa.Integer(), nullable=False),
        sa.Column('step_type', sa.String(length=20), nullable=False),
        sa.Column('label', sa.Text(), nullable=False),
        sa.Column(
            'configuration',
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column('run_when', postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True),
        sa.CheckConstraint("jsonb_typeof(configuration) = 'object'", name='ck_inspection_profile_steps_configuration'),
        sa.CheckConstraint(
            "run_when IS NULL OR jsonb_typeof(run_when) = 'object'", name='ck_inspection_profile_steps_run_when'
        ),
        sa.CheckConstraint(
            "step_type IN ('QUESTION', 'INFORMATION', 'ACTION')", name='ck_inspection_profile_steps_type'
        ),
        sa.CheckConstraint('sequence > 0', name='ck_inspection_profile_steps_sequence'),
        sa.ForeignKeyConstraint(
            ['inspection_profile_id'],
            ['wms.inspection_profiles.id'],
        ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('inspection_profile_id', 'sequence', name='uq_inspection_profile_steps_sequence'),
        sa.UniqueConstraint('inspection_profile_id', 'step_code', name='uq_inspection_profile_steps_code'),
        schema='wms',
    )
    op.create_table(
        'inspections',
        sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('inspection_profile_id', sa.String(length=100), nullable=False),
        sa.Column('context', sa.String(length=20), nullable=False),
        sa.Column('status', sa.String(length=20), server_default='PENDING', nullable=False),
        sa.Column('outcome', sa.String(length=100), nullable=True),
        sa.Column('product_id', sa.Text(), nullable=False),
        sa.Column('owner_id', sa.Text(), nullable=False),
        sa.Column('receipt_id', sa.Text(), nullable=True),
        sa.Column('inventory_id', sa.BigInteger(), nullable=True),
        sa.Column('quantity', sa.BigInteger(), nullable=False),
        sa.Column('subject_snapshot', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('profile_snapshot', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('created_by', sa.Integer(), nullable=True),
        sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('request_key', sa.String(length=128), nullable=False),
        sa.CheckConstraint("context IN ('INBOUND', 'RETURN', 'AD_HOC')", name='ck_inspections_context'),
        sa.CheckConstraint("jsonb_typeof(profile_snapshot) = 'object'", name='ck_inspections_profile_snapshot'),
        sa.CheckConstraint("jsonb_typeof(subject_snapshot) = 'object'", name='ck_inspections_subject_snapshot'),
        sa.CheckConstraint(
            "status <> 'COMPLETED' OR (completed_at IS NOT NULL AND outcome IS NOT NULL AND length(trim(outcome)) > 0)",
            name='ck_inspections_completion',
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED')", name='ck_inspections_status'
        ),
        sa.CheckConstraint('quantity > 0', name='ck_inspections_quantity'),
        sa.ForeignKeyConstraint(
            ['created_by'],
            ['user.id'],
        ),
        sa.ForeignKeyConstraint(
            ['inspection_profile_id'],
            ['wms.inspection_profiles.id'],
        ),
        sa.ForeignKeyConstraint(['inventory_id'], ['wms.inventory.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(
            ['owner_id'],
            ['wms.owners.id'],
        ),
        sa.ForeignKeyConstraint(
            ['product_id'],
            ['wms.products.id'],
        ),
        sa.ForeignKeyConstraint(
            ['receipt_id'],
            ['wms.inbound_receipts.id'],
        ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('owner_id', 'request_key', name='uq_inspections_owner_request'),
        schema='wms',
    )
    op.create_index('ix_inspections_inventory_id', 'inspections', ['inventory_id'], unique=False, schema='wms')
    op.create_index(
        'ix_inspections_owner_status_created',
        'inspections',
        ['owner_id', 'status', 'created_at'],
        unique=False,
        schema='wms',
    )
    op.create_index('ix_inspections_receipt_id', 'inspections', ['receipt_id'], unique=False, schema='wms')
    op.create_table(
        'inspection_results',
        sa.Column('id', sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column('inspection_id', sa.BigInteger(), nullable=False),
        sa.Column('step_code', sa.String(length=100), nullable=False),
        sa.Column('sequence', sa.Integer(), nullable=False),
        sa.Column('step_type', sa.String(length=20), nullable=False),
        sa.Column('status', sa.String(length=20), server_default='PENDING', nullable=False),
        sa.Column(
            'result', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column('completed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('completed_by', sa.Integer(), nullable=True),
        sa.Column('channel', sa.String(length=20), nullable=True),
        sa.Column('task_detail_id', sa.BigInteger(), nullable=True),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.CheckConstraint(
            "channel IS NULL OR channel IN ('DESKTOP', 'HANDSET', 'SYSTEM')", name='ck_inspection_results_channel'
        ),
        sa.CheckConstraint("jsonb_typeof(result) = 'object'", name='ck_inspection_results_result'),
        sa.CheckConstraint(
            "status <> 'COMPLETED' OR completed_at IS NOT NULL", name='ck_inspection_results_completion'
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'COMPLETED', 'SKIPPED', 'FAILED')", name='ck_inspection_results_status'
        ),
        sa.CheckConstraint("step_type IN ('QUESTION', 'INFORMATION', 'ACTION')", name='ck_inspection_results_type'),
        sa.CheckConstraint('sequence > 0', name='ck_inspection_results_sequence'),
        sa.ForeignKeyConstraint(
            ['completed_by'],
            ['user.id'],
        ),
        sa.ForeignKeyConstraint(
            ['inspection_id'],
            ['wms.inspections.id'],
        ),
        sa.ForeignKeyConstraint(
            ['task_detail_id'],
            ['wms.task_detail.id'],
        ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('inspection_id', 'sequence', name='uq_inspection_results_sequence'),
        sa.UniqueConstraint('inspection_id', 'step_code', name='uq_inspection_results_step'),
        schema='wms',
    )
    op.add_column(
        'products', sa.Column('inbound_inspection_profile_id', sa.String(length=100), nullable=True), schema='wms'
    )
    op.create_foreign_key(
        'fk_products_inbound_inspection_profile_id',
        'products',
        'inspection_profiles',
        ['inbound_inspection_profile_id'],
        ['id'],
        source_schema='wms',
        referent_schema='wms',
    )
    op.add_column(
        'products', sa.Column('return_inspection_profile_id', sa.String(length=100), nullable=True), schema='wms'
    )
    op.create_foreign_key(
        'fk_products_return_inspection_profile_id',
        'products',
        'inspection_profiles',
        ['return_inspection_profile_id'],
        ['id'],
        source_schema='wms',
        referent_schema='wms',
    )


def downgrade():
    # Explicit schema rollback removes QC history; production recovery uses backups.
    op.drop_constraint("fk_products_return_inspection_profile_id", "products", schema="wms", type_="foreignkey")
    op.drop_constraint("fk_products_inbound_inspection_profile_id", "products", schema="wms", type_="foreignkey")
    op.drop_column("products", "return_inspection_profile_id", schema="wms")
    op.drop_column("products", "inbound_inspection_profile_id", schema="wms")
    op.drop_table("inspection_results", schema="wms")
    op.drop_table("inspections", schema="wms")
    op.drop_table("inspection_profile_steps", schema="wms")
    op.drop_table("inspection_profiles", schema="wms")
