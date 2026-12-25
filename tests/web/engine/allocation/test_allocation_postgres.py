"""Allocation regressions using isolated tables and real PostgreSQL row locks.

Run with ALLOCATION_POSTGRES_TESTS=1. Uses configured database credentials (or
ALLOCATION_POSTGRES_TEST_URL) and creates/drops only a unique test schema.
"""
import importlib
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, func
from sqlalchemy.orm import scoped_session, sessionmaker
from sqlalchemy.schema import CreateSchema, CreateTable, DropSchema

from Web.database import db
from Web.models import (
    ConditionCode, AllocationQueue, Allocations, Inventory, LocationLocks, Locations,
    LocationTypes, Orderlines, Orders, OutboundShipmentLines, QueueStatus, WaveOrderlines, Waves, AllocationTemplates,
    GlobalSettings,
)

allocator = importlib.import_module("Web.engine.allocation.allocate_orders")
service = importlib.import_module("Web.engine.allocation.allocation_service")
pytestmark = pytest.mark.skipif(
    os.environ.get("ALLOCATION_POSTGRES_TESTS") != "1",
    reason="requires PostgreSQL and permission to create an isolated test schema",
)


@pytest.fixture
def allocation_db(monkeypatch):
    from Web.config import SQLALCHEMY_DATABASE_URI
    from Web.engine.inventory import service as inventory_service

    schema = "allocation_test_" + uuid4().hex
    engine = create_engine(os.environ.get("ALLOCATION_POSTGRES_TEST_URL", SQLALCHEMY_DATABASE_URI))
    bind = engine.execution_options(schema_translate_map={"wms": schema, "engine": schema})
    models = [ConditionCode, Orders, Orderlines, Inventory, Locations, LocationTypes, LocationLocks,
              Allocations, AllocationQueue, OutboundShipmentLines, WaveOrderlines, Waves, AllocationTemplates, GlobalSettings]
    sessions = None
    try:
        with bind.begin() as connection:
            connection.execute(CreateSchema(schema))
            # Unrelated business tables are intentionally absent. These tests
            # exercise the real mapped columns and locks without touching WMS data.
            for model in models:
                connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
        sessions = scoped_session(sessionmaker(bind=bind))
        monkeypatch.setattr(db, "session", sessions)
        monkeypatch.setattr(inventory_service, "get_inventory_adjustment_suspense_location", lambda _session: None)
        sessions.add_all([
            ConditionCode(code="GOOD", description="Good stock", allocatable=True),
            ConditionCode(code="DAMAGED", description="Damaged stock", allocatable=False),
            LocationTypes(id="PICK", pick_from=True, replenish_from=True),
            Locations(id="BIN", location_type_id="PICK"),
            Inventory(id=1, product_id="SKU", owner_id="OWNER", location_id="BIN", quantity=10),
        ])
        sessions.commit()
        yield sessions
    finally:
        if sessions is not None:
            sessions.remove()
        with engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True, if_exists=True))
        engine.dispose()


def queue_row(session, orderline_id, product_id="SKU", owner_id="OWNER", *, wave_assignment_id=None,
              allocation_type="PICK", to_location_id=None):
    """A closed queue row for allocations seeded directly (ck_allocations_queue_link)."""
    row = AllocationQueue(orderline_id=orderline_id, product_id=product_id, owner_id=owner_id, requested_quantity=0,
                          allocation_type=allocation_type, status=QueueStatus.COMPLETED,
                          wave_assignment_id=wave_assignment_id, to_location_id=to_location_id)
    session.add(row)
    session.flush()
    return row.id


def add_order(session, order_id="ORDER", *, quantity=10, cancelled_at=None, status="NEW", queue=True):
    order = Orders(id=order_id, client_id="CLIENT", status=status, cancelled_at=cancelled_at)
    line = Orderlines(id=order_id + "-LINE", order_id=order_id, product_id="SKU", owner_id="OWNER",
                     ordered_quantity=quantity, fulfilment_quantity=quantity)
    session.add_all([order, line])
    entry = None
    if queue:
        entry = AllocationQueue(orderline_id=line.id, product_id="SKU", owner_id="OWNER",
                                requested_quantity=quantity, allocation_type="PICK", status=QueueStatus.PROCESSING)
        session.add(entry)
    session.commit()
    return order, line, entry


