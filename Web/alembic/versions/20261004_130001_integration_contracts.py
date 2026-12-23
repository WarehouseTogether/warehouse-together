"""Durable integration outcomes, command retries, count results and scoped keys."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20261004_130001"
down_revision = "20261004_120001"
branch_labels = None
depends_on = None

# Frozen public event fields. Database columns added later do not silently
# change the versioned integration payload or expose internal audit details.
EVENT_TABLES = {
    "products": ("products", "id,description,client_id,active,base_uom_code"),
    "orders": ("orders", "id,alias,client_id,status,customer,ship_by_date"),
    "orderlines": ("order-lines", "id,order_id,product_id,owner_id,ordered_quantity,fulfilment_quantity,is_shipped"),
    "inbound_orders": ("inbound-orders", "id,type,owner_id,status,supplier,expected_arrival_date"),
    "inbound_shipments": ("inbound-shipments", "id,reference,client_id,type,status,planned_start_at,planned_end_at"),
    "inbound_receipts": ("receipts", "id,product_id,owner_id,quantity,receipt_type,received_date,inbound_order_line_id,inbound_shipment_line_id,received_attributes"),
    "outbound_shipments": ("outbound-shipments", "id,reference,status,journey_id,tracking_reference,shipped_at"),
    "outbound_shipment_lines": ("shipment-lines", "id,outbound_shipment_id,orderline_id,quantity,status,shipped_at,owner_id_snapshot,product_id_snapshot,lot_code_snapshot,condition_code_snapshot"),
    "inventory_transaction_log": ("inventory-transactions", "id,inventory_id,event_type,change_type,reason_code,request_id,from_product_id,to_product_id,from_location_id,to_location_id,from_container_id,to_container_id,from_receipt_id,to_receipt_id,from_quantity,to_quantity,quantity_change,changed_at"),
    "work_order_completions": ("production-completions", "id,work_order_id,quantity,output_receipt_id,request_id,completed_at"),
}


def install_event_triggers(connection):
    connection.execute(sa.text("""
        CREATE FUNCTION engine.record_warehouse_event() RETURNS trigger
        LANGUAGE plpgsql AS $$
        DECLARE row_data jsonb; event_data jsonb; owner_code text; client_code text;
                old_owner_code text; new_owner_code text; old_client_code text; new_client_code text;
        BEGIN
          row_data := CASE WHEN TG_OP = 'DELETE' THEN to_jsonb(OLD) ELSE to_jsonb(NEW) END;
          IF TG_OP = 'UPDATE' AND to_jsonb(OLD) = row_data THEN RETURN NEW; END IF;
          SELECT COALESCE(jsonb_object_agg(key, value), '{}'::jsonb) INTO event_data
            FROM jsonb_each(row_data) WHERE key = ANY(string_to_array(TG_ARGV[1], ','));
          owner_code := COALESCE(row_data->>'owner_id', row_data->>'owner_id_snapshot',
                                row_data->'new_row'->>'owner_id', row_data->'old_row'->>'owner_id');
          IF TG_ARGV[0] = 'production-completions' THEN
            SELECT owner_id INTO owner_code FROM wms.work_orders WHERE id = row_data->>'work_order_id';
          END IF;
          client_code := row_data->>'client_id';
          IF owner_code IS NOT NULL THEN
            SELECT client_id INTO client_code FROM wms.owners WHERE id = owner_code;
          END IF;
          IF TG_ARGV[0] = 'inventory-transactions' THEN
            old_owner_code := row_data->'old_row'->>'owner_id';
            new_owner_code := row_data->'new_row'->>'owner_id';
            IF old_owner_code IS NOT NULL AND new_owner_code IS NOT NULL
               AND old_owner_code IS DISTINCT FROM new_owner_code THEN
              -- One owner identity cannot authorize both sides of a transfer.
              -- Client-only readers can see an internal transfer within their
              -- client; crossing clients is visible only to unrestricted keys.
              owner_code := NULL;
              SELECT client_id INTO old_client_code FROM wms.owners WHERE id = old_owner_code;
              SELECT client_id INTO new_client_code FROM wms.owners WHERE id = new_owner_code;
              client_code := CASE WHEN old_client_code = new_client_code THEN new_client_code ELSE NULL END;
            END IF;
          END IF;
          INSERT INTO engine.warehouse_events
            (transaction_id,event_type,resource,resource_id,client_id,owner_id,payload)
          VALUES (txid_current(), TG_ARGV[0] || '.' || lower(TG_OP), TG_ARGV[0], row_data->>'id',
                  client_code,owner_code,jsonb_build_object('operation',lower(TG_OP),'data',event_data));
          RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
        END $$
    """))
    for table, (resource, fields) in EVENT_TABLES.items():
        connection.execute(sa.text(f"""
            CREATE TRIGGER integration_outcome AFTER INSERT OR UPDATE OR DELETE ON wms.{table}
            FOR EACH ROW EXECUTE FUNCTION engine.record_warehouse_event('{resource}', '{fields}')
        """))


def upgrade():
    for name in ("scopes", "client_ids", "owner_ids"):
        op.add_column("api_keys", sa.Column(name, postgresql.JSONB(), nullable=True), schema="engine")
    op.add_column("api_keys", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True), schema="engine")
    op.create_table("api_requests",
        sa.Column("actor", sa.String(255), primary_key=True),
        sa.Column("operation", sa.String(160), primary_key=True),
        sa.Column("request_key", sa.String(128), primary_key=True),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("response", postgresql.JSONB()), sa.Column("status_code", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()), schema="engine")
    op.create_table("warehouse_events",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("transaction_id", sa.BigInteger(), nullable=False),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("resource", sa.String(80), nullable=False), sa.Column("resource_id", sa.Text(), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("client_id", sa.Text()), sa.Column("owner_id", sa.Text()),
        sa.Column("payload", postgresql.JSONB(), nullable=False), schema="engine")
    op.create_index("ix_warehouse_events_cursor", "warehouse_events", ["transaction_id", "id"], schema="engine")
    op.create_index("ix_warehouse_events_resource", "warehouse_events", ["resource", "resource_id"], schema="engine")
    op.create_table("inventory_snapshots",
        sa.Column("id", sa.String(36), primary_key=True), sa.Column("actor", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("filters", postgresql.JSONB(), nullable=False), sa.Column("event_cursor", sa.String(128), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False), sa.Column("rows", postgresql.JSONB(), nullable=False), schema="engine")
    op.create_table("count_submissions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("task_header_id", sa.BigInteger(), sa.ForeignKey("wms.task_header.id")),
        sa.Column("location_id", sa.Text(), sa.ForeignKey("wms.locations.id"), nullable=False),
        sa.Column("counted_by_user_id", sa.Integer(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("counted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("count_mode", sa.String(20)), sa.Column("posted", sa.Boolean()),
        sa.Column("result", postgresql.JSONB(), nullable=False), schema="wms")
    op.create_index("ix_count_submissions_location_counted_at", "count_submissions", ["location_id", "counted_at"], schema="wms")
    op.execute("""
        INSERT INTO wms.count_submissions (id,task_header_id,location_id,counted_by_user_id,counted_at,result)
        SELECT submission_id,min(task_header_id),min(location_id),min(counted_by_user_id),min(counted_at),
          jsonb_build_object('submission_id',submission_id,'location_id',min(location_id),
                             'historical',true,'results',jsonb_agg(to_jsonb(c) ORDER BY id))
        FROM wms.count_results c GROUP BY submission_id
    """)
    install_event_triggers(op.get_bind())


def downgrade():
    for table in EVENT_TABLES:
        op.execute(f"DROP TRIGGER integration_outcome ON wms.{table}")
    op.execute("DROP FUNCTION engine.record_warehouse_event()")
    for table, schema in (("count_submissions", "wms"), ("inventory_snapshots", "engine"),
                          ("warehouse_events", "engine"), ("api_requests", "engine")):
        op.drop_table(table, schema=schema)
    for name in ("scopes", "client_ids", "owner_ids", "expires_at"):
        op.drop_column("api_keys", name, schema="engine")
