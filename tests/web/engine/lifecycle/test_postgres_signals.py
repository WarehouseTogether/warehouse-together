"""Opt-in integration checks using a fresh disposable schema per test.

Run with LIFECYCLE_POSTGRES_TESTS=1 PYTHONPATH=Web:. python3 -m pytest
tests/web/engine/lifecycle/test_postgres_signals.py. No business tables are used.
"""
import os
from datetime import datetime, timezone
from uuid import uuid4
from unittest.mock import patch

import pytest
from sqlalchemy.schema import CreateTable

from tests.web.engine.test_stock_regressions_postgres import queue_row, stock_db

pytestmark = pytest.mark.skipif(os.environ.get("LIFECYCLE_POSTGRES_TESTS") != "1", reason="requires disposable PostgreSQL")


@pytest.fixture
def fixture(stock_db):
    from Web.models import AllocationQueue, Orders, Orderlines, TaskHeader, Waves, WaveOrderlines, OrderlineQuantityAdjustments

    session = stock_db
    with session.get_bind().begin() as connection:
        for model in (Waves,):  # stock_db creates OrderlineQuantityAdjustments
            connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
    tag = "lifecycle-test-" + uuid4().hex
    orders = [Orders(id=f"{tag}-{i}", client_id="CLIENT", status="NEW") for i in range(3)]
    wave = Waves(name=tag, status="CREATED", wave_strategy_id="TEST")
    session.add_all([*orders, wave])
    session.flush()
    lines = [Orderlines(id=f"{tag}-line-{i}", order_id=orders[i].id, product_id="SKU", owner_id="OWNER", ordered_quantity=5, fulfilment_quantity=5) for i in range(2)]
    session.add_all(lines)
    session.flush()
    session.add_all(WaveOrderlines(wave_id=wave.id, orderline_id=line.id, quantity=5) for line in lines)
    session.flush()
    try:
        yield session, orders, lines, wave
    finally:
        session.rollback()
        session.remove()


def assert_parity(orders):
    from Web.engine.lifecycle.signals import compute_order_signals_many, compute_signals_for_orderlines, _orderline_ids_for_orders
    new = compute_order_signals_many([o.id for o in orders])
    for order in orders:
        old = compute_signals_for_orderlines(_orderline_ids_for_orders([order.id]), cancelled=order.cancelled_at is not None, in_released_wave=False)
        assert new[order.id] == old
    return new


def test_empty_short_shared_tasks_and_shipments(fixture):
    from Web.models import TaskHeader, TaskDetail, OutboundShipments, OutboundShipmentLines
    session, orders, lines, wave = fixture
    assert_parity(orders)
    # A shared header exercises terminal detection without summing distinct
    # header counts across orders. A cancelled header is historical, not coverage.
    header = TaskHeader(task_type="MULTI_PICK", status="IN_PROGRESS")
    cancelled = TaskHeader(task_type="PICK", status="CANCELLED")
    session.add_all([header, cancelled])
    session.flush()
    details = [TaskDetail(task_header_id=header.id, sequence=i, orderline_id=line.id, status="COMPLETE", actual_quantity=5) for i, line in enumerate(lines)]
    session.add_all([*details, TaskDetail(task_header_id=cancelled.id, sequence=0, orderline_id=lines[0].id, status="CANCELLED")])
    session.flush()
    assert_parity(orders)
    lines[0].fulfilment_quantity = 0
    details[0].actual_quantity = 0
    details[0].status = "SHORT"
    header.status = "COMPLETE"
    header.completed_at = datetime.now(timezone.utc)
    shipment = OutboundShipments(id=uuid4().hex, reference=uuid4().hex, status="OPEN")
    session.add(shipment)
    session.flush()
    shipped_line = OutboundShipmentLines(id=uuid4().hex, outbound_shipment_id=shipment.id, allocation_id=-int(uuid4().int % 10**12), orderline_id=lines[1].id, quantity=5, status="OPEN", owner_id_snapshot=lines[1].owner_id)
    session.add(shipped_line)
    session.flush()
    result = assert_parity(orders)
    assert result[orders[0].id]["all_orderlines_picked"]
    assert result[orders[0].id]["all_orderlines_shipped"]
    assert result[orders[1].id]["any_shipment_open"]
    shipped_line.status = "SHIPPED"
    shipment.status = "SHIPPED"
    session.flush()
    assert assert_parity(orders)[orders[1].id]["all_orderlines_shipped"]


def test_changed_orders_refresh_wave_once_and_repeat_skips(fixture):
    from Web.engine.lifecycle import service, config
    from Web.models import TaskHeader, TaskDetail
    session, orders, lines, wave = fixture
    wave.released_at = datetime.now(timezone.utc)
    header = TaskHeader(task_type="PICK", status="IN_PROGRESS", wave_id=wave.id)
    session.add(header)
    session.flush()
    session.add_all([TaskDetail(task_header_id=header.id, sequence=i, orderline_id=line.id, status="IN_PROGRESS") for i, line in enumerate(lines)])
    session.flush()
    with patch.object(service, "recompute_wave_status", wraps=service.recompute_wave_status) as refresh:
        result = service._refresh_orders_and_waves([o.id for o in orders], config=config.DEFAULT_LIFECYCLE_CONFIG)
        assert wave.status == "PICKING"
        assert result["orders"][orders[0].id] == "PICKING"
        assert refresh.call_count == 1
        service._refresh_orders_and_waves([o.id for o in orders], config=config.DEFAULT_LIFECYCLE_CONFIG)
        assert refresh.call_count == 2