def add_shipment_line(session, orderline_id, quantity, status="SHIPPED", allocation_id=99):
    session.add(OutboundShipmentLines(id=uuid4().hex, outbound_shipment_id="SHIPMENT",
        allocation_id=allocation_id, orderline_id=orderline_id, owner_id_snapshot="OWNER",
        quantity=quantity, status=status))
    session.commit()


@pytest.mark.parametrize("cancelled_at,status", [
    (datetime.now(timezone.utc), "NEW"), (None, "CANCELLED"),
])
def test_cancelled_order_rejected_by_worker_and_queue_service(allocation_db, cancelled_at, status):
    session = allocation_db
    order, line, row = add_order(session, cancelled_at=cancelled_at, status=status)
    success, message = allocator._allocate_to_orderline(row, line)
    assert not success
    assert "Cancelled" in message
    assert session.query(Allocations).count() == 0
    with pytest.raises(ValueError, match="Cancelled order"):
        service.AllocationService.queue_order_for_allocation(order.id)
    assert session.query(AllocationQueue).count() == 1
    session.rollback()


def test_partial_shipment_only_reserves_uncovered_demand(allocation_db):
    session = allocation_db
    _, line, row = add_order(session)
    add_shipment_line(session, line.id, 4)
    # Cancelled shipment lines and released allocations are historical, not demand coverage.
    add_shipment_line(session, line.id, 7, status="CANCELLED", allocation_id=100)
    session.add_all([
        Allocations(inventory_id=1, orderline_id=line.id, quantity=2, status="ALLOCATED",
                    allocation_queue_id=queue_row(session, line.id)),
        Allocations(inventory_id=1, orderline_id=line.id, quantity=8, status="RELEASED",
                    allocation_queue_id=queue_row(session, line.id)),
    ])
    session.commit()
    assert allocator._allocate_to_orderline(row, line)[0]
    session.commit()
    active = session.query(func.sum(Allocations.quantity)).filter_by(orderline_id=line.id, status="ALLOCATED").scalar()
    assert active == 6
    assert session.query(Allocations).filter_by(allocation_queue_id=row.id).one().quantity == 4
    # Repeating allocation does not reserve the four shipped units again.
    assert allocator._allocate_to_orderline(row, line)[0]
    assert session.query(Allocations).filter_by(allocation_queue_id=row.id).count() == 1
    session.rollback()


def test_queue_service_requests_only_unshipped_demand(allocation_db):
    session = allocation_db
    order, line, _ = add_order(session, queue=False)
    add_shipment_line(session, line.id, 4)
    service.AllocationService.queue_order_for_allocation(order.id)
    assert session.query(AllocationQueue).one().requested_quantity == 6


def test_fully_shipped_line_does_not_reserve_or_queue_stock(allocation_db):
    session = allocation_db
    order, line, row = add_order(session)
    add_shipment_line(session, line.id, 10)
    assert allocator._allocate_to_orderline(row, line)[0]
    assert session.query(Allocations).count() == 0
    session.delete(row)
    session.commit()
    assert service.AllocationService.queue_order_for_allocation(order.id)["orderlines_queued"] == 0


def test_concurrent_workers_cannot_reserve_the_same_unit(allocation_db, monkeypatch):
    sessions = allocation_db
    sessions.get(Inventory, 1).quantity = 1
    _, _, first = add_order(sessions, "FIRST", quantity=1)
    _, _, second = add_order(sessions, "SECOND", quantity=1)
    queue_ids = [first.id, second.id]
    sessions.remove()
    barrier = Barrier(2)
    search = allocator._get_stock_by_lt_flag

    def simultaneous_search(*args, **kwargs):
        stock = search(*args, **kwargs)
        assert len(stock) == 1 and stock[0].available_quantity == 1
        barrier.wait(timeout=10)
        return stock

    monkeypatch.setattr(allocator, "_get_stock_by_lt_flag", simultaneous_search)

    def worker(queue_id):
        try:
            row = sessions.get(AllocationQueue, queue_id)
            success, _ = allocator._allocate_to_orderline(row, row.orderline)
            sessions.commit()
            return success
        finally:
            sessions.remove()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(worker, queue_ids))
    assert sorted(results) == [False, True]
    assert sessions.query(func.sum(Allocations.quantity)).filter_by(inventory_id=1, status="ALLOCATED").scalar() == 1


def add_assignments(session, line, quantities=(4, 6)):
    assignments = []
    for index, quantity in enumerate(quantities, 1):
        wave = Waves(id=index, name=f'WAVE-{index}', wave_strategy_id='TEST')
        assignment = WaveOrderlines(id=index, wave_id=index, orderline_id=line.id,
                                   quantity=quantity)
        session.add_all([wave, assignment])
        assignments.append(assignment)
    session.commit()
    return assignments


