"""Shipment-aware queue discovery and page calculations on isolated PostgreSQL tables."""
import json
import os
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.schema import CreateTable

from Scheduler.tasks.allocation_queue_manager_task import allocation_queue_manager
from Web.models import Allocations, AllocationQueue, Orderlines, Products, Waves, WaveOrderlines, TaskHeader, TaskDetail, AllocationTemplates, ReplenishmentTriggerLevels
from Web.engine.orders.demand import install_demand_view
from tests.web.engine.allocation.test_allocation_postgres import (
    allocation_db, add_order, add_shipment_line, queue_row,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("ALLOCATION_POSTGRES_TESTS") != "1",
    reason="requires isolated PostgreSQL test schema",
)
PAGE_ROOT = Path(__file__).resolve().parents[2] / "Web/page_system/catalog/pages/allocation"


class ManagerConfig:
    def get(self, name, default=None, **_kwargs):
        return {
            "wave_statuses_to_queue": "",
            "order_statuses_to_queue": "NEW",
            "allocation_template_id": 1,
        }.get(name, default)


@pytest.fixture
def demand_db(allocation_db):
    with allocation_db.bind.begin() as connection:
        for model in (Products, TaskHeader, TaskDetail, ReplenishmentTriggerLevels):
            connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
        install_demand_view(connection)
    allocation_db.add(Products(id="SKU", client_id="CLIENT", description="Test product"))
    allocation_db.add(AllocationTemplates(id=1, code="TEST", description="Test", is_active=True))
    allocation_db.commit()
    return allocation_db


