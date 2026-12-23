"""Unpick returns committed stock to a location, in disposable schemas.

Run with STOCK_POSTGRES_TESTS=1; optionally set STOCK_POSTGRES_TEST_URL.
"""
import os

import pytest
from flask import Flask
from flask_smorest import Api
from sqlalchemy.schema import CreateTable

from Web.engine.inventory.unpick import list_committed_stock, unpick_allocation
from Web.engine.lifecycle.signals import compute_order_signals_many
from Web.models import (
    AllocationQueue, Allocations, APIRequest, Containers, Inventory, LocationLocks, Locations, Orderlines,
    OrderlineQuantityAdjustments, Orders, OutboundShipmentLines, QueueStatus, TaskDetail, TaskHeader, WaveOrderlines,
    Waves, utc_now,
)
from tests.web.engine.test_stock_regressions_postgres import queue_row, stock_db  # noqa: F401

pytestmark = pytest.mark.skipif(os.environ.get("STOCK_POSTGRES_TESTS") != "1", reason="isolated PostgreSQL tests")


@pytest.fixture
def picked(stock_db):
    """All 10 units of the order line picked into TOTE; returns (session, allocation id, detail id)."""
    from Web.models import Journeys

    with stock_db.get_bind().begin() as connection:
        for model in (Waves, APIRequest, Journeys):
            connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
    row = stock_db.query(Inventory).filter_by(container_id="TOTE").one()
    allocation = Allocations(inventory_id=row.id, orderline_id="OL", quantity=10, status="COMMITTED",
                             allocation_queue_id=queue_row(stock_db, "OL"))
    header = TaskHeader(task_type="PICK", status="COMPLETE", completed_at=utc_now())
    stock_db.add_all([allocation, header])
    stock_db.flush()
    detail = TaskDetail(task_header_id=header.id, sequence=1, orderline_id="OL", product_id="SKU", status="COMPLETE",
                        planned_quantity=10, actual_quantity=10, allocation_id=allocation.id)
    stock_db.add(detail)
    stock_db.commit()
    assert compute_order_signals_many(["ORDER"])["ORDER"]["all_orderlines_picked"]
    return stock_db, allocation.id, detail.id


def stock_by_place(session):
    session.expire_all()
    return {(row.location_id, row.container_id): row.quantity for row in session.query(Inventory)}


def test_full_unpick_frees_the_stock_and_holds_the_line(picked):
    session, allocation_id, detail_id = picked
    result = unpick_allocation(allocation_id, 10, "DEST")
    assert stock_by_place(session) == {("DEST", None): 10}
    assert session.get(Allocations, allocation_id).status == "RELEASED"
    assert result["held_orderline_ids"] == ["OL"] and result["requeued_orderline_ids"] == []
    queue = session.query(AllocationQueue).one()
    assert (queue.status, queue.requested_quantity) == (QueueStatus.HELD, 10)
    # The order no longer counts as picked, and the task says why.
    assert session.get(TaskDetail, detail_id).actual_quantity == 0
    assert "Unpicked 10 x SKU to DEST (order ORDER, line OL)" in session.query(TaskHeader).one().notes
    assert not compute_order_signals_many(["ORDER"])["ORDER"]["all_orderlines_picked"]


def test_a_held_line_is_reported_held_when_asked_to_reallocate(picked):
    session, allocation_id, _ = picked
    unpick_allocation(allocation_id, 2, "DEST")
    result = unpick_allocation(allocation_id, 2, "DEST", demand_action="REALLOCATE")
    assert result["held_orderline_ids"] == ["OL"] and result["requeued_orderline_ids"] == []
    session.expire_all()
    queue = session.query(AllocationQueue).one()
    assert (queue.status, queue.requested_quantity) == (QueueStatus.HELD, 4)


def test_units_come_off_the_pick_for_their_own_wave(picked):
    session, allocation_id, detail_id = picked
    waves = [Waves(name=name, status="PICKED", wave_strategy_id="TEST", released_at=utc_now()) for name in "AB"]
    session.add_all(waves)
    session.flush()
    first, second = (WaveOrderlines(wave_id=wave.id, orderline_id="OL", quantity=5) for wave in waves)
    session.add_all([first, second])
    session.flush()
    allocation, detail = session.get(Allocations, allocation_id), session.get(TaskDetail, detail_id)
    allocation.quantity, allocation.wave_assignment_id = 5, first.id
    session.query(AllocationQueue).update({"wave_assignment_id": first.id})
    # A part-pack leaves the picked allocation with no task detail pointing at it.
    detail.allocation_id, detail.wave_assignment_id = None, first.id
    detail.planned_quantity = detail.actual_quantity = 5
    newer = TaskDetail(task_header_id=detail.task_header_id, sequence=2, orderline_id="OL", product_id="SKU",
                       status="COMPLETE", planned_quantity=5, actual_quantity=5, wave_assignment_id=second.id)
    session.add(newer)
    session.commit()
    newer_id = newer.id
    unpick_allocation(allocation_id, 3, "DEST")
    session.expire_all()
    assert session.get(TaskDetail, detail_id).actual_quantity == 2
    assert session.get(TaskDetail, newer_id).actual_quantity == 5


