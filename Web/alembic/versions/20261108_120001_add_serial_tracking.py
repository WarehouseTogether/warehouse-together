"""Add serial capture modes and serial-numbered inventory lines (online-safe).

A serialised unit is an inventory line with quantity 1 and a serial_number.
Products gain a capture mode that decides when processes ask for serials.
A trigger on products stamps each mode change. When a product leaves FULL,
the scheduled "Clear Serials After Leaving FULL" job (not a trigger) clears
the serial on its lines that are not in packed cartons, in short batches.
Serial history is read from the existing audit log, shipment-line snapshots
and receipts, so no serial table is added.

This revision runs while the warehouse is live; no maintenance window is
needed. It follows docs/operations/migration-policy.md (expand only: no
existing structure changes meaning, nothing is removed).

Forward behaviour
-----------------
Every new column is nullable without a default, or has a constant default
(``products.serial_capture DEFAULT 'NONE' NOT NULL``), so each ADD COLUMN is
a catalogue-only change on PostgreSQL 11+ and rewrites no table. The audit
log gains a plain nullable ``serial_number`` column, filled by the inventory
audit trigger functions (``public.inventory_insert_log`` / ``_update_log`` /
``_delete_log``, replaced here and in ``engine.automation_functions``) from
``COALESCE(NEW.serial_number, OLD.serial_number)`` of the inventory row. The
shipment-line integration event gains the additive ``serial_number_snapshot``
field. Existing stock, receipts, shipments and audit rows are unchanged.

Data backfill: none. Serial numbers did not exist before this revision, so
every existing audit, inventory, shipment-line and count row is correctly
NULL; the audit column only needs values for rows written after the trigger
functions are replaced, which happens in the same step that adds it.

Steps, locks and expected duration
----------------------------------
The whole upgrade runs in an autocommit block: each step below is its own
short transaction (or a single concurrent statement), committed before the
next starts. DDL that needs a brief exclusive lock runs with
``SET LOCAL lock_timeout`` (LOCK_TIMEOUT), so behind a long transaction the
step gives up quickly instead of queueing and blocking every other session.

1. products: ADD COLUMN serial_capture / serial_capture_changed_at /
   serial_clear_requested_at (set on leaving FULL, reset by the sweep job),
   ADD CONSTRAINT ... NOT VALID, install the mode-change stamp trigger.
   ACCESS EXCLUSIVE on products for milliseconds (catalogue only).
2. inventory: ADD COLUMN serial_number, three CHECKs NOT VALID.
   ACCESS EXCLUSIVE on inventory for milliseconds.
3. inventory_transaction_log: ADD COLUMN serial_number and replace the three
   audit functions in the same transaction. ACCESS EXCLUSIVE on the log for
   milliseconds; no rewrite whatever the log size.
4. outbound_shipment_lines: ADD COLUMN serial_number_snapshot, CHECK NOT
   VALID, replace the integration_outcome outbox trigger (drop and create in
   one transaction, so no event is missed). ACCESS EXCLUSIVE for milliseconds.
5. count_results: ADD COLUMN serial_number. ACCESS EXCLUSIVE for milliseconds.
6. VALIDATE CONSTRAINT for each NOT VALID check, one per transaction.
   SHARE UPDATE EXCLUSIVE (reads and writes continue); one sequential scan of
   the table, seconds for millions of rows.
7. CREATE INDEX CONCURRENTLY for ix_wms_inventory_location_id (a missing
   index for stock locks by location), ix_wms_allocations_inventory_id (a
   missing full index for the inventory-delete foreign-key check),
   uq_inventory_product_serial,
   ix_inventory_transaction_log_serial_number,
   ix_outbound_shipment_lines_serial_number_snapshot and
   ix_inbound_receipts_serial_keys. SHARE UPDATE EXCLUSIVE (reads and writes
   continue); two scans per table and a wait for transactions already open on
   it. The audit log index is the longest step, roughly a second per million
   log rows; it is partial and starts empty. These run without lock_timeout
   or statement_timeout so a long transaction delays them but cannot fail
   them part-way.

Lock timeouts and retries: a step that cannot get its lock within
LOCK_TIMEOUT is rolled back and retried, up to LOCK_ATTEMPTS times with
growing back-off (about two minutes in all). Writers wait at most
LOCK_TIMEOUT behind a waiting step. If every attempt fails the migration stops
with the lock-timeout error; find the long transaction (pg_stat_activity),
let it finish or end it, then re-run ``alembic upgrade head``.

Interrupted run
---------------
Because steps commit one by one, a failure or kill leaves the steps already
finished in place and ``alembic_version`` still at 20261023_120001. Every
step is idempotent (ADD COLUMN IF NOT EXISTS, constraints added only when
missing, CREATE OR REPLACE FUNCTION, triggers dropped and created in one
transaction, CREATE INDEX CONCURRENTLY IF NOT EXISTS), so re-running
``alembic upgrade head`` completes the rest. An interrupted concurrent build
leaves an INVALID index; the re-run drops it concurrently and builds it again.
Objects left by an earlier draft of this revision are reconciled rather than
silently kept by IF NOT EXISTS: a STORED GENERATED audit serial_number is
turned into a plain column (DROP EXPRESSION, catalogue only, PostgreSQL 13+),
checks and indexes whose definition differs from this revision (compared with
how this server deparses the intended definition on an empty LIKE copy) are
replaced, columns of any other shape stop the run with an error, and trigger
functions are always replaced.
A session advisory lock stops two runs overlapping (for example a re-run
started while a killed client's backend is still finishing a statement); the
second run stops with a message and can simply be repeated.
The partially applied state is safe for the running application: it only
adds unused nullable columns, unvalidated-but-enforced checks and triggers.

Recovery
--------
downgrade() removes the structures (indexes dropped concurrently, columns
dropped catalogue-only, the previous audit functions and outbox trigger
restored) only while no serial data has been recorded. Production rollback
uses the previous application version and the verified pre-upgrade backup;
take the backup before running this revision as usual.

Revision ID: 20261108_120001
Revises: 20261023_120001
Create Date: 2026-11-08 12:00:01
"""

