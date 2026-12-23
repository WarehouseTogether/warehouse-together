# ruff: noqa: F401, F811 -- imported pytest fixtures
"""Independent review tests for pick inventory swaps.

Run with STOCK_POSTGRES_TESTS=1. Every table lives in the disposable schema
created by the ``swap_db`` fixture. Tests marked xfail(strict=True) pin a bug
found in review.
"""

import os
import threading

import pytest
from sqlalchemy.exc import DBAPIError

from Web import models as m
from Web.database import db
from Web.engine.tasks import service, swap
from tests.web.engine.tasks.test_pick_inventory_swap_postgres import (
    allocation, complete, header, pick, queue_row, row_qty, stock, swap_db,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("STOCK_POSTGRES_TESTS") != "1", reason="requires isolated PostgreSQL test schema",
)


def packed_carton(session, carton="CARTON"):
    session.add(m.Containers(id=carton, packing_close={"request": {}, "closed_at": "2026-11-08T00:00:00"}))
    session.flush()
    return carton


def set_mode(session, mode, product="SKU"):
    session.get(m.Products, product).serial_capture = mode
    session.commit()


def serial_line(session, row_id, serial, *, container=None, location="SOURCE", product="SKU"):
    if container and session.get(m.Containers, container) is None:
        session.add(m.Containers(id=container))
    session.add(m.Inventory(id=row_id, product_id=product, owner_id="OWNER", quantity=1, location_id=location,
                            container_id=container, serial_number=serial))
    session.flush()
    return row_id


# --------------------------------------------------------------------------- packed cartons and serial lines


def test_exchange_never_takes_stock_out_of_another_orders_packed_carton(swap_db):
    set_mode(swap_db, "OUT")
    stock(swap_db, 100, 1)
    packed_carton(swap_db)
    serial_line(swap_db, 200, "A1", container="CARTON")
    # Order 2's unit was packed (packing commits it) and has no pick task.
    packed = m.Allocations(inventory_id=200, orderline_id="OL2", allocation_queue_id=queue_row(swap_db, "OL2"), quantity=1, status="ALLOCATED",
                           allocation_type="Order")
    swap_db.add(packed)
    swap_db.commit()
    detail_id, _ = pick(swap_db, 100, 1)

    with pytest.raises(swap.InventorySwapError):
        complete(detail_id, 1, picked_inventory_id=200, allow_inventory_swap=True)
    swap_db.rollback()
    # The packed order keeps its unit, and the carton keeps its serial.
    assert allocation(swap_db, packed.id).inventory_id == 200
    assert swap_db.get(m.Inventory, 200).container_id == "CARTON"
    assert swap_db.get(m.Inventory, 200).serial_number == "A1"



def test_swap_off_a_non_full_serial_line_clears_its_serial(swap_db):
    set_mode(swap_db, "OUT")
    stock(swap_db, 100, 5)
    packed_carton(swap_db)
    serial_line(swap_db, 300, "A1", container="CARTON")
    detail_id, alloc_id = pick(swap_db, 300, 1)

    complete(detail_id, 1, picked_inventory_id=100, allow_inventory_swap=True)
    swap_db.expire_all()
    left = swap_db.get(m.Inventory, 300)
    assert swap_db.query(m.Allocations).filter_by(inventory_id=300, status="ALLOCATED").count() == 0
    # Spec: a non-FULL serial is valid only while the line is still allocated.
    assert left.serial_number is None


def test_swap_onto_a_full_serial_line_keeps_the_serial(swap_db):
    set_mode(swap_db, "FULL")
    stock(swap_db, 100, 1)
    serial_line(swap_db, 200, "F1")
    detail_id, alloc_id = pick(swap_db, 100, 1)
    # FULL serial lines are picked by scanning the serial; naming the line is not enough.
    with pytest.raises(swap.InventorySwapError, match="scan the serial"):
        complete(detail_id, 1, picked_inventory_id=200, allow_inventory_swap=True)
    swap_db.rollback()
    result = complete(detail_id, 1, picked_serial="f1", allow_inventory_swap=True)
    assert result["inventory_swap"]["swapped"]
    swap_db.expire_all()
    moved = swap_db.get(m.Inventory, allocation(swap_db, alloc_id).inventory_id)
    assert (moved.location_id, moved.serial_number) == ("DEST", "F1")
    assert row_qty(swap_db, 100) == 1


