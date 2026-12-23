"""Add versioned BOMs, work orders and atomic production completion history.

Additive tables and a nullable indexed audit reference; no stock backfill.
Run in maintenance mode. DDL is transactional; interrupted upgrades roll back.
Rollback after use requires the verified pre-upgrade backup.
"""

from alembic import op
import sqlalchemy as sa

revision = '20260928_120001'
down_revision = '20260927_120001'
branch_labels = None
depends_on = None

SCHEMA_SQL = [
    """
CREATE TABLE wms.boms (
	id BIGSERIAL NOT NULL, 
	code TEXT NOT NULL, 
	revision INTEGER NOT NULL, 
	product_id TEXT NOT NULL, 
	output_quantity BIGINT NOT NULL, 
	base_uom_code TEXT NOT NULL, 
	instructions TEXT DEFAULT '' NOT NULL, 
	status TEXT DEFAULT 'DRAFT' NOT NULL, 
	version BIGINT DEFAULT '1' NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	created_by TEXT NOT NULL, 
	released_at TIMESTAMP WITH TIME ZONE, 
	released_by TEXT, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_boms_code_revision UNIQUE (code, revision), 
	CONSTRAINT ck_boms_quantity CHECK (output_quantity > 0), 
	CONSTRAINT ck_boms_version CHECK (revision > 0 AND version > 0), 
	CONSTRAINT ck_boms_status CHECK (status IN ('DRAFT','RELEASED','RETIRED')), 
	FOREIGN KEY(product_id) REFERENCES wms.products (id), 
	FOREIGN KEY(base_uom_code) REFERENCES wms.uoms (code)
)

""",
    """CREATE INDEX ix_wms_boms_product_id ON wms.boms (product_id)""",
    """
CREATE TABLE wms.bom_lines (
	bom_id BIGINT NOT NULL, 
	product_id TEXT NOT NULL, 
	quantity BIGINT NOT NULL, 
	base_uom_code TEXT NOT NULL, 
	PRIMARY KEY (bom_id, product_id), 
	CONSTRAINT ck_bom_lines_quantity CHECK (quantity > 0), 
	FOREIGN KEY(bom_id) REFERENCES wms.boms (id), 
	FOREIGN KEY(product_id) REFERENCES wms.products (id), 
	FOREIGN KEY(base_uom_code) REFERENCES wms.uoms (code)
)

""",
    """
CREATE TABLE wms.work_orders (
	id TEXT NOT NULL, 
	bom_id BIGINT NOT NULL, 
	owner_id TEXT NOT NULL, 
	location_id TEXT NOT NULL, 
	quantity BIGINT NOT NULL, 
	status TEXT DEFAULT 'DRAFT' NOT NULL, 
	version BIGINT DEFAULT '1' NOT NULL, 
	due_date DATE, 
	notes TEXT DEFAULT '' NOT NULL, 
	external_source TEXT, 
	external_reference TEXT, 
	creation_hash VARCHAR(64) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	created_by TEXT NOT NULL, 
	released_at TIMESTAMP WITH TIME ZONE, 
	released_by TEXT, 
	closed_at TIMESTAMP WITH TIME ZONE, 
	closed_by TEXT, 
	close_reason TEXT, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_work_orders_external_reference UNIQUE (owner_id, external_source, external_reference), 
	CONSTRAINT ck_work_orders_quantity_version CHECK (quantity > 0 AND version > 0), 
	CONSTRAINT ck_work_orders_status CHECK (status IN ('DRAFT','RELEASED','IN_PROGRESS','COMPLETED','CANCELLED','CLOSED_SHORT')), 
	CONSTRAINT ck_work_orders_external_pair CHECK ((external_source IS NULL) = (external_reference IS NULL)), 
	FOREIGN KEY(bom_id) REFERENCES wms.boms (id), 
	FOREIGN KEY(owner_id) REFERENCES wms.owners (id), 
	FOREIGN KEY(location_id) REFERENCES wms.locations (id)
)

""",
    """CREATE INDEX ix_wms_work_orders_bom_id ON wms.work_orders (bom_id)""",
    """CREATE INDEX ix_work_orders_owner_status_due ON wms.work_orders (owner_id, status, due_date)""",
    """
CREATE TABLE wms.work_order_completions (
	id BIGSERIAL NOT NULL, 
	work_order_id TEXT NOT NULL, 
	quantity BIGINT NOT NULL, 
	output_receipt_id TEXT NOT NULL, 
	request_id VARCHAR(128) NOT NULL, 
	payload_hash VARCHAR(64) NOT NULL, 
	response JSONB, 
	completed_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
	completed_by TEXT NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_work_order_completions_request UNIQUE (work_order_id, request_id), 
	CONSTRAINT uq_work_order_completions_receipt UNIQUE (output_receipt_id), 
	CONSTRAINT ck_work_order_completions_quantity CHECK (quantity > 0 AND quantity <= 2147483647), 
	FOREIGN KEY(work_order_id) REFERENCES wms.work_orders (id), 
	FOREIGN KEY(output_receipt_id) REFERENCES wms.inbound_receipts (id)
)

""",
    """CREATE INDEX ix_wms_work_order_completions_work_order_id ON wms.work_order_completions (work_order_id)""",
]