import importlib.util
import logging
import time
from contextlib import contextmanager
from pathlib import Path

from alembic import op
import sqlalchemy as sa


revision = "20261108_120001"
down_revision = "20261023_120001"
branch_labels = None
depends_on = None

log = logging.getLogger("alembic.runtime.migration")

SCHEMA = "wms"
SERIAL_CAPTURE_MODES = ("NONE", "IN", "OUT", "IN_OUT", "FULL")
# Serials are printable ASCII (GS1 AI 21 is an ASCII subset), so case-insensitive
# matching is the same in Python and in PostgreSQL's upper() under any collation.
ASCII_SERIAL = r"'^[\x20-\x7e]+$'"

# Brief exclusive locks: give up quickly rather than queue every writer behind us.
LOCK_TIMEOUT = "2s"
LOCK_ATTEMPTS = 10
LOCK_NOT_AVAILABLE = "55P03"
RUN_LOCK_KEY = "wt-migration-20261108_120001"

# Keep in step with Web.models.serial_capture_trigger_sql (create_all installs).
SERIAL_CAPTURE_TRIGGER_SQL = """
CREATE OR REPLACE FUNCTION wms.stamp_serial_capture_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.serial_capture IS DISTINCT FROM OLD.serial_capture THEN
    NEW.serial_capture_changed_at := now();
    IF OLD.serial_capture = 'FULL' THEN
      NEW.serial_clear_requested_at := now();
    END IF;
  END IF;
  RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS stamp_serial_capture_change ON wms.products;
CREATE TRIGGER stamp_serial_capture_change BEFORE UPDATE OF serial_capture ON wms.products
FOR EACH ROW EXECUTE FUNCTION wms.stamp_serial_capture_change();
-- Leaving FULL is handled by the scheduled serial sweep, not a trigger; drop
-- the trigger an earlier draft of this revision installed.
DROP TRIGGER IF EXISTS clear_serials_leaving_full ON wms.products;
DROP FUNCTION IF EXISTS wms.clear_serials_leaving_full();
"""