def test_part_unpick_leaves_the_rest_committed(picked):
    session, allocation_id, detail_id = picked
    unpick_allocation(allocation_id, 4, "DEST", demand_action="REALLOCATE")
    assert stock_by_place(session) == {("SOURCE", "TOTE"): 6, ("DEST", None): 4}
    allocation = session.get(Allocations, allocation_id)
    assert (allocation.status, allocation.quantity) == ("COMMITTED", 6)
    assert session.get(TaskDetail, detail_id).actual_quantity == 6
    queue = session.query(AllocationQueue).one()
    assert (queue.status, queue.requested_quantity) == (QueueStatus.UNPROCESSED, 4)


def test_cancel_lowers_the_order_and_queues_nothing(picked):
    session, allocation_id, _ = picked
    result = unpick_allocation(allocation_id, 4, "DEST", demand_action="CANCEL")
    session.expire_all()
    assert session.get(Orderlines, "OL").fulfilment_quantity == 6
    assert session.query(OrderlineQuantityAdjustments).one().new_fulfilment_quantity == 6
    assert result["accepted_shortages"][0]["fulfilment_quantity"] == 6
    assert session.query(AllocationQueue).one().status == QueueStatus.COMPLETED
    assert compute_order_signals_many(["ORDER"])["ORDER"]["all_orderlines_picked"]


@pytest.mark.parametrize("action,assigned", [("HOLD", 10), ("CANCEL", 6)])
def test_waved_stock_keeps_its_assignment_consistent(picked, action, assigned):
    session, allocation_id, _ = picked
    wave = Waves(name="W", status="PICKED", wave_strategy_id="TEST", released_at=utc_now())
    session.add(wave)
    session.flush()
    assignment = WaveOrderlines(wave_id=wave.id, orderline_id="OL", quantity=10)
    session.add(assignment)
    session.flush()
    for model in (Allocations, AllocationQueue, TaskDetail):
        session.query(model).update({"wave_assignment_id": assignment.id})
    session.commit()
    unpick_allocation(allocation_id, 4, "DEST", demand_action=action)
    session.expire_all()
    assert session.get(WaveOrderlines, assignment.id).quantity == assigned
    assert stock_by_place(session)[("DEST", None)] == 4


def test_unfinished_pick_keeps_only_its_remaining_work(picked):
    session, allocation_id, detail_id = picked
    # 4 of 10 picked: the detail follows the 6 still to pick.
    allocation = session.get(Allocations, allocation_id)
    allocation.quantity = 4
    rest = Allocations(inventory_id=allocation.inventory_id, orderline_id="OL", quantity=6, status="ALLOCATED",
                       allocation_queue_id=allocation.allocation_queue_id)
    session.add(rest)
    session.flush()
    detail = session.get(TaskDetail, detail_id)
    detail.status, detail.actual_quantity, detail.allocation_id = "PARTIAL", 4, rest.id
    session.commit()
    unpick_allocation(allocation_id, 4, "DEST")
    session.expire_all()
    assert (detail.planned_quantity, detail.actual_quantity, detail.status) == (6, 0, "PARTIAL")
    assert (rest.status, rest.quantity) == ("ALLOCATED", 6)


def test_unpick_in_place_only_frees_loose_stock(picked):
    session, allocation_id, _ = picked
    session.query(Inventory).one().container_id = None
    session.commit()
    unpick_allocation(allocation_id, 10, "SOURCE")
    assert stock_by_place(session) == {("SOURCE", None): 10}
    assert session.get(Allocations, allocation_id).status == "RELEASED"


def test_damaged_picked_stock_can_be_put_back(picked):
    session, allocation_id, _ = picked
    session.query(Inventory).one().condition_code = "DAMAGED"
    session.commit()
    unpick_allocation(allocation_id, 10, "DEST")
    assert stock_by_place(session) == {("DEST", None): 10}


