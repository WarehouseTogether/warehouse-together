"""PostgreSQL schema tests. Set WT_INSPECTION_TEST_DATABASE_URL to an empty test DB.

All DDL/data is rolled back; the fixture refuses databases containing application tables.
"""

import importlib
import os
from datetime import datetime, timezone

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import configure_mappers

from Web.models import InspectionProfiles, InspectionProfileSteps, Inspections, InspectionResults, Products

types_migration = importlib.import_module("Web.alembic.versions.20260906_130001_add_inspection_types")

migration = importlib.import_module("Web.alembic.versions.20260906_120001_add_inspection_data_model")


def test_inspection_relationships_configure():
    configure_mappers()
    assert Inspections.results.property.mapper.class_ is InspectionResults


@pytest.fixture(scope="module")
def migrated_connection():
    url = os.getenv("WT_INSPECTION_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set WT_INSPECTION_TEST_DATABASE_URL to an empty PostgreSQL test database")
    engine = create_engine(url)
    assert engine.dialect.name == "postgresql"
    with engine.connect() as connection:
        existing = inspect(connection)
        assert not existing.has_table("user", schema="public")
        assert not existing.has_table("products", schema="wms")
        connection.rollback()
        transaction = connection.begin()
        try:
            # Minimal pre-existing FK targets isolate this additive revision from
            # unrelated historical migration failures. No application data is used.
            connection.execute(text("CREATE SCHEMA wms"))
            connection.execute(text('CREATE TABLE public."user" (id integer PRIMARY KEY)'))
            for name, key_type in [
                ("products", "text"),
                ("owners", "text"),
                ("inbound_receipts", "text"),
                ("inventory", "bigint"),
                ("task_detail", "bigint"),
            ]:
                connection.execute(text(f"CREATE TABLE wms.{name} (id {key_type} PRIMARY KEY)"))
            connection.execute(text("INSERT INTO wms.products VALUES ('PRODUCT')"))
            connection.execute(text("INSERT INTO wms.owners VALUES ('OWNER')"))
            connection.execute(text("INSERT INTO wms.inventory VALUES (1)"))
            with Operations.context(MigrationContext.configure(connection)):
                migration.upgrade()
                types_migration.upgrade()
            yield connection
        finally:
            transaction.rollback()
    engine.dispose()


@pytest.fixture
def connection(migrated_connection):
    with migrated_connection.begin_nested() as savepoint:
        yield migrated_connection
        savepoint.rollback()


def seed_inspection(connection, **overrides):
    connection.execute(InspectionProfiles.__table__.insert().values(id="RETURNS", name="Return checks"))
    values = dict(
        inspection_profile_id="RETURNS",
        context="RETURN",
        product_id="PRODUCT",
        owner_id="OWNER",
        inventory_id=1,
        quantity=1,
        request_key="receipt-1-item-1",
        subject_snapshot={"source_inventory_id": 1, "base_uom_code": "EA"},
        profile_snapshot={"steps": [{"step_code": "damage", "label": "Damaged?"}]},
    )
    values.update(overrides)
    return connection.scalar(Inspections.__table__.insert().values(**values).returning(Inspections.id))


def test_upgrade_preserves_products_and_matches_model_schema(connection):
    inspector = inspect(connection)
    assert connection.execute(text("SELECT * FROM wms.products")).one() == ("PRODUCT",)
    for model in (InspectionProfiles, InspectionProfileSteps, Inspections, InspectionResults):
        table = model.__table__
        actual = {c["name"]: c for c in inspector.get_columns(table.name, schema="wms")}
        assert set(actual) == set(table.c.keys())
        for column in table.c:
            assert actual[column.name]["nullable"] == column.nullable
            assert actual[column.name]["type"].compile(dialect=connection.dialect) == column.type.compile(
                dialect=connection.dialect
            )
        checks = {c["name"] for c in inspector.get_check_constraints(table.name, schema="wms")}
        expected_checks = {c.name for c in table.constraints if hasattr(c, "sqltext")}
        assert checks == expected_checks
        uniques = {tuple(c["column_names"]) for c in inspector.get_unique_constraints(table.name, schema="wms")}
        assert uniques == {
            tuple(c.columns.keys()) for c in table.constraints if c.__class__.__name__ == "UniqueConstraint"
        }


@pytest.mark.parametrize(
    "overrides",
    [
        {"quantity": 0},
        {"quantity": -1},
        {"context": "UNKNOWN"},
        {"status": "PASSED"},
        {"profile_snapshot": []},
        {"subject_snapshot": None},
        {"status": "COMPLETED"},
        {"status": "COMPLETED", "completed_at": datetime.now(timezone.utc), "outcome": " "},
    ],
)
def test_invalid_inspection_rejected(connection, overrides):
    with pytest.raises(IntegrityError):
        seed_inspection(connection, **overrides)


def test_duplicate_request_and_step_cannot_be_recorded(connection):
    inspection_id = seed_inspection(connection)
    original = connection.execute(select(Inspections.__table__)).mappings().one()
    with pytest.raises(IntegrityError), connection.begin_nested():
        connection.execute(Inspections.__table__.insert().values(**{k: v for k, v in original.items() if k != "id"}))
    result = dict(inspection_id=inspection_id, step_code="damage", sequence=10, step_type="QUESTION")
    connection.execute(InspectionResults.__table__.insert().values(**result))
    with pytest.raises(IntegrityError), connection.begin_nested():
        connection.execute(InspectionResults.__table__.insert().values(**result))


