"""Independent historical-ownership and partial-pick migration regressions."""
import importlib.util
import os
from pathlib import Path

import pytest
from sqlalchemy import text

from Web import models as m
from tests.web.engine.tasks.test_task_execution_postgres import queue_row, task_db


pytestmark = pytest.mark.skipif(
    os.environ.get("TASK_POSTGRES_TESTS") != "1", reason="requires isolated PostgreSQL schema"
)
spec = importlib.util.spec_from_file_location(
    "quantity_assignment_migration",
    Path(__file__).resolve().parents[2] / "Web/alembic/versions/20261018_120001_quantity_wave_assignments.py",
)
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


@pytest.mark.parametrize("detail_status", ["PARTIAL", "SHORT"])
@pytest.mark.parametrize("picked_quantity", [4, 9])
@pytest.mark.parametrize("detail_points_at_picked", [False, True])
def test_migration_marks_picked_stock_without_marking_its_source_remainder(
    task_db, detail_status, picked_quantity, detail_points_at_picked,
):
    session = task_db
    session.add_all([m.Containers(id="SOURCE-TOTE"), m.Containers(id="PICKED-TOTE")])
    session.get(m.Inventory, 100).container_id = "SOURCE-TOTE"
    session.add(m.Inventory(id=200, product_id="SKU", owner_id="OWNER", quantity=picked_quantity,
                            location_id="DEST", container_id="PICKED-TOTE"))
    source = m.Allocations(inventory_id=100, orderline_id="OL", allocation_queue_id=queue_row(session, "OL"), quantity=10-picked_quantity, status="ALLOCATED")
    picked = m.Allocations(inventory_id=200, orderline_id="OL", allocation_queue_id=queue_row(session, "OL"), quantity=picked_quantity, status="ALLOCATED")
    header = m.TaskHeader(task_type="PICK", status="ASSIGNED", container_id="PICKED-TOTE")
    session.add_all([source, picked, header])
    session.flush()
    session.add(m.TaskDetail(task_header_id=header.id, sequence=1, product_id="SKU", orderline_id="OL",
        planned_quantity=10, actual_quantity=picked_quantity, status=detail_status,
        allocation_id=picked.id if detail_points_at_picked else source.id,
        from_location_id="SOURCE", from_container_id="SOURCE-TOTE",
        to_location_id="DEST", to_container_id="PICKED-TOTE"))
    session.flush()
    migration._mark_picked_allocations(session.connection())
    session.expire_all()
    assert session.get(m.Allocations, source.id).picked_at is None
    assert session.get(m.Allocations, picked.id).picked_at is not None


@pytest.fixture
def old_membership_db(task_db):
    session = task_db
    session.execute(text("CREATE TABLE wms.wave_orders (order_id text, wave_id bigint)"))
    session.add(m.Waves(id=1, name="Old wave", wave_strategy_id="TEST", status="CANCELLED"))
    session.execute(text("INSERT INTO wms.wave_orders VALUES ('ORDER', 1)"))
    session.flush()
    return session


def test_cancelled_empty_membership_does_not_strand_customer_balance(old_membership_db):
    assert migration._existing_assignments(old_membership_db.connection()) == [
        {"wave_id": 1, "orderline_id": "OL", "quantity": 0},
    ]


@pytest.mark.parametrize("work", ["allocation", "picked", "shipment"])
def test_cancelled_membership_with_work_requires_explicit_resolution(old_membership_db, work):
    session = old_membership_db
    if work == "allocation":
        session.add(m.Allocations(inventory_id=100, orderline_id="OL", allocation_queue_id=queue_row(session, "OL"), quantity=4, status="ALLOCATED"))
    elif work == "shipment":
        session.add(m.OutboundShipmentLines(id="SHIPPED", outbound_shipment_id="SHIPMENT", allocation_id=999,
                                            orderline_id="OL", owner_id_snapshot="OWNER", quantity=4, status="SHIPPED"))
    else:
        header = m.TaskHeader(task_type="PICK", status="ASSIGNED")
        session.add(header)
        session.flush()
        session.add(m.TaskDetail(task_header_id=header.id, sequence=1, product_id="SKU", orderline_id="OL",
                                actual_quantity=4, planned_quantity=10, status="PARTIAL"))
    session.flush()
    with pytest.raises(RuntimeError, match="Cancelled wave 1 has unresolved fulfilment history for OL"):
        migration._existing_assignments(session.connection())


def test_overlapping_memberships_do_not_duplicate_line_target(old_membership_db):
    session = old_membership_db
    session.get(m.Waves, 1).status = "COMPLETE"
    session.add(m.Waves(id=2, name="Active wave", wave_strategy_id="TEST", status="RELEASED"))
    session.execute(text("INSERT INTO wms.wave_orders VALUES ('ORDER', 2)"))
    header = m.TaskHeader(task_type="PICK", status="ASSIGNED", reference="WAVE_2_TOTE")
    session.add(header)
    session.flush()
    session.add(m.TaskDetail(task_header_id=header.id, sequence=1, product_id="SKU", orderline_id="OL",
                            actual_quantity=0, planned_quantity=10, status="PLANNED"))
    session.flush()
    assert migration._existing_assignments(session.connection()) == [
        {"wave_id": 2, "orderline_id": "OL", "quantity": 10},
    ]


committed_spec = importlib.util.spec_from_file_location(
    "committed_allocation_migration",
    Path(__file__).resolve().parents[2] / "Web/alembic/versions/20261113_120001_add_committed_allocation_status.py",
)
committed_migration = importlib.util.module_from_spec(committed_spec)
committed_spec.loader.exec_module(committed_migration)


def test_committed_backfill_marks_picked_and_packed_stock_only(task_db):
    session = task_db
    session.add_all([
        m.Containers(id="CARTON", packing_close={"closed_at": "2026-11-01"}),
        m.Containers(id="INNER", parent_container_id="CARTON"),
        m.Containers(id="TOTE"),
    ])
    session.add_all([
        m.Inventory(id=200, product_id="SKU", owner_id="OWNER", quantity=1, location_id="DEST", container_id="INNER"),
        m.Inventory(id=201, product_id="SKU", owner_id="OWNER", quantity=1, location_id="DEST", container_id="TOTE"),
    ])
    session.flush()
    rows = {
        "unpicked": m.Allocations(inventory_id=100, orderline_id="OL", allocation_queue_id=queue_row(session, "OL"), quantity=1, status="ALLOCATED"),
        "picked": m.Allocations(inventory_id=201, orderline_id="OL", allocation_queue_id=queue_row(session, "OL"), quantity=1, status="ALLOCATED", picked_at=m.utc_now()),
        "packed": m.Allocations(inventory_id=200, orderline_id="OL", allocation_queue_id=queue_row(session, "OL"), quantity=1, status="ALLOCATED"),
        "hold": m.Allocations(inventory_id=100, quantity=1, status="ALLOCATED", allocation_type="SHORT_HOLD"),
        "released": m.Allocations(inventory_id=201, orderline_id="OL", allocation_queue_id=queue_row(session, "OL"), quantity=1, status="RELEASED", picked_at=m.utc_now()),
    }
    session.add_all(rows.values())
    session.flush()
    committed_migration._mark_committed(session.connection())
    session.expire_all()
    assert {name: session.get(m.Allocations, row.id).status for name, row in rows.items()} == {
        "unpicked": "ALLOCATED", "picked": "COMMITTED", "packed": "COMMITTED", "hold": "ALLOCATED", "released": "RELEASED",
    }
