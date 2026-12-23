"""Stock review regressions using disposable PostgreSQL schemas only."""

import os
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from datetime import date
from threading import Event

import pytest
from sqlalchemy import func, text
from sqlalchemy.schema import CreateTable

from Web.engine.inventory import service as inventory
from Web.engine.receiving import service as receiving
from Web.engine.shipping import service as shipping
from Web.engine.allocation.split_allocation import split_allocation
from Web.models import (
    Allocations,
    GroupAttributes,
    Inventory,
    InventoryAttributes,
    InventoryLots,
    LocationLocks,
    Locations,
    LocationTypes,
    Orderlines,
    ProductAttributeGroup,
    Products,
)
from tests.web.engine.test_stock_regressions_postgres import queue_row, stock_db, reserve
from tests.web.engine.test_stock_controls_postgres import controls_db
from tests.web.engine.test_stock_integrity_postgres import setup_adjustment, adjustment_args

pytestmark = pytest.mark.skipif(
    os.environ.get("STOCK_POSTGRES_TESTS") != "1", reason="disposable PostgreSQL schemas required"
)


@pytest.fixture(autouse=True)
def stock_references(stock_db):
    """Include the production references relevant to locking and retirement."""
    with stock_db.get_bind().begin() as connection:
        for column, target in (
            ("location_id", "locations"),
            ("container_id", "containers"),
            ("receipt_id", "inbound_receipts"),
            ("lot_id", "inventory_lots"),
        ):
            connection.execute(
                text(f"ALTER TABLE wms.inventory ADD FOREIGN KEY ({column}) REFERENCES wms.{target}(id)")
            )
        connection.execute(
            text("ALTER TABLE wms.allocations ADD FOREIGN KEY (inventory_id) REFERENCES wms.inventory(id)")
        )
        connection.execute(
            text("ALTER TABLE wms.containers ADD FOREIGN KEY (parent_container_id) REFERENCES wms.containers(id)")
        )


def test_split_refreshes_preloaded_allocation(stock_db):
    reserve(stock_db, 10)
    allocation_id = stock_db.query(Allocations.id).scalar()
    stock_db.remove()
    primed, proceed = Event(), Event()

    def second_split():
        try:
            # The split HTTP route performs this unlocked read before the engine lock.
            cached = stock_db.get(Allocations, allocation_id)
            assert cached.quantity == 10
            primed.set()
            assert proceed.wait(10)
            split_allocation(allocation_id, 3)
            stock_db.commit()
        finally:
            stock_db.remove()

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(second_split)
        assert primed.wait(10)
        try:
            split_allocation(allocation_id, 6)
            stock_db.commit()
        finally:
            proceed.set()
        future.result(timeout=10)
    stock_db.remove()
    assert stock_db.query(func.sum(Allocations.quantity)).scalar() == 10


def test_dispatch_after_deallocate_and_reallocate(stock_db):
    reserve(stock_db, 10)
    first = stock_db.query(Allocations).one()
    inventory.deallocate_allocation(first.id)
    reserve(stock_db, 10)
    shipping.add_lines_from_containers("SHIP", container_ids=["TOTE"])
    assert shipping.ship_outbound_shipment("SHIP")["shipped_quantity"] == 10
    retired = stock_db.query(Inventory).one()
    assert (retired.quantity, retired.location_id, retired.container_id) == (0, None, None)
    assert stock_db.query(Allocations).one().status == "RELEASED"
    assert stock_db.query(Allocations).one().inventory_id == retired.id


def test_merge_with_released_allocation_history(stock_db):
    stock_db.get(LocationTypes, "BIN").merge_inventory_entries = True
    extra = Inventory(
        product_id="SKU",
        owner_id="OWNER",
        location_id="SOURCE",
        container_id="TOTE",
        quantity=2,
        expiry_date=date(2027, 1, 1),
    )
    stock_db.add(extra)
    stock_db.flush()
    allocation = Allocations(inventory_id=extra.id, orderline_id="OL", quantity=2, status="ALLOCATED",
                             allocation_queue_id=queue_row(stock_db, "OL", extra.product_id, extra.owner_id))
    stock_db.add(allocation)
    stock_db.commit()
    inventory.deallocate_allocation(allocation.id)
    inventory.merge_inventory_records("SOURCE")
    assert stock_db.query(func.sum(Inventory.quantity)).scalar() == 12
    assert stock_db.query(Inventory).filter_by(location_id="SOURCE").one().quantity == 12
    retired = stock_db.get(Inventory, extra.id)
    assert (retired.quantity, retired.location_id, retired.container_id) == (0, None, None)
    assert stock_db.get(Allocations, allocation.id).inventory_id == retired.id