CANONICAL_FUNCTION_SQL = {
    'inventory_delete_log': """CREATE OR REPLACE FUNCTION public.inventory_delete_log(
  old_row jsonb,
  tx_id bigint,
  db_user text,
  app_name text
) RETURNS void AS $$
DECLARE
  actor_ctx jsonb := wms.get_audit_context('wms.audit_actor');
  action_ctx jsonb := wms.get_audit_context('wms.audit_action');
BEGIN
  IF action_ctx ? 'completion_id' AND old_row ? 'lot_id' THEN
    old_row := old_row || jsonb_build_object('lot_snapshot',
      (SELECT jsonb_build_object('lot_code', lot_code, 'attributes', attributes)
       FROM wms.inventory_lots WHERE id = (old_row->>'lot_id')::bigint));
  END IF;
  INSERT INTO wms.inventory_transaction_log (
    completion_id,
    transaction_id,
    event_type,
    inventory_id,
    change_type,
    reason_code,
    changed_by_user_id,
    changed_by_username,
    change_source,
    db_username,
    application_name,
    request_id,
    from_product_id,
    from_location_id,
    from_container_id,
    from_receipt_id,
    from_quantity,
    old_row
  )
  VALUES (
    NULLIF(action_ctx->>'completion_id', '')::bigint,
    tx_id,
    'DELETE',
    (old_row->>'id')::bigint,
    action_ctx->>'change_type',
    CASE
      WHEN EXISTS (
        SELECT 1
        FROM wms.reason_codes rc
        WHERE rc.code = action_ctx->>'reason_code'
          AND rc.active IS TRUE
      ) THEN action_ctx->>'reason_code'
      ELSE NULL
    END,
    CASE
      WHEN actor_ctx ? 'user_id' THEN (actor_ctx->>'user_id')::bigint
      ELSE NULL
    END,
    actor_ctx->>'username',
    action_ctx->>'change_source',
    db_user,
    app_name,
    actor_ctx->>'request_id',
    old_row->>'product_id',
    old_row->>'location_id',
    old_row->>'container_id',
    old_row->>'receipt_id',
    CASE WHEN old_row ? 'quantity' THEN (old_row->>'quantity')::bigint ELSE NULL END,
    old_row
  );
END;
$$ LANGUAGE plpgsql;""",
    'inventory_insert_log': """CREATE OR REPLACE FUNCTION public.inventory_insert_log(
  new_row jsonb,
  tx_id bigint,
  db_user text,
  app_name text
) RETURNS void AS $$
DECLARE
  actor_ctx jsonb := wms.get_audit_context('wms.audit_actor');
  action_ctx jsonb := wms.get_audit_context('wms.audit_action');
BEGIN
  IF action_ctx ? 'completion_id' AND new_row ? 'lot_id' THEN
    new_row := new_row || jsonb_build_object('lot_snapshot',
      (SELECT jsonb_build_object('lot_code', lot_code, 'attributes', attributes)
       FROM wms.inventory_lots WHERE id = (new_row->>'lot_id')::bigint));
  END IF;
  INSERT INTO wms.inventory_transaction_log (
    completion_id,
    transaction_id,
    event_type,
    inventory_id,
    change_type,
    reason_code,
    changed_by_user_id,
    changed_by_username,
    change_source,
    db_username,
    application_name,
    request_id,
    to_product_id,
    to_location_id,
    to_container_id,
    to_receipt_id,
    to_quantity,
    new_row
  )
  VALUES (
    NULLIF(action_ctx->>'completion_id', '')::bigint,
    tx_id,
    'INSERT',
    (new_row->>'id')::bigint,
    action_ctx->>'change_type',
    CASE
      WHEN EXISTS (
        SELECT 1
        FROM wms.reason_codes rc
        WHERE rc.code = action_ctx->>'reason_code'
          AND rc.active IS TRUE
      ) THEN action_ctx->>'reason_code'
      ELSE NULL
    END,
    CASE
      WHEN actor_ctx ? 'user_id' THEN (actor_ctx->>'user_id')::bigint
      ELSE NULL
    END,
    actor_ctx->>'username',
    action_ctx->>'change_source',
    db_user,
    app_name,
    actor_ctx->>'request_id',
    new_row->>'product_id',
    new_row->>'location_id',
    new_row->>'container_id',
    new_row->>'receipt_id',
    CASE WHEN new_row ? 'quantity' THEN (new_row->>'quantity')::bigint ELSE NULL END,
    new_row
  );
END;
$$ LANGUAGE plpgsql;""",
    'inventory_update_log': """CREATE OR REPLACE FUNCTION public.inventory_update_log(
  old_row jsonb,
  new_row jsonb,
  tx_id bigint,
  db_user text,
  app_name text
) RETURNS void AS $$
DECLARE
  actor_ctx jsonb := wms.get_audit_context('wms.audit_actor');
  action_ctx jsonb := wms.get_audit_context('wms.audit_action');
BEGIN
  IF action_ctx ? 'completion_id' AND old_row ? 'lot_id' THEN
    old_row := old_row || jsonb_build_object('lot_snapshot',
      (SELECT jsonb_build_object('lot_code', lot_code, 'attributes', attributes)
       FROM wms.inventory_lots WHERE id = (old_row->>'lot_id')::bigint));
  END IF;
  IF action_ctx ? 'completion_id' AND new_row ? 'lot_id' THEN
    new_row := new_row || jsonb_build_object('lot_snapshot',
      (SELECT jsonb_build_object('lot_code', lot_code, 'attributes', attributes)
       FROM wms.inventory_lots WHERE id = (new_row->>'lot_id')::bigint));
  END IF;
  INSERT INTO wms.inventory_transaction_log (
    completion_id,
    transaction_id,
    event_type,
    inventory_id,
    change_type,
    reason_code,
    changed_by_user_id,
    changed_by_username,
    change_source,
    db_username,
    application_name,
    request_id,
    from_product_id,
    to_product_id,
    from_location_id,
    to_location_id,
    from_container_id,
    to_container_id,
    from_receipt_id,
    to_receipt_id,
    from_quantity,
    to_quantity,
    old_row,
    new_row
  )
  VALUES (
    NULLIF(action_ctx->>'completion_id', '')::bigint,
    tx_id,
    'UPDATE',
    COALESCE((new_row->>'id')::bigint, (old_row->>'id')::bigint),
    CASE
      WHEN old_row->>'condition_code' IS DISTINCT FROM new_row->>'condition_code'
        THEN 'CONDITION_CHANGE'
      ELSE action_ctx->>'change_type'
    END,
    CASE
      WHEN EXISTS (
        SELECT 1
        FROM wms.reason_codes rc
        WHERE rc.code = action_ctx->>'reason_code'
          AND rc.active IS TRUE
      ) THEN action_ctx->>'reason_code'
      ELSE NULL
    END,
    CASE
      WHEN actor_ctx ? 'user_id' THEN (actor_ctx->>'user_id')::bigint
      ELSE NULL
    END,
    actor_ctx->>'username',
    action_ctx->>'change_source',
    db_user,
    app_name,
    actor_ctx->>'request_id',
    old_row->>'product_id',
    new_row->>'product_id',
    old_row->>'location_id',
    new_row->>'location_id',
    old_row->>'container_id',
    new_row->>'container_id',
    old_row->>'receipt_id',
    new_row->>'receipt_id',
    CASE WHEN old_row ? 'quantity' THEN (old_row->>'quantity')::bigint ELSE NULL END,
    CASE WHEN new_row ? 'quantity' THEN (new_row->>'quantity')::bigint ELSE NULL END,
    old_row,
    new_row
  );
END;
$$ LANGUAGE plpgsql;""",
}


def upgrade():
    for sql in SCHEMA_SQL:
        op.execute(sql)
    op.add_column('inventory_transaction_log', sa.Column('completion_id', sa.BigInteger()), schema='wms')
    op.create_foreign_key(
        'fk_inventory_transaction_log_completion',
        'inventory_transaction_log',
        'work_order_completions',
        ['completion_id'],
        ['id'],
        source_schema='wms',
        referent_schema='wms',
    )
    op.create_index(
        'ix_wms_inventory_transaction_log_completion_id', 'inventory_transaction_log', ['completion_id'], schema='wms'
    )
    for name, sql in CANONICAL_FUNCTION_SQL.items():
        op.execute(sql)
        op.get_bind().execute(
            sa.text('UPDATE engine.automation_functions SET sql=:sql WHERE function_name=:name'),
            {'name': name, 'sql': sql},
        )


def downgrade():
    raise RuntimeError('Production history must be preserved; restore the verified pre-upgrade backup')
