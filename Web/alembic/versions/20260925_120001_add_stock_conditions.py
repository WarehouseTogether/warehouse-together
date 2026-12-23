"""Add inventory conditions and preserve condition in operational snapshots."""

from alembic import op
import sqlalchemy as sa

revision = '20260925_120001'
down_revision = '20260906_130001'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'condition_codes',
        sa.Column('code', sa.String(30), primary_key=True),
        sa.Column('description', sa.Text(), nullable=False),
        sa.Column('allocatable', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('active', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.CheckConstraint("code ~ '^[A-Z0-9_]+$'", name='ck_condition_codes_code'),
        sa.CheckConstraint('length(btrim(description)) > 0', name='ck_condition_codes_description'),
        schema='wms',
    )
    op.execute(
        "INSERT INTO wms.condition_codes(code,description,allocatable) VALUES ('GOOD','Good stock',true),('DAMAGED','Damaged stock',false)"
    )
    op.add_column(
        'inventory', sa.Column('condition_code', sa.String(30), nullable=False, server_default='GOOD'), schema='wms'
    )
    op.create_foreign_key(
        'fk_inventory_condition_code',
        'inventory',
        'condition_codes',
        ['condition_code'],
        ['code'],
        source_schema='wms',
        referent_schema='wms',
        onupdate='RESTRICT',
        ondelete='RESTRICT',
    )
    op.create_index('ix_wms_inventory_condition_code', 'inventory', ['condition_code'], schema='wms')
    op.add_column('outbound_shipment_lines', sa.Column('condition_code_snapshot', sa.String(30)), schema='wms')
    op.add_column('count_results', sa.Column('condition_code', sa.String(30)), schema='wms')
    # Configuration forms use SQL, so protect the invariant for every writer.
    op.execute("""
    CREATE OR REPLACE FUNCTION wms.guard_condition_code() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Retire condition codes by making them inactive';
      END IF;
      IF NEW.code IS DISTINCT FROM OLD.code OR NEW.allocatable IS DISTINCT FROM OLD.allocatable THEN
        RAISE EXCEPTION 'Condition code and allocatable behaviour cannot be changed; create a new code';
      END IF;
      IF NEW.code = 'GOOD' AND NOT NEW.active THEN
        RAISE EXCEPTION 'The default GOOD condition must remain active';
      END IF;
      RETURN NEW;
    END $$;
    CREATE TRIGGER guard_condition_code BEFORE UPDATE OR DELETE ON wms.condition_codes
    FOR EACH ROW EXECUTE FUNCTION wms.guard_condition_code();
    """)


def downgrade():
    # Never erase meaningful condition or history on rollback.
    op.execute("""DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM wms.inventory WHERE condition_code <> 'GOOD')
         OR EXISTS (SELECT 1 FROM wms.condition_codes WHERE code NOT IN ('GOOD', 'DAMAGED'))
         OR EXISTS (SELECT 1 FROM wms.outbound_shipment_lines WHERE condition_code_snapshot IS NOT NULL)
         OR EXISTS (SELECT 1 FROM wms.count_results WHERE condition_code IS NOT NULL)
         OR EXISTS (SELECT 1 FROM wms.inventory_transaction_log WHERE change_type = 'CONDITION_CHANGE') THEN
        RAISE EXCEPTION 'Condition data exists; rollback would lose condition history';
      END IF;
    END $$""")
    op.drop_column('count_results', 'condition_code', schema='wms')
    op.drop_column('outbound_shipment_lines', 'condition_code_snapshot', schema='wms')
    op.drop_column('inventory', 'condition_code', schema='wms')
    op.drop_table('condition_codes', schema='wms')
    op.execute('DROP FUNCTION wms.guard_condition_code()')
