"""Regressions for stock adjustment, count and move fixes, in disposable schemas.

Run with STOCK_POSTGRES_TESTS=1; optionally set STOCK_POSTGRES_TEST_URL.
"""
import os
from datetime import date

import pytest

from Web.engine.inventory import service as inventory
from Web.engine.ownership import ensure_single_owner_per_product_in_location
from Web.models import Allocations, Inventory, InventoryLots, TaskDetail, TaskHeader
from tests.web.engine.inventory.test_serials_postgres import serial_db  # noqa: F401
from tests.web.engine.test_stock_regressions_postgres import queue_row, stock_db  # noqa: F401

pytestmark = pytest.mark.skipif(os.environ.get("STOCK_POSTGRES_TESTS") != "1", reason="isolated PostgreSQL tests")


def loose(session, quantity, *, product="OTHER", owner="OWNER", location="SOURCE", **fields):
    row = Inventory(product_id=product, owner_id=owner, quantity=quantity, location_id=location, **fields)
    session.add(row)
    session.commit()
    return row


def adjust(change, **overrides):
    payload = dict(
        product_id="OTHER", location_id="SOURCE", owner_id="OWNER", quantity_change=change,
        reason_code="COUNT", reconciliation_mode="DIRECT", selection_mode="FIFO",
    )
    payload.update(overrides)
    return inventory.adjust_inventory(**payload)


def reserve(session, row, quantity, status="ALLOCATED"):
    allocation = Allocations(inventory_id=row.id, orderline_id="OL", quantity=quantity, status=status,
                             allocation_queue_id=queue_row(session, "OL", row.product_id, row.owner_id))
    session.add(allocation)
    session.commit()
    return allocation


def pick_work(session, allocation, location="SOURCE"):
    header = TaskHeader(task_type="PICK", status="RELEASED")
    session.add(header)
    session.flush()
    detail = TaskDetail(
        task_header_id=header.id, status="PLANNED", product_id=allocation.inventory.product_id,
        planned_quantity=allocation.quantity, allocation_id=allocation.id, from_location_id=location,
        orderline_id=allocation.orderline_id,
    )
    session.add(detail)
    session.commit()
    return detail


# --- 1. Count-derived adjustments reject a stale snapshot -------------------

def test_count_adjustment_rejects_stock_changed_since_counted(serial_db):
    loose(serial_db, 8)  # Counted 8 against 10 seen; a picker has since taken 2.
    with pytest.raises(ValueError, match="Stock changed since it was counted: expected 10 on hand, now 8"):
        adjust(-2, expected_scope_quantity=10)
    serial_db.expire_all()
    assert serial_db.query(Inventory).filter_by(product_id="OTHER").one().quantity == 8


def test_count_adjustment_applies_against_current_snapshot(serial_db):
    loose(serial_db, 10)
    adjust(-2, expected_scope_quantity=10)
    serial_db.expire_all()
    assert serial_db.query(Inventory).filter_by(product_id="OTHER").one().quantity == 8


def test_count_snapshot_is_scoped_to_loose_stock(serial_db):
    loose(serial_db, 10)
    loose(serial_db, 5, container_id="TOTE")
    adjust(3, expected_scope_quantity=10)
    serial_db.expire_all()
    assert serial_db.query(Inventory).filter_by(product_id="OTHER", container_id=None).one().quantity == 13


# --- 5. Writing stock down to zero removes the line --------------------------

def test_write_down_to_zero_removes_the_row(serial_db):
    loose(serial_db, 4)
    adjust(-4)
    serial_db.expire_all()
    assert serial_db.query(Inventory).filter_by(product_id="OTHER").count() == 0
    # Another owner's stock of the product can now be placed here.
    ensure_single_owner_per_product_in_location(
        location_id="SOURCE", product_id="OTHER", owner_id="OWNER-B", session=serial_db,
    )


def test_zero_rows_do_not_block_another_owner(serial_db):
    loose(serial_db, 0)
    ensure_single_owner_per_product_in_location(
        location_id="SOURCE", product_id="OTHER", owner_id="OWNER-B", session=serial_db,
    )
    loose(serial_db, 1)
    with pytest.raises(ValueError, match="already contains product OTHER"):
        ensure_single_owner_per_product_in_location(
            location_id="SOURCE", product_id="OTHER", owner_id="OWNER-B", session=serial_db,
        )


# --- 3. Bin-to-bin move policies for allocated stock -------------------------

def tote_row(session):
    return session.query(Inventory).filter_by(container_id="TOTE").one()


def test_bin_move_block_refuses_allocated_stock(stock_db):
    reserve(stock_db, tote_row(stock_db), 4)
    with pytest.raises(ValueError, match="4 unit\\(s\\) in SOURCE are allocated; bin move blocked"):
        inventory.move_bin("SOURCE", "DEST", allocated_policy="BLOCK")
    stock_db.expire_all()
    assert {row.location_id for row in stock_db.query(Inventory)} == {"SOURCE"}