# --------------------------------------------------------------------------- batch grouping (builders' risk 4)

def test_batch_pick_of_serial_lines_keeps_each_serial_on_its_own_line(swap_db):
    set_mode(swap_db, "FULL")
    serial_line(swap_db, 100, "S1", container="LP-A")
    serial_line(swap_db, 101, "S2", container="LP-A")
    task = header(swap_db)
    first, _ = pick(swap_db, 100, 1, task=task)
    second, _ = pick(swap_db, 101, 1, task=task)

    # FULL picks of serial lines scan each unit (serial tracking phase B); each
    # scanned serial goes to the detail whose allocated line holds it.
    result = service.complete_pick_steps_batch(
        task_detail_ids=[first, second], user_id=19, actual_qty=2, to_location_id="DEST", to_container_id="TOTE-9",
        picked_serials=["s2", "S1"],
    )
    assert sorted(result["completed_detail_ids"]) == sorted([first, second])
    assert not result["inventory_swap"]["swapped"]
    swap_db.expire_all()
    rows = swap_db.query(m.Inventory).filter_by(location_id="DEST").order_by(m.Inventory.serial_number).all()
    assert [(row.serial_number, int(row.quantity), row.container_id) for row in rows] == [
        ("S1", 1, "TOTE-9"), ("S2", 1, "TOTE-9"),
    ]



def test_batch_swap_onto_one_line_for_two_serial_details_is_rejected_cleanly(swap_db):
    set_mode(swap_db, "FULL")
    stock(swap_db, 100, 1)
    stock(swap_db, 101, 1)
    serial_line(swap_db, 200, "S9", container="LP-B")
    task = header(swap_db)
    first, a1 = pick(swap_db, 100, 1, task=task)
    second, a2 = pick(swap_db, 101, 1, task=task)
    # The picker says both units came from the one-unit serial line 200. Today
    # detail 2 "exchanges" with detail 1 of the same batch, so line 101 (never
    # named, not in LP-B) is booked to DEST and detail 1 keeps a stale LP-B
    # source snapshot that also bypassed the batch container grouping key.
    with pytest.raises(ValueError):
        service.complete_pick_steps_batch(
            task_detail_ids=[first, second], user_id=19, actual_qty=2, to_location_id="DEST",
            picked_inventory_id=200, allow_inventory_swap=True,
        )
    swap_db.rollback()
    assert allocation(swap_db, a1).inventory_id == 100
    assert allocation(swap_db, a2).inventory_id == 101
    assert swap_db.get(m.Inventory, 200).location_id == "SOURCE"


# --------------------------------------------------------------------------- concurrency (builders' risk 6)