def test_concurrent_receipts_enforce_single_owner_in_bin(stock_db, monkeypatch):
    """Both receipts pass the check; the database rejects whichever inserts second.

    Receipts share the location lock, so the second receipt is not held up by
    the first one pausing between its owner check and its insert.
    """
    checked, proceed = Event(), Event()
    original = receiving.ensure_single_owner_per_product_in_location

    def check_then_pause(**kwargs):
        original(**kwargs)
        if kwargs["owner_id"] == "OWNER":
            checked.set()
            assert proceed.wait(10)

    monkeypatch.setattr(receiving, "ensure_single_owner_per_product_in_location", check_then_pause)

    def submit(owner):
        try:
            receiving.receive("OTHER", 1, "DEST", owner_id=owner)
        finally:
            stock_db.remove()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(submit, "OWNER")
        assert checked.wait(10)
        second = pool.submit(submit, "OWNER-B")
        try:
            second.result(timeout=10)
        finally:
            proceed.set()
        with pytest.raises(ValueError, match="already contains product OTHER for owner OWNER-B"):
            first.result(timeout=10)
    assert [owner for (owner,) in stock_db.query(Inventory.owner_id).filter_by(location_id="DEST")] == ["OWNER-B"]


def test_receipt_waits_for_an_uncommitted_other_owner_then_is_refused(stock_db):
    """An insert of another owner's stock, not yet committed, holds the receipt until it commits."""
    inserted, proceed = Event(), Event()

    def other_owner_insert():
        try:
            stock_db.add(Inventory(product_id="OTHER", owner_id="OWNER-B", quantity=1, location_id="DEST"))
            stock_db.flush()
            inserted.set()
            assert proceed.wait(10)
            stock_db.commit()
        finally:
            stock_db.remove()

    def receipt():
        try:
            receiving.receive("OTHER", 1, "DEST", owner_id="OWNER")
        finally:
            stock_db.remove()

    with ThreadPoolExecutor(max_workers=2) as pool:
        holder = pool.submit(other_owner_insert)
        assert inserted.wait(10)
        waiting = pool.submit(receipt)
        try:
            with pytest.raises(TimeoutError):
                waiting.result(timeout=0.3)
        finally:
            proceed.set()
        holder.result(timeout=10)
        with pytest.raises(ValueError, match="already contains product OTHER for owner OWNER-B"):
            waiting.result(timeout=10)
    assert [owner for (owner,) in stock_db.query(Inventory.owner_id).filter_by(location_id="DEST")] == ["OWNER-B"]


def test_receipt_rechecks_hold_after_location_lock_wait(stock_db):
    primed, proceed, started = Event(), Event(), Event()

    def submit():
        try:
            cached = stock_db.get(Locations, "DEST")
            assert cached.location_lock is None
            primed.set()
            assert proceed.wait(10)
            started.set()
            return receiving.receive("OTHER", 1, "DEST", owner_id="OWNER")
        finally:
            stock_db.remove()

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(submit)
        assert primed.wait(10)
        location = stock_db.query(Locations).filter_by(id="DEST").with_for_update().one()
        hold = LocationLocks(reason_code="HOLD", comment="Hold", in_lock=True, out_lock=False, status="ACTIVE")
        stock_db.add(hold)
        stock_db.flush()
        location.location_lock_id = hold.id
        stock_db.flush()
        proceed.set()
        try:
            assert started.wait(10)
            with pytest.raises(TimeoutError):
                future.result(timeout=0.2)
        finally:
            stock_db.commit()
        with pytest.raises(ValueError, match="IN lock"):
            future.result(timeout=10)
    assert stock_db.query(Inventory).filter_by(location_id="DEST").count() == 0


def test_expiry_edit_serializes_with_receipt_of_same_lot(stock_db, monkeypatch):
    from Web.engine.inspection import service as inspection

    stock_db.get(Products, "SKU").lot_tracked = True
    lot = InventoryLots(owner_id="OWNER", product_id="SKU", lot_code="LOT", attributes={})
    stock_db.add(lot)
    stock_db.flush()
    source = stock_db.query(Inventory).one()
    source.lot_id = lot.id
    source_id = source.id
    stock_db.commit()
    flushed, proceed = Event(), Event()

    def pause_after_insert(*args, **kwargs):
        flushed.set()
        assert proceed.wait(10)
        return {"inspection_required": False}

    monkeypatch.setattr(inspection, "start", pause_after_insert)

    def submit():
        try:
            receiving.receive("SKU", 1, "SOURCE", owner_id="OWNER", lot={"lot_code": "LOT"}, expiry_date="2027-01-01")
        finally:
            stock_db.remove()

    editing = Event()

    def edit():
        try:
            editing.set()
            inventory.update_inventory_traceability(source_id, expiry_date="2027-06-01")
        finally:
            stock_db.remove()

    with ThreadPoolExecutor(max_workers=2) as pool:
        future = pool.submit(submit)
        assert flushed.wait(10)
        update = pool.submit(edit)
        try:
            assert editing.wait(10)
            with pytest.raises(TimeoutError):
                update.result(timeout=0.2)
        finally:
            proceed.set()
        future.result(timeout=10)
        update.result(timeout=10)
    stock_db.remove()
    assert stock_db.query(Inventory.expiry_date).distinct().count() == 1