def test_parallel_assignments_queue_and_allocate_only_their_own_quantity(allocation_db):
    from Web.engine.allocation.requests import queue_orders
    session = allocation_db
    _, line, _ = add_order(session, queue=False)
    add_assignments(session, line)
    result = queue_orders(['ORDER'])
    session.commit()
    assert result['newly_queued'] == 2
    rows = session.query(AllocationQueue).order_by(AllocationQueue.wave_assignment_id).all()
    assert [(row.wave_assignment_id, row.requested_quantity) for row in rows] == [(1, 4), (2, 6)]
    assert allocator._allocate_to_orderline(rows[1], line)[0]
    session.commit()
    assert allocator._allocate_to_orderline(rows[0], line)[0]
    session.commit()
    assert [(assignment_id, quantity) for assignment_id, quantity in session.query(
        Allocations.wave_assignment_id, func.sum(Allocations.quantity),
    ).group_by(Allocations.wave_assignment_id).order_by(Allocations.wave_assignment_id)] == [(1, 4), (2, 6)]
    assert queue_orders(['ORDER'])['newly_queued'] == 0
    session.rollback()


def test_explicit_assignment_queue_does_not_take_unassigned_balance(allocation_db):
    from Web.engine.allocation.requests import queue_orders
    session = allocation_db
    _, line, _ = add_order(session, queue=False)
    add_assignments(session, line, quantities=(4,))
    result = queue_orders(['ORDER'], assignment_ids=[1])
    session.commit()
    assert result['newly_queued'] == 1
    row = session.query(AllocationQueue).one()
    assert row.wave_assignment_id == 1
    assert row.requested_quantity == 4
    assert allocator._allocate_to_orderline(row, line)[0]
    session.commit()
    assert session.query(Allocations).one().quantity == 4
    # A later generic preallocation can reserve the six genuinely unassigned units.
    result = queue_orders(['ORDER'])
    session.commit()
    assert result['newly_queued'] == 1
    row = session.query(AllocationQueue).filter(AllocationQueue.wave_assignment_id.is_(None)).one()
    assert row.requested_quantity == 6


def test_stale_assignment_request_cannot_allocate_deferred_balance(allocation_db):
    from Web.engine.allocation.requests import queue_orders
    session = allocation_db
    _, line, _ = add_order(session, queue=False)
    assignment = add_assignments(session, line, quantities=(10,))[0]
    queue_orders(['ORDER'], assignment_ids=[assignment.id])
    session.commit()
    assignment.quantity -= 6
    session.commit()
    row = session.query(AllocationQueue).one()
    assert row.requested_quantity == 10
    assert allocator._allocate_to_orderline(row, line)[0]
    session.commit()
    assert row.requested_quantity == 4
    assert session.query(Allocations).one().quantity == 4


def test_assignment_worker_subtracts_own_shipped_and_picked_stock(allocation_db):
    from Web.engine.allocation.requests import queue_orders
    session = allocation_db
    _, line, _ = add_order(session, queue=False)
    add_assignments(session, line, quantities=(6, 4))
    history = queue_row(session, line.id, wave_assignment_id=1)  # closed request behind the picked units
    session.add(Allocations(inventory_id=1, orderline_id=line.id, wave_assignment_id=1,
                            allocation_queue_id=history,
                            quantity=2, status='COMMITTED'))
    session.add(OutboundShipmentLines(id='SHIP-1', outbound_shipment_id='SHIPMENT',
        allocation_id=999, orderline_id=line.id, wave_assignment_id=1,
        owner_id_snapshot='OWNER', quantity=2, status='SHIPPED'))
    session.commit()
    queue_orders(['ORDER'])
    session.commit()
    rows = (session.query(AllocationQueue).filter(AllocationQueue.id != history)
            .order_by(AllocationQueue.wave_assignment_id).all())
    assert [(row.wave_assignment_id, row.requested_quantity) for row in rows] == [(1, 2), (2, 4)]
    for row in rows:
        assert allocator._allocate_to_orderline(row, line)[0]
    session.commit()
    assert session.query(func.sum(Allocations.quantity)).filter_by(wave_assignment_id=1).scalar() == 4
    assert session.query(func.sum(Allocations.quantity)).filter_by(wave_assignment_id=2).scalar() == 4