def test_concurrent_reverse_exchanges_give_one_success_and_one_refresh(swap_db, monkeypatch):
    stock(swap_db, 100, 10, container="LP-A")
    stock(swap_db, 200, 10, container="LP-B")
    first_detail, first_alloc = pick(swap_db, 100, 10, orderline="OL")
    second_detail, second_alloc = pick(swap_db, 200, 10, orderline="OL2")

    # Both pickers hold their own order's commitment lock before either takes the other's.
    barrier = threading.Barrier(2, timeout=20)
    original = swap._lock_plan

    def lock_after_both_started(*args, **kwargs):
        try:
            barrier.wait()
        except threading.BrokenBarrierError:
            pass
        return original(*args, **kwargs)

    monkeypatch.setattr(swap, "_lock_plan", lock_after_both_started)
    outcome = {}

    def run(name, detail_id, picked):
        try:
            outcome[name] = complete(detail_id, 10, picked_inventory_id=picked, allow_inventory_swap=True)
        except Exception as error:
            outcome[name] = error
            db.session.rollback()
        finally:
            db.session.remove()

    threads = [
        threading.Thread(target=run, args=("first", first_detail, 200)),
        threading.Thread(target=run, args=("second", second_detail, 100)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)

    errors = [value for value in outcome.values() if isinstance(value, Exception)]
    successes = [value for value in outcome.values() if isinstance(value, dict)]
    assert len(successes) == 1 and len(errors) == 1, outcome
    # The loser must be a clean "refresh" conflict (HTTP 409), not a raw database error (HTTP 500).
    assert isinstance(errors[0], swap.InventorySwapConflict), repr(errors[0])
    assert not isinstance(errors[0], DBAPIError)
    assert tasks_api_status(errors[0]) == 409


def tasks_api_status(error):
    from Web.api.tasks import _completion_error_status
    return _completion_error_status(error)


# --------------------------------------------------------------------------- second review: the BUG-2 fix

def _partner(session, inventory_id, quantity=1, orderline="OL2"):
    partner = m.Allocations(inventory_id=inventory_id, orderline_id=orderline, quantity=quantity,
                            allocation_queue_id=queue_row(session, orderline), status="ALLOCATED", allocation_type="Order")
    session.add(partner)
    session.commit()
    return partner.id


def test_exchange_refuses_stock_whose_ancestor_is_a_packed_carton(swap_db):
    stock(swap_db, 100, 1)
    packed_carton(swap_db, "OUTER")
    swap_db.add(m.Containers(id="INNER", parent_container_id="OUTER"))
    swap_db.flush()
    stock(swap_db, 200, 1, container="INNER")
    partner = _partner(swap_db, 200)
    detail_id, _ = pick(swap_db, 100, 1)
    with pytest.raises(swap.InventorySwapError, match="packed carton OUTER"):
        complete(detail_id, 1, picked_inventory_id=200, allow_inventory_swap=True)
    swap_db.rollback()
    assert allocation(swap_db, partner).inventory_id == 200


def test_free_stock_in_a_packed_carton_is_not_a_swap_target(swap_db):
    stock(swap_db, 100, 1)
    packed_carton(swap_db)
    stock(swap_db, 200, 1, container="CARTON")  # Deallocated: free, but still packed.
    detail_id, alloc_id = pick(swap_db, 100, 1)
    with pytest.raises(swap.InventorySwapError, match="packed carton"):
        complete(detail_id, 1, picked_inventory_id=200, allow_inventory_swap=True)
    swap_db.rollback()
    assert allocation(swap_db, alloc_id).inventory_id == 100


def test_container_parent_cycle_does_not_hang_the_packed_check(swap_db):
    swap_db.add_all([m.Containers(id="C1"), m.Containers(id="C2")])
    swap_db.flush()
    swap_db.get(m.Containers, "C1").parent_container_id = "C2"
    swap_db.get(m.Containers, "C2").parent_container_id = "C1"
    swap_db.flush()
    assert swap._packed_container(swap_db, "C1") is None
    swap_db.get(m.Containers, "C2").packing_close = {"request": {}}
    swap_db.flush()
    assert swap._packed_container(swap_db, "C1") == "C2"
    swap_db.rollback()


def test_exchange_refuses_a_partner_already_on_a_shipment(swap_db):
    stock(swap_db, 100, 1)
    stock(swap_db, 200, 1, container="LP-B")
    partner = _partner(swap_db, 200)
    swap_db.add(m.OutboundShipments(id="SHIP", reference="SHIP", status="OPEN"))
    swap_db.flush()
    swap_db.add(m.OutboundShipmentLines(id="SL1", outbound_shipment_id="SHIP", allocation_id=partner,
                                        orderline_id="OL2", quantity=1, status="OPEN", owner_id_snapshot="OWNER"))
    swap_db.commit()
    detail_id, _ = pick(swap_db, 100, 1)
    with pytest.raises(swap.InventorySwapError, match="outbound shipment"):
        complete(detail_id, 1, picked_inventory_id=200, allow_inventory_swap=True)
    swap_db.rollback()
    assert allocation(swap_db, partner).inventory_id == 200


def test_batch_with_enough_named_stock_still_swaps_every_detail(swap_db):
    stock(swap_db, 100, 1)
    stock(swap_db, 101, 1)
    stock(swap_db, 200, 2, container="LP-B")
    task = header(swap_db)
    first, a1 = pick(swap_db, 100, 1, task=task)
    second, a2 = pick(swap_db, 101, 1, task=task)
    result = service.complete_pick_steps_batch(
        task_detail_ids=[first, second], user_id=19, actual_qty=2, to_location_id="DEST",
        picked_inventory_id=200, allow_inventory_swap=True,
    )
    assert not result["inventory_swap"]["exchanged"]
    assert row_qty(swap_db, 100) == 1 and row_qty(swap_db, 101) == 1
    swap_db.expire_all()
    assert all(d.from_container_id == "LP-B" for d in swap_db.query(m.TaskDetail).filter(m.TaskDetail.id.in_([first, second])))