def test_release_readiness_requires_real_allocations_and_coverage(fixture):
    from Web.engine.lifecycle.signals import compute_wave_readiness
    from Web.models import Inventory, Allocations, TaskHeader, TaskDetail
    session, orders, lines, wave = fixture
    inventory = session.query(Inventory).first()
    assert not compute_wave_readiness(wave)["all_orderlines_allocated"]
    session.add_all([Allocations(inventory_id=inventory.id, orderline_id=line.id, wave_assignment_id=line.wave_assignments[0].id, allocation_queue_id=queue_row(session, line.id, wave_assignment_id=line.wave_assignments[0].id), quantity=5, status="ALLOCATED") for line in lines])
    header = TaskHeader(task_type="PICK", status="PLANNED", wave_id=wave.id)
    session.add(header)
    session.flush()
    session.add_all([TaskDetail(task_header_id=header.id, sequence=i, orderline_id=line.id, wave_assignment_id=line.wave_assignments[0].id, allocation_id=line.allocations[0].id, planned_quantity=5, status="PLANNED") for i, line in enumerate(lines)])
    session.flush()
    assert_parity(orders)
    ready = compute_wave_readiness(wave)
    assert ready["all_orderlines_allocated"]
    assert ready["all_orderlines_have_pick_task"]
    header.status = "CANCELLED"
    session.flush()
    assert not compute_wave_readiness(wave)["all_orderlines_have_pick_task"]


def test_prerelease_task_coverage_refreshes_without_order_status_change(fixture):
    from Web.engine.lifecycle import service
    from Web.models import Inventory, Allocations, TaskHeader, TaskDetail, WaveOrderlines
    session, orders, lines, wave = fixture
    inventory = session.query(Inventory).first()
    session.add_all([Allocations(inventory_id=inventory.id, orderline_id=line.id, wave_assignment_id=line.wave_assignments[0].id, allocation_queue_id=queue_row(session, line.id, wave_assignment_id=line.wave_assignments[0].id), quantity=5, status="ALLOCATED") for line in lines])
    session.flush()
    service.recompute_for_orders([o.id for o in orders[:2]])
    assert wave.status == "ALLOCATED"
    header = TaskHeader(task_type="PICK", status="PLANNED", wave_id=wave.id)
    session.add(header)
    session.flush()
    session.add_all([TaskDetail(task_header_id=header.id, sequence=i, orderline_id=line.id, wave_assignment_id=line.wave_assignments[0].id, allocation_id=line.allocations[0].id, planned_quantity=5, status="PLANNED") for i, line in enumerate(lines)])
    session.flush()
    service.recompute_for_tasks([header.id])
    assert all(o.status == "ALLOCATED" for o in orders[:2])
    assert wave.status == "READY"
    header.status = "CANCELLED"
    session.flush()
    service.recompute_for_tasks([header.id])
    assert wave.status == "ALLOCATED"


def test_release_and_cancel_refresh_order_membership(fixture):
    from Web.engine.lifecycle import service
    from Web.models import Inventory, Allocations
    session, orders, lines, wave = fixture
    inventory = session.query(Inventory).first()
    session.add_all([Allocations(inventory_id=inventory.id, orderline_id=line.id, wave_assignment_id=line.wave_assignments[0].id, allocation_queue_id=queue_row(session, line.id, wave_assignment_id=line.wave_assignments[0].id), quantity=5, status="ALLOCATED") for line in lines])
    session.flush()
    service.mark_wave_released(wave.id)
    assert orders[0].status == "RELEASED"
    service.mark_wave_cancelled(wave.id)
    assert orders[0].status == "ALLOCATED"
    assert wave.status == "CANCELLED"


def test_batched_order_computation_uses_one_statement(fixture):
    from sqlalchemy import event
    from Web.engine.lifecycle.signals import compute_order_signals_many
    session, orders, lines, wave = fixture
    statements = []
    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)
    engine = session.get_bind()
    event.listen(engine, "before_cursor_execute", record)
    try:
        compute_order_signals_many([o.id for o in orders])
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert len(statements) == 1


def test_reconcile_active_honours_terminal_records_and_paginates(fixture):
    from Web.engine.lifecycle.service import reconcile_active

    session, orders, _, wave = fixture
    orders[0].status = "SHIPPED"
    orders[1].cancelled_at = datetime.now(timezone.utc)
    wave.status = "COMPLETE"
    session.commit()
    result = reconcile_active(batch_size=1)
    assert result == {"orders_checked": 3, "waves_checked": 0}
    assert orders[0].status == "SHIPPED"
    assert orders[1].status == "CANCELLED"
    assert wave.status == "COMPLETE"
    assert reconcile_active(batch_size=1)["orders_checked"] == 2