@pytest.mark.parametrize("increase", [1, 3])
@pytest.mark.parametrize("expected", [9, 10])
def test_suspense_restore_checks_snapshot_before_any_movement(controls_db, increase, expected):
    setup_adjustment(controls_db)
    source_id = controls_db.query(Inventory.id).scalar()
    controls_db.add(
        Inventory(product_id="SKU", owner_id="OWNER", location_id="SUSPENSE", quantity=2, expiry_date=date(2027, 1, 1))
    )
    controls_db.commit()
    args = adjustment_args(increase)
    args.update(inventory_id=source_id, expected_quantity=expected)
    if expected == 9:
        with pytest.raises(ValueError, match="changed"):
            inventory.adjust_inventory(**args)
    else:
        inventory.adjust_inventory(**args)
    assert controls_db.query(func.sum(Inventory.quantity)).scalar() == 12
    assert controls_db.query(func.sum(Inventory.quantity)).filter_by(location_id="SOURCE").scalar() == (
        10 if expected == 9 else 10 + increase
    )


@pytest.mark.parametrize("status", ["RELEASED", "CANCELLED"])
def test_split_rechecks_preloaded_allocation_status(stock_db, status):
    reserve(stock_db, 10)
    allocation_id = stock_db.query(Allocations.id).scalar()
    primed, proceed = Event(), Event()

    def stale_split():
        try:
            cached = stock_db.get(Allocations, allocation_id)
            assert cached.status == "ALLOCATED"
            primed.set()
            assert proceed.wait(10)
            split_allocation(allocation_id, 3)
        finally:
            stock_db.remove()

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(stale_split)
        assert primed.wait(10)
        try:
            inventory.deallocate_allocation(allocation_id, status=status)
        finally:
            proceed.set()
        with pytest.raises(ValueError, match="not active"):
            future.result(timeout=10)
    assert stock_db.query(Allocations).count() == 1
    assert stock_db.get(Allocations, allocation_id).quantity == 10


@pytest.mark.parametrize("writer", ["adjustment", "allocated_move", "loose_move"])
def test_receipt_serializes_with_other_owner_writers(controls_db, monkeypatch, writer):
    """Whichever of a receipt and another owner's writer inserts second is refused."""
    session = controls_db
    setup_adjustment(session)
    row = Inventory(product_id="OTHER", owner_id="OWNER-B", quantity=2, location_id="SOURCE")
    session.add(row)
    session.add(
        Orderlines(
            id="OTHER-LINE",
            order_id="ORDER",
            product_id="OTHER",
            owner_id="OWNER-B",
            ordered_quantity=2,
            fulfilment_quantity=2,
        )
    )
    session.flush()
    allocation_id = None
    if writer == "allocated_move":
        allocation = Allocations(inventory_id=row.id, orderline_id="OTHER-LINE", quantity=2, status="ALLOCATED",
                                 allocation_queue_id=queue_row(session, "OTHER-LINE", row.product_id, row.owner_id))
        session.add(allocation)
        session.flush()
        allocation_id = allocation.id
    session.commit()
    checked, proceed, started = Event(), Event(), Event()
    original = receiving.ensure_single_owner_per_product_in_location

    def pause(**kwargs):
        original(**kwargs)
        checked.set()
        assert proceed.wait(10)

    monkeypatch.setattr(receiving, "ensure_single_owner_per_product_in_location", pause)

    def receipt():
        try:
            receiving.receive("OTHER", 1, "DEST", owner_id="OWNER")
        finally:
            session.remove()

    def other_writer():
        try:
            started.set()
            if writer == "adjustment":
                inventory.adjust_inventory(
                    product_id="OTHER",
                    owner_id="OWNER-B",
                    location_id="DEST",
                    quantity_change=1,
                    reason_code="COUNT",
                    reconciliation_mode="DIRECT",
                )
            elif writer == "allocated_move":
                inventory.move_allocated(allocation_id, 1, "DEST")
            else:
                inventory.move_loose("SOURCE", "OTHER", "DEST", 1, owner_id="OWNER-B")
        finally:
            session.remove()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(receipt)
        assert checked.wait(10)
        second = pool.submit(other_writer)
        try:
            # Writers share the location lock: the other owner's writer is not
            # held up by the paused receipt, and commits first.
            assert started.wait(10)
            second.result(timeout=10)
        finally:
            proceed.set()
        # The receipt passed its check before that commit; the database
        # constraint refuses its insert.
        with pytest.raises(ValueError, match="already contains product OTHER for owner OWNER-B"):
            first.result(timeout=10)
    assert session.query(Inventory).filter_by(location_id="DEST", product_id="OTHER").one().owner_id == "OWNER-B"
    assert session.query(func.sum(Inventory.quantity)).filter_by(location_id="SOURCE", product_id="OTHER").scalar() == (
        2 if writer == "adjustment" else 1
    )


