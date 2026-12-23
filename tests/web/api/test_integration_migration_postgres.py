"""Exercise the actual integration migration against disposable legacy tables."""

import importlib
import os
from uuid import uuid4

from alembic.migration import MigrationContext
from alembic.operations import Operations
import pytest
import sqlalchemy as sa

from Web.config import SQLALCHEMY_DATABASE_URI

pytestmark = pytest.mark.skipif(
    os.environ.get("API_INTEGRATION_POSTGRES_TESTS") != "1",
    reason="requires isolated PostgreSQL integration migration coverage",
)


def test_upgrade_backfills_count_history_preserves_keys_and_can_be_reapplied(monkeypatch):
    migration = importlib.import_module("Web.alembic.versions.20261004_130001_integration_contracts")
    schema = "integration_migration_test_" + uuid4().hex
    engine = sa.create_engine(os.environ.get("STOCK_POSTGRES_TEST_URL", SQLALCHEMY_DATABASE_URI))
    bind = engine.execution_options(schema_translate_map={"wms": schema, "engine": schema, None: schema})

    @sa.event.listens_for(engine, "before_cursor_execute", retval=True)
    def isolated_sql(_connection, _cursor, statement, parameters, _context, _many):
        return statement.replace("wms.", schema + ".").replace("engine.", schema + "."), parameters

    try:
        with bind.begin() as connection:
            connection.execute(sa.schema.CreateSchema(schema))
            connection.execute(sa.text(f'SET LOCAL search_path TO {schema}'))
            connection.execute(sa.text('CREATE TABLE engine.api_keys (id integer PRIMARY KEY, name text, key_hash text)'))
            connection.execute(sa.text("INSERT INTO engine.api_keys VALUES (1, 'existing', 'preserved-hash')"))
            connection.execute(sa.text('CREATE TABLE "user" (id integer PRIMARY KEY)'))
            connection.execute(sa.text('INSERT INTO "user" VALUES (1)'))
            connection.execute(sa.text('CREATE TABLE wms.locations (id text PRIMARY KEY)'))
            connection.execute(sa.text("INSERT INTO wms.locations VALUES ('COUNT-A')"))
            connection.execute(sa.text('CREATE TABLE wms.task_header (id bigint PRIMARY KEY)'))
            connection.execute(sa.text('CREATE TABLE wms.owners (id text PRIMARY KEY, client_id text)'))
            connection.execute(sa.text('CREATE TABLE wms.work_orders (id text PRIMARY KEY, owner_id text)'))
            for table in migration.EVENT_TABLES:
                connection.execute(sa.text(f'CREATE TABLE wms.{table} (id text PRIMARY KEY)'))
            connection.execute(sa.text('''CREATE TABLE wms.count_results (
                id bigint PRIMARY KEY, submission_id varchar(36) NOT NULL,
                task_header_id bigint, location_id text, counted_by_user_id integer,
                counted_at timestamptz, counted_quantity bigint, variance_quantity bigint
            )'''))
            connection.execute(sa.text('''INSERT INTO wms.count_results VALUES
                (1, 'old-submission', NULL, 'COUNT-A', 1, '2026-01-01T10:00:00Z', 8, -2),
                (2, 'old-submission', NULL, 'COUNT-A', 1, '2026-01-01T10:00:00Z', 5, 0)
            '''))
            monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(connection)))
            migration.upgrade()

            key = connection.execute(sa.text('SELECT * FROM engine.api_keys')).mappings().one()
            assert key['key_hash'] == 'preserved-hash'
            assert all(key[name] is None for name in ('scopes', 'client_ids', 'owner_ids', 'expires_at'))
            submission = connection.execute(sa.text('SELECT * FROM wms.count_submissions')).mappings().one()
            assert submission['id'] == 'old-submission'
            assert submission['count_mode'] is None and submission['posted'] is None
            assert submission['result']['historical'] is True
            assert [row['counted_quantity'] for row in submission['result']['results']] == [8, 5]
            assert connection.execute(sa.text('SELECT count(*) FROM engine.warehouse_events')).scalar_one() == 0

            # Use the actual installed trigger and prove repeat installation
            # through downgrade/upgrade does not leave duplicate triggers.
            connection.execute(sa.text("INSERT INTO wms.products VALUES ('NEW-SKU')"))
            assert connection.execute(sa.text('SELECT count(*) FROM engine.warehouse_events')).scalar_one() == 1
            migration.downgrade()
            assert connection.execute(sa.text('SELECT key_hash FROM engine.api_keys')).scalar_one() == 'preserved-hash'
            migration.upgrade()
            assert connection.execute(sa.text('SELECT count(*) FROM wms.count_submissions')).scalar_one() == 1
            connection.execute(sa.text("INSERT INTO wms.products VALUES ('AFTER-REAPPLY')"))
            event = connection.execute(sa.text('SELECT resource_id FROM engine.warehouse_events')).scalar_one()
            assert event == 'AFTER-REAPPLY'
    finally:
        with engine.begin() as connection:
            connection.execute(sa.schema.DropSchema(schema, cascade=True, if_exists=True))
        engine.dispose()