SHIPMENT_LINE_EVENT_FIELDS = (
    "id,outbound_shipment_id,orderline_id,quantity,status,shipped_at,"
    "owner_id_snapshot,product_id_snapshot,lot_code_snapshot,condition_code_snapshot"
)
SERIAL_SHIPMENT_LINE_EVENT_FIELDS = SHIPMENT_LINE_EVENT_FIELDS + ",serial_number_snapshot"

# (table, constraint, check expression) - added NOT VALID, validated separately.
CHECK_CONSTRAINTS = (
    ("products", "ck_products_serial_capture",
     "serial_capture IN (" + ", ".join(f"'{mode}'" for mode in SERIAL_CAPTURE_MODES) + ")"),
    ("inventory", "ck_inventory_serial_number",
     "serial_number IS NULL OR (length(btrim(serial_number)) BETWEEN 1 AND 50)"),
    ("inventory", "ck_inventory_serial_quantity", "serial_number IS NULL OR quantity BETWEEN 0 AND 1"),
    ("inventory", "ck_inventory_serial_number_ascii", f"serial_number IS NULL OR serial_number ~ {ASCII_SERIAL}"),
    ("outbound_shipment_lines", "ck_outbound_shipment_lines_serial_ascii",
     f"serial_number_snapshot IS NULL OR serial_number_snapshot ~ {ASCII_SERIAL}"),
)

# (index name, CREATE INDEX CONCURRENTLY IF NOT EXISTS ... body after the name).
INDEXES = (
    # Not serial-specific: stock is locked by location (FOR UPDATE ... WHERE
    # location_id = ...) several times per pick and count, and had no index.
    ("ix_wms_inventory_location_id", "ON wms.inventory (location_id)", False),
    # Not serial-specific: every inventory delete's foreign-key check looks up
    # allocations by inventory_id; only a partial (ALLOCATED) index existed.
    ("ix_wms_allocations_inventory_id", "ON wms.allocations (inventory_id)", False),
    ("uq_inventory_product_serial",
     "ON wms.inventory (product_id, upper(serial_number)) WHERE serial_number IS NOT NULL", True),
    # Inserts fill to_product_id, deletes from_product_id, updates both.
    ("ix_inventory_transaction_log_serial_number",
     "ON wms.inventory_transaction_log (COALESCE(to_product_id, from_product_id), upper(serial_number)) "
     "WHERE serial_number IS NOT NULL", False),
    ("ix_outbound_shipment_lines_serial_number_snapshot",
     "ON wms.outbound_shipment_lines (product_id_snapshot, upper(serial_number_snapshot)) "
     "WHERE serial_number_snapshot IS NOT NULL", False),
    ("ix_inbound_receipts_serial_keys",
     "ON wms.inbound_receipts USING gin ((received_attributes -> 'serial_keys')) "
     "WHERE received_attributes ? 'serial_keys'", False),
)

# The inventory audit functions from 20260928_120001, plus the serial of the
# row: the new row's for inserts and updates (falling back to the old row's
# when an update clears it), the old row's for deletes. Fresh installs load
# these through deployment.engine_setup.core._load_inventory_audit_sql.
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
    serial_number,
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
    old_row->>'serial_number',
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
    serial_number,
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
    new_row->>'serial_number',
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
    serial_number,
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
    COALESCE(new_row->>'serial_number', old_row->>'serial_number'),
    old_row,
    new_row
  );
END;
$$ LANGUAGE plpgsql;""",
}


def install_shipment_line_event_trigger(connection, fields=SERIAL_SHIPMENT_LINE_EVENT_FIELDS):
    """Replace the shipment-line outbox trigger; fresh installs call this too.

    Drop and create run in the caller's transaction, so no event is missed.
    """
    exists = connection.execute(sa.text(
        "SELECT 1 FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
        "WHERE n.nspname = 'engine' AND p.proname = 'record_warehouse_event'"
    )).first()
    if exists is None:
        return
    connection.execute(sa.text("DROP TRIGGER IF EXISTS integration_outcome ON wms.outbound_shipment_lines"))
    connection.execute(sa.text(f"""
        CREATE TRIGGER integration_outcome AFTER INSERT OR UPDATE OR DELETE ON wms.outbound_shipment_lines
        FOR EACH ROW EXECUTE FUNCTION engine.record_warehouse_event('shipment-lines', '{fields}')
    """))


def _add_check_not_valid_sql(table, name, expression):
    return f"""DO $ck$ BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conrelid = '{SCHEMA}.{table}'::regclass AND conname = '{name}'
  ) THEN
    ALTER TABLE {SCHEMA}.{table} ADD CONSTRAINT {name} CHECK ({expression}) NOT VALID;
  END IF;