@pytest.mark.parametrize("reserved,shipped,remaining,status", [
    (4, 4, 0, "Fully Allocated"),
    (2, 4, 2, "Partially Allocated"),
    (0, 8, 0, "Shipped"),
    (0, 4, 4, "Not Allocated"),
])
def test_queue_and_pages_agree_on_uncovered_demand(demand_db, reserved, shipped, remaining, status):
    session = demand_db
    _, line, _ = add_order(session, quantity=8, queue=False)
    history = queue_row(session, line.id)  # closed request behind the seeded allocations
    # Multiple rows on both sides must not multiply either aggregate.
    if reserved:
        for _ in range(2):
            session.add(Allocations(inventory_id=1, orderline_id=line.id,
                                    allocation_queue_id=history,
                                    quantity=reserved // 2, status="ALLOCATED"))
    session.add(Allocations(inventory_id=1, orderline_id=line.id, quantity=20, status="RELEASED",
                            allocation_queue_id=history))
    for index in range(2):
        add_shipment_line(session, line.id, shipped // 2, allocation_id=99 + index)
    add_shipment_line(session, line.id, 20, status="CANCELLED", allocation_id=101)
    session.commit()

    from Web.engine.allocation.allocate_orders import remaining_orderline_quantity
    assert remaining_orderline_quantity(line) == remaining

    result = allocation_queue_manager(ManagerConfig())
    assert result["newly_queued"] == int(remaining > 0)
    entries = session.query(AllocationQueue).filter(AllocationQueue.id != history).all()
    assert [entry.requested_quantity for entry in entries] == ([remaining] if remaining else [])
    assert allocation_queue_manager(ManagerConfig())["newly_queued"] == 0


    # Raw page SQL uses unqualified tables, so point it at the fixture schema.
    schema = session.bind.get_execution_options()["schema_translate_map"]["wms"]
    session.execute(text(f'SET LOCAL search_path TO "{schema}"'))
    for page, parameter in (("orderline_allocation_status", "Order_ID"),
                            ("frm_allocation_diagnosis", "orderline_id")):
        config = json.loads((PAGE_ROOT / f"{page}.json").read_text())
        sql = config.get("load_sql") or config["elements"]["table"]["sql"]
        sql = sql.replace('wms.orderline_demand', f'"{schema}".orderline_demand')
        row = session.execute(text(sql), {parameter: "ORDER" if parameter == "Order_ID" else line.id}).mappings().one()
        assert row["allocated_quantity"] == reserved
        assert row["shipped_quantity"] == shipped
        assert row["remaining_quantity"] == remaining
        assert row["allocation_status"] == status



def test_scheduler_routes_each_assignment_without_queuing_its_sibling(demand_db):
    session = demand_db
    _, line, _ = add_order(session, quantity=10, queue=False)
    session.add_all([
        Waves(id=1, name="A", wave_strategy_id="STRATEGY-A", status="CREATED", priority=7),
        Waves(id=2, name="B", wave_strategy_id="STRATEGY-B", status="RELEASED", priority=18),
        WaveOrderlines(id=1, wave_id=1, orderline_id=line.id, quantity=4),
        WaveOrderlines(id=2, wave_id=2, orderline_id=line.id, quantity=6),
    ])
    session.commit()

    class WaveConfig:
        def __init__(self, strategy):
            self.strategy = strategy

        def get(self, name, default=None, **_kwargs):
            return {"wave_statuses_to_queue": "", "wave_strategy_ids": self.strategy,
                    "allocation_template_id": 1}.get(name, default)

    result = allocation_queue_manager(WaveConfig("STRATEGY-B"))
    assert result["newly_queued"] == 1
    row = session.query(AllocationQueue).one()
    assert (row.wave_assignment_id, row.requested_quantity, row.priority) == (2, 6, 18)
    assert allocation_queue_manager(WaveConfig("STRATEGY-B"))["newly_queued"] == 0
    assert allocation_queue_manager(WaveConfig("STRATEGY-A"))["newly_queued"] == 1
    rows = session.query(AllocationQueue).order_by(AllocationQueue.wave_assignment_id).all()
    assert [(row.wave_assignment_id, row.requested_quantity, row.priority) for row in rows] == [(1, 4, 7), (2, 6, 18)]


def test_direct_order_scheduler_can_queue_assignments_and_unassigned_balance(demand_db):
    session = demand_db
    _, line, _ = add_order(session, quantity=10, queue=False)
    session.add_all([
        Waves(id=1, name="A", wave_strategy_id="TEST", status="RELEASED"),
        WaveOrderlines(id=1, wave_id=1, orderline_id=line.id, quantity=4),
    ])
    session.commit()
    assert allocation_queue_manager(ManagerConfig())["newly_queued"] == 2
    rows = session.query(AllocationQueue).all()
    assert {(row.wave_assignment_id, row.requested_quantity) for row in rows} == {(1, 4), (None, 6)}
    assert allocation_queue_manager(ManagerConfig())["newly_queued"] == 0


def test_dynamic_replenishment_uses_only_selected_wave_assignment_shortage(demand_db):
    from Web.engine.movement.generate_replenishments import _build_dynamic_demand_query
    session = demand_db
    _, line, _ = add_order(session, quantity=10, queue=False)
    session.add_all([
        Waves(id=1, name="A", wave_strategy_id="TEST", status="PICKING"),
        Waves(id=2, name="B", wave_strategy_id="TEST", status="CREATED"),
        WaveOrderlines(id=1, wave_id=1, orderline_id=line.id, quantity=4),
        WaveOrderlines(id=2, wave_id=2, orderline_id=line.id, quantity=6),
        Allocations(inventory_id=1, orderline_id=line.id, wave_assignment_id=1, quantity=1, status="ALLOCATED",
                    allocation_queue_id=queue_row(session, line.id, wave_assignment_id=1)),
    ])
    session.commit()
    rows = _build_dynamic_demand_query(order_statuses_to_consider="",
        only_consider_orders_in_waves=True, wave_statuses_to_consider="PICKING").all()
    assert [(row.product_id, row.owner_id, row.remaining_quantity) for row in rows] == [("SKU", "OWNER", 3)]
    rows = _build_dynamic_demand_query(order_statuses_to_consider="",
        only_consider_orders_in_waves=True, wave_statuses_to_consider="CREATED").all()
    assert [row.remaining_quantity for row in rows] == [6]