def test_concurrent_lot_attribute_edits_preserve_both_changes(stock_db, monkeypatch):
    session = stock_db
    with session.get_bind().begin() as connection:
        for model in (InventoryAttributes, ProductAttributeGroup, GroupAttributes):
            connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
    session.add(ProductAttributeGroup(id=1, name="Attributes"))
    for key in ("a", "b"):
        session.add(InventoryAttributes(id=key, name=key))
        session.add(GroupAttributes(group_id=1, attribute_id=key))
    product = session.get(Products, "SKU")
    product.lot_tracked, product.attribute_group_id = True, 1
    lot = InventoryLots(owner_id="OWNER", product_id="SKU", lot_code="LOT", attributes={})
    session.add(lot)
    session.flush()
    row = session.query(Inventory).one()
    row.lot_id = lot.id
    other = Inventory(
        product_id="SKU", owner_id="OWNER", location_id="DEST", quantity=1, lot_id=lot.id, expiry_date=date(2027, 1, 1)
    )
    session.add(other)
    session.commit()
    first_id, second_id, lot_id = row.id, other.id, lot.id
    checked, proceed, primed, start_second = Event(), Event(), Event(), Event()
    original = inventory.apply_inventory_traceability_update

    def pause(*args, **kwargs):
        result = original(*args, **kwargs)
        if "a" in kwargs.get("lot_attributes", {}):
            checked.set()
            assert proceed.wait(10)
        return result

    monkeypatch.setattr(inventory, "apply_inventory_traceability_update", pause)

    def edit(row_id, key):
        try:
            if key == "b":
                cached = session.get(InventoryLots, lot_id)
                assert cached.attributes == {}
                primed.set()
                assert start_second.wait(10)
            inventory.update_inventory_traceability(row_id, lot_attributes={key: key.upper()})
        finally:
            session.remove()

    with ThreadPoolExecutor(max_workers=2) as pool:
        second = pool.submit(edit, second_id, "b")
        assert primed.wait(10)
        first = pool.submit(edit, first_id, "a")
        assert checked.wait(10)
        start_second.set()
        try:
            with pytest.raises(TimeoutError):
                second.result(timeout=0.2)
        finally:
            proceed.set()
        first.result(timeout=10)
        second.result(timeout=10)
    session.remove()
    assert session.get(InventoryLots, lot_id).attributes == {"a": "A", "b": "B"}


def test_stock_split_rejects_reverse_order_lot_contention(stock_db, monkeypatch):
    session = stock_db
    session.get(Products, "SKU").lot_tracked = True
    lot = InventoryLots(owner_id="OWNER", product_id="SKU", lot_code="LOT", attributes={})
    session.add(lot)
    session.flush()
    row = session.query(Inventory).one()
    row.lot_id = lot.id
    row_id = row.id
    session.commit()
    session.query(Inventory).filter_by(id=row_id).with_for_update().one()
    lot_locked = Event()
    original = inventory.lock_lots

    def signal_lock(*args, **kwargs):
        result = original(*args, **kwargs)
        if not kwargs.get("nowait", False):
            lot_locked.set()
        return result

    monkeypatch.setattr(inventory, "lock_lots", signal_lock)

    def edit():
        try:
            inventory.update_inventory_traceability(row_id, expiry_date="2027-06-01")
        finally:
            session.remove()

    with ThreadPoolExecutor(max_workers=1) as pool:
        editor = pool.submit(edit)
        try:
            assert lot_locked.wait(10)
            with pytest.raises(ValueError, match="Lot is being changed"):
                inventory.move_loose("SOURCE", "SKU", "DEST", 1, owner_id="OWNER", from_container="TOTE")
        finally:
            session.rollback()
        editor.result(timeout=10)
    session.remove()
    remaining = session.query(Inventory).one()
    assert (remaining.quantity, remaining.location_id, remaining.expiry_date) == (10, "SOURCE", date(2027, 6, 1))