def test_cancelled_order_gets_no_new_demand(picked):
    session, allocation_id, _ = picked
    session.get(Orders, "ORDER").cancelled_at = utc_now()
    session.commit()
    result = unpick_allocation(allocation_id, 10, "DEST", demand_action="REALLOCATE")
    assert result["requeued_orderline_ids"] == result["held_orderline_ids"] == []
    assert session.query(AllocationQueue).one().status == QueueStatus.COMPLETED


@pytest.mark.parametrize("quantity,action,message", [
    (11, "HOLD", "Only 10 unit"), (0, "HOLD", "greater than zero"), (1.5, "HOLD", "whole number"),
    (1, "KEEP", "demand_action must be"),
])
def test_bad_requests_change_nothing(picked, quantity, action, message):
    session, allocation_id, _ = picked
    with pytest.raises(ValueError, match=message):
        unpick_allocation(allocation_id, quantity, "DEST", demand_action=action)
    assert stock_by_place(session) == {("SOURCE", "TOTE"): 10}
    assert session.get(Allocations, allocation_id).status == "COMMITTED"


def test_refuses_stock_on_an_open_shipment(picked):
    session, allocation_id, _ = picked
    session.add(OutboundShipmentLines(id="SL", outbound_shipment_id="SHIP", allocation_id=allocation_id,
                                      orderline_id="OL", quantity=10, status="OPEN", owner_id_snapshot="OWNER"))
    session.commit()
    assert list_committed_stock(container_id="TOTE")[0]["open_shipment_id"] == "SHIP"
    with pytest.raises(ValueError, match="open shipment SHIP"):
        unpick_allocation(allocation_id, 10, "DEST")


def test_refuses_reserved_stock_that_was_never_picked(picked):
    session, allocation_id, _ = picked
    session.get(Allocations, allocation_id).status = "ALLOCATED"
    session.commit()
    with pytest.raises(ValueError, match="not picked or packed"):
        unpick_allocation(allocation_id, 10, "DEST")


def test_a_refused_destination_rolls_everything_back(picked):
    session, allocation_id, detail_id = picked
    lock = LocationLocks(reason_code="X", comment="x", in_lock=True, out_lock=False, status="ACTIVE")
    session.add(lock)
    session.flush()
    session.get(Locations, "DEST").location_lock_id = lock.id
    session.commit()
    with pytest.raises(ValueError, match="DEST"):
        unpick_allocation(allocation_id, 10, "DEST")
    assert stock_by_place(session) == {("SOURCE", "TOTE"): 10}
    assert session.get(Allocations, allocation_id).status == "COMMITTED"
    assert session.get(TaskDetail, detail_id).actual_quantity == 10


def test_list_covers_nested_containers_and_loose_stock(picked):
    session, allocation_id, _ = picked
    session.add(Containers(id="CAGE"))
    session.get(Containers, "TOTE").parent_container_id = "CAGE"
    session.commit()
    [line] = list_committed_stock(container_id="CAGE")
    assert (line["allocation_id"], line["order_id"], line["quantity"], line["container_id"]) == (
        allocation_id, "ORDER", 10, "TOTE")
    assert list_committed_stock(location_id="SOURCE") == []


def test_api_replays_a_retried_unpick_once(picked, monkeypatch):
    from Web.api import allocations, auth_utils

    session, allocation_id, _ = picked
    app = Flask(__name__)
    app.config.update(TESTING=True, API_TITLE="T", API_VERSION="v1", OPENAPI_VERSION="3.0.2")
    Api(app).register_blueprint(allocations.blp)

    def integration():
        from flask import g
        g.api_key_name = "test"
        g.audit_actor = {}
        return True
    monkeypatch.setattr(auth_utils, "validate_session_or_api_key", integration)
    reallocated = []
    monkeypatch.setattr(allocations, "reallocate_orderlines", reallocated.append)
    client = app.test_client()
    url = f"/api/allocations/{allocation_id}/unpick"
    body = {"quantity": 4, "to_location_id": "DEST", "demand_action": "REALLOCATE"}
    for _ in range(2):
        response = client.post(url, json=body, headers={"Idempotency-Key": "k1"})
        assert response.status_code == 200, response.json
    assert stock_by_place(session) == {("SOURCE", "TOTE"): 6, ("DEST", None): 4}
    assert reallocated == [["OL"]]
    assert client.get("/api/allocations/committed?container_id=TOTE").json["data"][0]["quantity"] == 6
    assert client.get("/api/allocations/committed").status_code == 422
    assert client.post(url, json={**body, "quantity": 99}).status_code == 409
    assert client.post("/api/allocations/999999/unpick", json=body).status_code == 404