def test_snapshot_survives_profile_edit_and_inventory_deletion(connection):
    inspection_id = seed_inspection(connection)
    connection.execute(
        InspectionProfileSteps.__table__.insert().values(
            inspection_profile_id="RETURNS",
            step_code="damage",
            sequence=10,
            step_type="QUESTION",
            label="Damaged?",
        )
    )
    connection.execute(
        InspectionResults.__table__.insert().values(
            inspection_id=inspection_id,
            step_code="damage",
            sequence=10,
            step_type="QUESTION",
            result={"answer": True},
            status="COMPLETED",
            completed_at=datetime.now(timezone.utc),
            channel="HANDSET",
        )
    )
    connection.execute(InspectionProfileSteps.__table__.delete())
    connection.execute(InspectionProfiles.__table__.update().values(name="Changed checks"))
    connection.execute(text("DELETE FROM wms.inventory WHERE id = 1"))
    row = connection.execute(select(Inspections.__table__)).mappings().one()
    assert row["inventory_id"] is None
    assert row["subject_snapshot"]["source_inventory_id"] == 1
    assert row["profile_snapshot"]["steps"][0]["label"] == "Damaged?"
    assert connection.scalar(select(InspectionResults.result)) == {"answer": True}


@pytest.mark.parametrize(
    "overrides",
    [
        {"sequence": 0},
        {"step_type": "UNKNOWN"},
        {"status": "UNKNOWN"},
        {"channel": "UNKNOWN"},
        {"result": []},
        {"status": "COMPLETED"},
    ],
)
def test_invalid_step_result_rejected(connection, overrides):
    inspection_id = seed_inspection(connection)
    values = dict(inspection_id=inspection_id, step_code="damage", sequence=10, step_type="QUESTION")
    values.update(overrides)
    with pytest.raises(IntegrityError):
        connection.execute(InspectionResults.__table__.insert().values(**values))


def test_product_assignments_require_existing_profiles(connection):
    seed_inspection(connection)
    connection.execute(text("INSERT INTO wms.product_inspection_profiles VALUES ('PRODUCT','RETURN','RETURNS')"))
    with pytest.raises(IntegrityError), connection.begin_nested():
        connection.execute(text("UPDATE wms.product_inspection_profiles SET inspection_profile_id = 'MISSING'"))
    with pytest.raises(IntegrityError), connection.begin_nested():
        connection.execute(InspectionProfiles.__table__.delete())


def test_downgrade_then_upgrade_preserves_existing_product(connection):
    with Operations.context(MigrationContext.configure(connection)):
        types_migration.downgrade()
        migration.downgrade()
        assert connection.execute(text("SELECT * FROM wms.products")).one() == ("PRODUCT",)
        assert not inspect(connection).has_table("inspections", schema="wms")
        migration.upgrade()
        types_migration.upgrade()
    assert connection.execute(text("SELECT * FROM wms.products")).one() == ("PRODUCT",)


@pytest.mark.parametrize(
    "overrides",
    [
        {"sequence": 0},
        {"step_type": "UNKNOWN"},
        {"configuration": []},
        {"run_when": []},
    ],
)
def test_invalid_profile_step_rejected(connection, overrides):
    seed_inspection(connection)
    values = dict(
        inspection_profile_id="RETURNS", step_code="damage", sequence=10, step_type="QUESTION", label="Damaged?"
    )
    values.update(overrides)
    with pytest.raises(IntegrityError):
        connection.execute(InspectionProfileSteps.__table__.insert().values(**values))


def test_completed_inspection_and_action_result_round_trip(connection):
    now = datetime.now(timezone.utc)
    inspection_id = seed_inspection(connection, status="COMPLETED", outcome="QUARANTINE", completed_at=now)
    connection.execute(
        InspectionResults.__table__.insert().values(
            inspection_id=inspection_id,
            step_code="move",
            sequence=40,
            step_type="ACTION",
            status="COMPLETED",
            completed_at=now,
            channel="DESKTOP",
            result={"destination": "QUARANTINE", "transaction_id": 123},
        )
    )
    assert connection.scalar(select(Inspections.outcome)) == "QUARANTINE"
    assert connection.scalar(select(InspectionResults.result))["transaction_id"] == 123


def test_type_migration_preserves_legacy_product_assignments(connection):
    with Operations.context(MigrationContext.configure(connection)):
        types_migration.downgrade()
        connection.execute(text("INSERT INTO wms.inspection_profiles (id,name) VALUES ('LEGACY','Legacy checks')"))
        connection.execute(text("UPDATE wms.products SET inbound_inspection_profile_id='LEGACY', return_inspection_profile_id='LEGACY'"))
        types_migration.upgrade()
    assert connection.execute(text("SELECT inspection_type_id, inspection_profile_id FROM wms.product_inspection_profiles ORDER BY inspection_type_id")).all() == [('INBOUND','LEGACY'),('RETURN','LEGACY')]
    assert connection.scalar(text("SELECT default_inspection_profile_id FROM wms.inspection_types WHERE id='QC'")) is None