END $ck$"""


def _checks_for(table):
    return [_add_check_not_valid_sql(*check) for check in CHECK_CONSTRAINTS if check[0] == table]


# Columns this revision adds: (table, column, udt, max length, nullable, default).
# Checked after ADD COLUMN IF NOT EXISTS, which silently keeps an existing
# column of another shape (for example from an earlier draft of this revision).
COLUMNS = (
    ("products", "serial_capture", "varchar", 10, "NO", "'NONE'::character varying"),
    ("products", "serial_capture_changed_at", "timestamptz", None, "YES", None),
    ("products", "serial_clear_requested_at", "timestamptz", None, "YES", None),
    ("inventory", "serial_number", "text", None, "YES", None),
    ("inventory_transaction_log", "serial_number", "text", None, "YES", None),
    ("outbound_shipment_lines", "serial_number_snapshot", "text", None, "YES", None),
    ("count_results", "serial_number", "text", None, "YES", None),
)


def _drop_generated_audit_serial(connection):
    """An earlier draft made the audit column STORED GENERATED; make it a plain column.

    DROP EXPRESSION (PostgreSQL 13+) only changes the catalogue and keeps the
    stored values, which equal what the new audit functions write.
    """
    generated = connection.execute(sa.text(
        "SELECT attgenerated FROM pg_attribute WHERE attrelid = 'wms.inventory_transaction_log'::regclass "
        "AND attname = 'serial_number' AND NOT attisdropped"
    )).scalar()
    if generated:
        log.warning("inventory_transaction_log.serial_number is a generated column from a draft; dropping its expression")
        connection.execute(sa.text(
            f"ALTER TABLE {SCHEMA}.inventory_transaction_log ALTER COLUMN serial_number DROP EXPRESSION"
        ))


def _check_columns(connection):
    rows = connection.execute(sa.text(
        "SELECT table_name, column_name, udt_name, character_maximum_length, is_nullable, column_default, "
        "is_generated FROM information_schema.columns WHERE table_schema = :schema"
    ), {"schema": SCHEMA}).all()
    actual = {(row[0], row[1]): tuple(row[2:]) for row in rows}
    wrong = []
    for table, column, *expected in COLUMNS:
        found = actual.get((table, column))
        if found is None or list(found[:4]) != expected or found[4] != "NEVER":
            wrong.append(f"{table}.{column}: expected {expected}, found {found}")
    if wrong:
        raise RuntimeError("Columns do not have the shape this revision expects (earlier draft?): " + "; ".join(wrong))


def _probe_definitions(connection):
    """How this server deparses the intended checks and indexes.

    Built on empty ON COMMIT DROP copies of the tables (LIKE), so comparisons
    with existing objects don't depend on the PostgreSQL version's formatting.
    """
    tables = sorted({table for table, _name, _expression in CHECK_CONSTRAINTS}
                    | {body.split()[1].split(".")[1] for _name, body, _unique in INDEXES})
    for table in tables:
        connection.execute(sa.text(
            f"CREATE TEMP TABLE probe_{table} (LIKE {SCHEMA}.{table}) ON COMMIT DROP"
        ))
    checks = {}
    for table, name, expression in CHECK_CONSTRAINTS:
        connection.execute(sa.text(f"ALTER TABLE probe_{table} ADD CONSTRAINT {name} CHECK ({expression})"))
        checks[name] = connection.execute(sa.text(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :name "
            "AND conrelid = CAST(:table AS regclass)"
        ), {"name": name, "table": f"probe_{table}"}).scalar()
    indexes = {}
    for name, body, unique in INDEXES:
        table = body.split()[1].split(".")[1]
        probe_body = body.replace(f"{SCHEMA}.{table}", f"probe_{table}", 1)
        connection.execute(sa.text(f"CREATE {'UNIQUE ' if unique else ''}INDEX probe_{name} {probe_body}"))
        indexes[name] = _index_shape(connection.execute(sa.text(
            "SELECT pg_get_indexdef(CAST(:name AS regclass))"), {"name": f"probe_{name}"}).scalar())
    return checks, indexes


def _index_shape(definition):
    """``CREATE [UNIQUE] INDEX name ON table USING ...`` without the name and table."""
    head, _, tail = definition.partition(" USING ")
    return ("UNIQUE" in head.split(" ON ")[0], tail)


def _replace_stale_checks(connection, expected):
    for table, name, expression in CHECK_CONSTRAINTS:
        current = connection.execute(sa.text(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :name "
            f"AND conrelid = '{SCHEMA}.{table}'::regclass"
        ), {"name": name}).scalar()
        # pg_get_constraintdef appends " NOT VALID" until VALIDATE has run.
        if current is not None and current.removesuffix(" NOT VALID") != expected[name]:
            log.warning("%s differs from this revision (%s); replacing it", name, current)
            _step(connection, f"replace {name}", [
                f"ALTER TABLE {SCHEMA}.{table} DROP CONSTRAINT {name}",
                _add_check_not_valid_sql(table, name, expression),
            ])


def _set_automation_sql(connection, functions):
    for name, sql in functions.items():
        connection.execute(sa.text(sql))
        connection.execute(
            sa.text("UPDATE engine.automation_functions SET sql = :sql WHERE function_name = :name"),
            {"name": name, "sql": sql},
        )


def _step(connection, name, work):
    """Run one short transaction with lock_timeout, retrying when a lock is busy.

    ``work`` is a list of SQL statements or a callable taking the connection.
    The connection is in autocommit mode, so BEGIN/COMMIT here delimit the step.
    """
    for attempt in range(1, LOCK_ATTEMPTS + 1):
        started = time.monotonic()
        connection.exec_driver_sql("BEGIN")
        try:
            connection.exec_driver_sql(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
            connection.exec_driver_sql("SET LOCAL statement_timeout = 0")
            if callable(work):
                work(connection)
            else:
                for sql in work:
                    connection.execute(sa.text(sql))
        except sa.exc.DBAPIError as exc:
            connection.exec_driver_sql("ROLLBACK")
            if getattr(exc.orig, "pgcode", None) != LOCK_NOT_AVAILABLE or attempt == LOCK_ATTEMPTS:
                raise
            delay = min(2 ** (attempt - 1), 15)
            log.warning("%s: lock busy (attempt %d/%d), retrying in %ss", name, attempt, LOCK_ATTEMPTS, delay)
            time.sleep(delay)
            continue
        except BaseException:
            connection.exec_driver_sql("ROLLBACK")
            raise
        connection.exec_driver_sql("COMMIT")
        log.info("%s: done in %.2fs", name, time.monotonic() - started)
        return


def _index_state(connection, name):
    """True (valid), False (INVALID, left by an interrupted concurrent build) or None (absent)."""
    return connection.execute(sa.text(
        "SELECT i.indisvalid FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
        "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = :schema AND c.relname = :name"
    ), {"schema": SCHEMA, "name": name}).scalar()


def _without_timeouts(connection):
    # Concurrent builds wait for open transactions on the table; that wait must
    # not hit lock_timeout, or the build fails part-way and leaves an INVALID index.
    connection.exec_driver_sql("SET lock_timeout = 0")
    connection.exec_driver_sql("SET statement_timeout = 0")


def _reset_timeouts(connection):
    connection.exec_driver_sql("RESET lock_timeout")
    connection.exec_driver_sql("RESET statement_timeout")


def _create_index_concurrently(connection, name, body, unique, expected_shape=None):
    state = _index_state(connection, name)
    if state is True and expected_shape is not None:
        current = connection.execute(sa.text("SELECT pg_get_indexdef(CAST(:name AS regclass))"),
                                     {"name": f"{SCHEMA}.{name}"}).scalar()
        if _index_shape(current) != expected_shape:
            log.warning("%s differs from this revision (%s); rebuilding it", name, current)
            state = False
    if state is True:
        return
    started = time.monotonic()
    if state is False:
        log.warning("%s is INVALID or stale; dropping and rebuilding", name)
        connection.exec_driver_sql(f"DROP INDEX CONCURRENTLY IF EXISTS {SCHEMA}.{name}")
    unique_sql = "UNIQUE " if unique else ""
    connection.execute(sa.text(f"CREATE {unique_sql}INDEX CONCURRENTLY IF NOT EXISTS {name} {body}"))
    if _index_state(connection, name) is not True:
        raise RuntimeError(f"{SCHEMA}.{name} was not built; re-run the migration")
    log.info("%s: built concurrently in %.2fs", name, time.monotonic() - started)


def _bind_online():
    if op.get_context().as_sql:
        raise RuntimeError("20261108_120001 runs step by step against a live database; offline SQL is not supported")
    return op.get_bind()


@contextmanager
def _single_runner(connection):
    """Refuse to run beside another copy (e.g. a killed client whose backend is still finishing)."""
    if not connection.execute(sa.text("SELECT pg_try_advisory_lock(hashtext(:key))"), {"key": RUN_LOCK_KEY}).scalar():
        raise RuntimeError(
            f"Another run of {revision} holds its advisory lock; wait for it to finish "
            "(see pg_stat_activity) and re-run"
        )
    try:
        yield
    finally:
        connection.execute(sa.text("SELECT pg_advisory_unlock(hashtext(:key))"), {"key": RUN_LOCK_KEY})


def upgrade():
    _bind_online()
    with op.get_context().autocommit_block(), _single_runner(op.get_bind()):
        connection = op.get_bind()
        _step(connection, "products: serial capture columns and triggers", [
            f"ALTER TABLE {SCHEMA}.products"
            " ADD COLUMN IF NOT EXISTS serial_capture varchar(10) DEFAULT 'NONE' NOT NULL,"
            " ADD COLUMN IF NOT EXISTS serial_capture_changed_at timestamptz,"
            " ADD COLUMN IF NOT EXISTS serial_clear_requested_at timestamptz",
            *_checks_for("products"),
            SERIAL_CAPTURE_TRIGGER_SQL,
        ])
        _step(connection, "inventory: serial_number", [
            f"ALTER TABLE {SCHEMA}.inventory ADD COLUMN IF NOT EXISTS serial_number text",
            *_checks_for("inventory"),
        ])

        def audit_log(conn):
            conn.execute(sa.text(
                f"ALTER TABLE {SCHEMA}.inventory_transaction_log ADD COLUMN IF NOT EXISTS serial_number text"
            ))
            _drop_generated_audit_serial(conn)  # Before the functions start writing it.
            _set_automation_sql(conn, CANONICAL_FUNCTION_SQL)

        _step(connection, "inventory_transaction_log: serial_number and audit functions", audit_log)

        def shipment_lines(conn):
            conn.execute(sa.text(
                f"ALTER TABLE {SCHEMA}.outbound_shipment_lines ADD COLUMN IF NOT EXISTS serial_number_snapshot text"
            ))
            for sql in _checks_for("outbound_shipment_lines"):
                conn.execute(sa.text(sql))
            install_shipment_line_event_trigger(conn)

        _step(connection, "outbound_shipment_lines: serial_number_snapshot and outbox trigger", shipment_lines)
        _step(connection, "count_results: serial_number", [
            f"ALTER TABLE {SCHEMA}.count_results ADD COLUMN IF NOT EXISTS serial_number text",
        ])
        _check_columns(connection)
        expected = {}
        _step(connection, "probe intended definitions",
              lambda conn: expected.update(zip(("checks", "indexes"), _probe_definitions(conn))))
        _replace_stale_checks(connection, expected["checks"])
        for table, name, _expression in CHECK_CONSTRAINTS:
            _step(connection, f"validate {name}", [f"ALTER TABLE {SCHEMA}.{table} VALIDATE CONSTRAINT {name}"])
        _without_timeouts(connection)
        try:
            for name, body, unique in INDEXES:
                _create_index_concurrently(connection, name, body, unique, expected["indexes"][name])
        finally:
            _reset_timeouts(connection)


def _previous_audit_sql():
    path = Path(__file__).with_name("20260928_120001_add_kitting.py")
    spec = importlib.util.spec_from_file_location("_wt_kitting_audit_sql", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.CANONICAL_FUNCTION_SQL


def downgrade():
    connection = _bind_online()
    # Never discard serial history on rollback; restore the backup instead.
    connection.execute(sa.text("""DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM wms.inventory WHERE serial_number IS NOT NULL)
         OR EXISTS (SELECT 1 FROM wms.products WHERE serial_capture <> 'NONE')
         OR EXISTS (SELECT 1 FROM wms.outbound_shipment_lines WHERE serial_number_snapshot IS NOT NULL)
         OR EXISTS (SELECT 1 FROM wms.count_results WHERE serial_number IS NOT NULL)
         OR EXISTS (SELECT 1 FROM wms.inventory_transaction_log WHERE serial_number IS NOT NULL)
         OR EXISTS (SELECT 1 FROM wms.inbound_receipts WHERE received_attributes ? 'serial_keys') THEN
        RAISE EXCEPTION 'Serial data exists; rollback would lose serial history';
      END IF;
    END $$"""))
    previous_audit_sql = _previous_audit_sql()
    with op.get_context().autocommit_block(), _single_runner(op.get_bind()):
        connection = op.get_bind()
        _step(connection, "outbound_shipment_lines: previous outbox trigger",
              lambda conn: install_shipment_line_event_trigger(conn, SHIPMENT_LINE_EVENT_FIELDS))
        _without_timeouts(connection)
        try:
            for name, _body, _unique in reversed(INDEXES):
                connection.exec_driver_sql(f"DROP INDEX CONCURRENTLY IF EXISTS {SCHEMA}.{name}")
        finally:
            _reset_timeouts(connection)

        def audit_log(conn):
            # Restore the writers before dropping the column they fill.
            _set_automation_sql(conn, previous_audit_sql)
            conn.execute(sa.text(f"ALTER TABLE {SCHEMA}.inventory_transaction_log DROP COLUMN IF EXISTS serial_number"))

        _step(connection, "inventory_transaction_log: previous audit functions", audit_log)
        _step(connection, "count_results: drop serial_number", [
            f"ALTER TABLE {SCHEMA}.count_results DROP COLUMN IF EXISTS serial_number",
        ])
        _step(connection, "outbound_shipment_lines: drop serial_number_snapshot", [
            f"ALTER TABLE {SCHEMA}.outbound_shipment_lines"
            " DROP CONSTRAINT IF EXISTS ck_outbound_shipment_lines_serial_ascii,"
            " DROP COLUMN IF EXISTS serial_number_snapshot",
        ])
        _step(connection, "inventory: drop serial_number", [
            f"ALTER TABLE {SCHEMA}.inventory"
            " DROP CONSTRAINT IF EXISTS ck_inventory_serial_number_ascii,"
            " DROP CONSTRAINT IF EXISTS ck_inventory_serial_quantity,"
            " DROP CONSTRAINT IF EXISTS ck_inventory_serial_number,"
            " DROP COLUMN IF EXISTS serial_number",
        ])
        _step(connection, "products: drop serial capture", [
            "DROP TRIGGER IF EXISTS clear_serials_leaving_full ON wms.products",
            "DROP FUNCTION IF EXISTS wms.clear_serials_leaving_full()",
            "DROP TRIGGER IF EXISTS stamp_serial_capture_change ON wms.products",
            "DROP FUNCTION IF EXISTS wms.stamp_serial_capture_change()",
            f"ALTER TABLE {SCHEMA}.products"
            " DROP CONSTRAINT IF EXISTS ck_products_serial_capture,"
            " DROP COLUMN IF EXISTS serial_clear_requested_at,"
            " DROP COLUMN IF EXISTS serial_capture_changed_at,"
            " DROP COLUMN IF EXISTS serial_capture",
        ])
