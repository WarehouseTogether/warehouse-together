from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime
from enum import Enum
from importlib import import_module
from pathlib import Path

from sqlalchemy import DateTime, Enum as EnumType, text


WEB_ROOT = Path(__file__).resolve().parents[2]

# The newest migration a fresh install already contains. When you add a migration,
# add anything the models cannot create (functions, triggers, starting rows) below,
# then move this on. A test fails until you do.
COVERS_THROUGH = "20261223_140001"

PLANNING_UPDATES = (
    "20261222_120001_planning_daily_use",
    "20261222_130001_recurring_rotas",
    "20261222_140001_regenerate_removed_shifts",
)

FRESH_SQL = """
CREATE FUNCTION public.calculate_container_type_cube() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.cube IS NULL AND NEW.length IS NOT NULL AND NEW.width IS NOT NULL AND NEW.height IS NOT NULL THEN
        NEW.cube := NEW.length::bigint * NEW.width::bigint * NEW.height::bigint;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER container_type_cube_trigger BEFORE INSERT OR UPDATE ON wms.container_types
    FOR EACH ROW EXECUTE FUNCTION public.calculate_container_type_cube();

COMMENT ON CONSTRAINT ck_orders_delivery_country ON wms.orders IS
    'Enter the country as its two-letter code, such as GB';
ALTER TABLE engine.handset_process_installs ADD COLUMN category varchar;
CREATE INDEX ix_handset_process_installs_category ON engine.handset_process_installs (category);
CREATE INDEX ix_allocations_allocation_queue_id ON wms.allocations (allocation_queue_id);
CREATE INDEX ix_wms_count_results_owner_id ON wms.count_results (owner_id);
CREATE INDEX ix_reason_code_type_links_type_code ON wms.reason_code_type_links (type_code);
CREATE INDEX ix_waves_clustering_requested_pending ON wms.waves (priority, created_at, id)
    WHERE clustering_requested_at IS NOT NULL;

-- Every new item is measured in this unit unless it is changed.
INSERT INTO wms.uoms (code, name, active) VALUES ('EA', 'Each', true);

INSERT INTO wms.reason_code_types (code, description, sort_order, active, updated_at) VALUES
    ('ADJUSTMENT_POSITIVE', 'Positive stock adjustment', 10, true, now()),
    ('ADJUSTMENT_NEGATIVE', 'Negative stock adjustment', 20, true, now()),
    ('LOCATION_LOCK', 'Location lock', 30, true, now()),
    ('SHORT_PICK', 'Short pick exception', 40, true, now());
INSERT INTO wms.reason_codes (code, description, active, updated_at) VALUES
    ('COUNT', 'Adjustment from count', true, now()),
    ('DAMAGE', 'Damaged product', true, now()),
    ('FOUND', 'Found stock', true, now()),
    ('LOST', 'Lost stock', true, now()),
    ('SHORT_PICK', 'Short pick exception', true, now());
INSERT INTO wms.reason_code_type_links (reason_code, type_code, active, updated_at) VALUES
    ('COUNT', 'ADJUSTMENT_POSITIVE', true, now()),
    ('FOUND', 'ADJUSTMENT_POSITIVE', true, now()),
    ('COUNT', 'ADJUSTMENT_NEGATIVE', true, now()),
    ('DAMAGE', 'ADJUSTMENT_NEGATIVE', true, now()),
    ('LOST', 'ADJUSTMENT_NEGATIVE', true, now()),
    ('COUNT', 'LOCATION_LOCK', true, now()),
    ('DAMAGE', 'LOCATION_LOCK', true, now()),
    ('DAMAGE', 'SHORT_PICK', true, now()),
    ('SHORT_PICK', 'SHORT_PICK', true, now());
"""


def _ensure_repo_path() -> None:
    repo_root = WEB_ROOT.parent
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))


def _migration(name: str):
    return import_module(f"Web.alembic.versions.{name}")


def set_column_defaults(connection, metadata) -> None:
    """Give the database the models' own defaults, so pages that insert with SQL work as after an upgrade."""
    for table in metadata.sorted_tables:
        for column in table.columns:
            if column.server_default is not None or column.default is None or column.primary_key:
                continue
            value = column.default.arg
            if column.default.is_callable:
                value = value(None)
                if isinstance(value, datetime) and isinstance(column.type, DateTime):
                    value = None
                elif not isinstance(value, (dict, list)):
                    continue  # made afresh for every row
            elif not column.default.is_scalar:
                continue
            if isinstance(value, Enum):
                # An Enum column stores the name; any other column stores the value.
                value = value.name if isinstance(column.type, EnumType) else value.value
            if value is None:
                default = "now()" if column.type.timezone else "(now() AT TIME ZONE 'utc')"
            elif isinstance(value, (dict, list)):
                default = "'" + json.dumps(value).replace("'", "''") + "'"
            else:
                default = "'" + str(value).replace("'", "''") + "'"
            connection.exec_driver_sql(
                f'ALTER TABLE "{table.schema or "public"}"."{table.name}" ALTER COLUMN "{column.name}" SET DEFAULT {default}',
                execution_options={"no_parameters": True},
            )


def create_current_schema() -> None:
    """Create the current model schema for a fresh database.

    This is intentionally only for empty databases. Existing databases should
    continue through Alembic migrations.
    """
    _ensure_repo_path()
    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext

    from Web.app import app
    from Web.database import db
    import Web.models  # noqa: F401
    import Web.printing.models  # noqa: F401
    import Scheduler.models  # noqa: F401

    with app.app_context():
        db.session.execute(text("CREATE SCHEMA IF NOT EXISTS engine"))
        db.session.execute(text("CREATE SCHEMA IF NOT EXISTS wms"))
        db.session.execute(text("SET search_path TO public, wms, engine"))
        db.session.commit()
        db.create_all()
        # Fresh installs stamp the migration head instead of replaying the
        # historical chain, so install its transactional outbox triggers too.
        integration = _migration("20261004_130001_integration_contracts")
        with db.engine.begin() as connection:
            integration.install_event_triggers(connection)
            serials = _migration("20261108_120001_add_serial_tracking")
            serials.install_shipment_line_event_trigger(connection)
            from Web.engine.orders.demand import install_demand_view

            install_demand_view(connection)
            from Web.engine.waves.demand import install_assignment_demand_views

            install_assignment_demand_views(connection)
            _migration("20261221_120001_planning").install(connection)
            with Operations.context(MigrationContext.configure(connection)):
                for name in PLANNING_UPDATES:
                    _migration(name).upgrade()
            connection.exec_driver_sql(FRESH_SQL, execution_options={"no_parameters": True})
            set_column_defaults(connection, db.metadata)
            _migration("20261223_130001_data_exchange").add_standard_layouts(connection)
        from Web.engine.inspection.service import seed_types

        seed_types()
        db.session.commit()


def stamp_alembic_head() -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", "stamp", "head"],
        cwd=WEB_ROOT,
        check=True,
    )


def bootstrap_fresh_database() -> None:
    create_current_schema()
    stamp_alembic_head()