def test_bin_move_with_allocations_moves_everything_and_its_pick_work(stock_db):
    allocation = reserve(stock_db, tote_row(stock_db), 4)
    detail = pick_work(stock_db, allocation)
    stock_db.add(Inventory(product_id="SKU", owner_id="OWNER", quantity=3, location_id="SOURCE",
                           expiry_date=date(2027, 1, 1)))
    stock_db.commit()

    result = inventory.move_bin("SOURCE", "DEST", allocated_policy="MOVE")

    stock_db.expire_all()
    assert result["moved_quantity"] == 13
    assert result["moved_allocated_quantity"] == 4
    assert {row.location_id for row in stock_db.query(Inventory)} == {"DEST"}
    moved = stock_db.get(Allocations, allocation.id)
    assert moved.status == "ALLOCATED"
    assert stock_db.get(Inventory, moved.inventory_id).location_id == "DEST"
    assert stock_db.get(TaskDetail, detail.id).from_location_id == "DEST"


def test_bin_move_deallocate_releases_and_moves_everything(stock_db, monkeypatch):
    allocation = reserve(stock_db, tote_row(stock_db), 4)
    monkeypatch.setattr(inventory, "refresh_orderline_status", lambda *_args: None)
    import Web.engine.allocation.requests as requests

    monkeypatch.setattr(requests, "requeue_orderline_shortage", lambda *_args, **_kwargs: None)

    result = inventory.move_bin("SOURCE", "DEST", allocated_policy="DEALLOCATE")

    stock_db.expire_all()
    assert result["moved_quantity"] == 10
    assert result["released_allocation_ids"] == [allocation.id]
    assert stock_db.get(Allocations, allocation.id).status == "RELEASED"
    assert tote_row(stock_db).location_id == "DEST"


def test_bin_move_deallocate_blocks_or_moves_committed_stock(stock_db):
    allocation = reserve(stock_db, tote_row(stock_db), 4, status="COMMITTED")
    with pytest.raises(ValueError, match="picked or packed and cannot be deallocated"):
        inventory.move_bin("SOURCE", "DEST", allocated_policy="DEALLOCATE")
    stock_db.expire_all()
    assert tote_row(stock_db).location_id == "SOURCE"

    result = inventory.move_bin("SOURCE", "DEST", allocated_policy="DEALLOCATE", committed_policy="MOVE")
    stock_db.expire_all()
    assert result["moved_allocated_quantity"] == 4
    assert stock_db.get(Allocations, allocation.id).status == "COMMITTED"
    assert tote_row(stock_db).location_id == "DEST"


def test_bin_move_default_reports_allocated_stock_left_behind(stock_db):
    reserve(stock_db, tote_row(stock_db), 10)
    loose(stock_db, 3, product="SKU", expiry_date=date(2027, 1, 1))
    result = inventory.move_bin("SOURCE", "DEST")
    assert result["moved_quantity"] == 3
    assert result["left_allocated_quantity"] == 10


# --- 4. Move loose stock of one lot, expiry and condition ---------------------

def test_move_loose_takes_only_the_named_layer(stock_db):
    old = loose(stock_db, 5, product="SKU", expiry_date=date(2026, 12, 1))
    new = loose(stock_db, 5, product="SKU", expiry_date=date(2027, 6, 1))

    inventory.move_loose(
        "SOURCE", "SKU", "DEST", 3, match_layer=True, lot_id=None, expiry_date="2027-06-01", condition_code="GOOD",
    )

    stock_db.expire_all()
    assert stock_db.get(Inventory, old.id).quantity == 5
    assert stock_db.get(Inventory, new.id).quantity == 2
    moved = stock_db.query(Inventory).filter_by(location_id="DEST").one()
    assert (moved.quantity, moved.expiry_date) == (3, date(2027, 6, 1))


def test_move_loose_layer_matches_lot(stock_db):
    lot_a = InventoryLots(product_id="OTHER", owner_id="OWNER", lot_code="A")
    lot_b = InventoryLots(product_id="OTHER", owner_id="OWNER", lot_code="B")
    stock_db.add_all([lot_a, lot_b])
    stock_db.commit()
    loose(stock_db, 4, lot_id=lot_a.id)
    loose(stock_db, 4, lot_id=lot_b.id)

    with pytest.raises(ValueError, match="Not enough|No inventory"):
        inventory.move_loose("SOURCE", "OTHER", "DEST", 5, match_layer=True, lot_id=lot_b.id, condition_code="GOOD")
    inventory.move_loose("SOURCE", "OTHER", "DEST", 4, match_layer=True, lot_id=lot_b.id, condition_code="GOOD")

    stock_db.expire_all()
    assert stock_db.query(Inventory).filter_by(location_id="DEST").one().lot_id == lot_b.id
