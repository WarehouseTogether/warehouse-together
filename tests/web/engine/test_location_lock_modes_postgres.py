"""Location lock modes: stock writers share a location, whole-location work excludes them.

Run with STOCK_POSTGRES_TESTS=1. Each test uses a disposable schema.
"""
import os
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from sqlalchemy import text

from Web.database import db
from Web.engine.inventory import service as inventory
from Web.engine.inventory.locking import LockContentionError, lock_locations
from Web.models import Allocations, Containers, Inventory, Locations, LocationTypes
from tests.web.engine.test_stock_regressions_postgres import queue_row, stock_db  # noqa: F401

pytestmark = pytest.mark.skipif(os.environ.get("STOCK_POSTGRES_TESTS") != "1", reason="isolated PostgreSQL tests")


def allocated_row(session, container_id, quantity=2):
    session.add(Containers(id=container_id))
    session.flush()
    row = Inventory(product_id="SKU", owner_id="OWNER", quantity=quantity, location_id="SOURCE",
                    container_id=container_id)
    session.add(row)
    session.flush()
    allocation = Allocations(inventory_id=row.id, orderline_id="OL", quantity=quantity, status="ALLOCATED",
                             allocation_queue_id=queue_row(session, "OL", row.product_id, row.owner_id))
    session.add(allocation)
    session.commit()
    return allocation.id


def hold_in_other_transaction(work, release: Event, holding: Event):
    """Run ``work`` in this thread's own session and keep its locks until ``release``."""
    session = db.session
    try:
        work(session)
        holding.set()
        release.wait(10)
    finally:
        session.rollback()
        db.session.remove()


def test_moves_into_the_same_location_run_at_once(stock_db):
    first = allocated_row(stock_db, "TOTE-A")
    second = allocated_row(stock_db, "TOTE-B")
    release, holding = Event(), Event()

    def move_first(_session):
        inventory.move_allocated(first, 2, "DEST", auto_commit=False)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(hold_in_other_transaction, move_first, release, holding)
        try:
            assert holding.wait(5)
            # The first move holds SOURCE and DEST until it commits; this one
            # shares them instead of being refused.
            started = time.monotonic()
            result = inventory.move_allocated(second, 2, "DEST", auto_commit=False)
            assert time.monotonic() - started < 0.25
            assert result["moved_quantity"] == 2
            stock_db.commit()
        finally:
            release.set()
            future.result(timeout=10)
    moved = stock_db.get(Inventory, stock_db.get(Allocations, second).inventory_id)
    assert moved.location_id == "DEST"


def test_a_count_holding_the_location_makes_moves_wait_briefly_then_refuse(stock_db):
    allocation = allocated_row(stock_db, "TOTE-A")
    release, holding = Event(), Event()

    def count_lock(session):
        # As submit_location_count does: the counted location, exclusively.
        session.query(Locations).filter(Locations.id == "DEST").with_for_update().one()

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(hold_in_other_transaction, count_lock, release, holding)
        try:
            assert holding.wait(5)
            started = time.monotonic()
            with pytest.raises(LockContentionError, match="another operation"):
                inventory.move_allocated(allocation, 2, "DEST", auto_commit=False)
            waited = time.monotonic() - started
            # It queued for the bounded wait rather than failing at once, and
            # gave up well before the deadlock detector would.
            assert 0.25 <= waited < 1.0
        finally:
            release.set()
            future.result(timeout=10)
    stock_db.rollback()
    assert stock_db.query(Inventory).filter_by(container_id="TOTE-A").one().location_id == "SOURCE"


def test_a_move_finishing_within_the_wait_lets_the_next_one_through(stock_db):
    allocation = allocated_row(stock_db, "TOTE-A")
    release, holding = Event(), Event()

    def count_lock(session):
        session.query(Locations).filter(Locations.id == "DEST").with_for_update().one()

    with ThreadPoolExecutor(max_workers=2) as pool:
        future = pool.submit(hold_in_other_transaction, count_lock, release, holding)
        assert holding.wait(5)
        # The count commits 100 ms in, inside the move's bounded wait.
        pool.submit(lambda: (time.sleep(0.1), release.set()))
        result = inventory.move_allocated(allocation, 2, "DEST", auto_commit=False)
        future.result(timeout=10)
    assert result["moved_quantity"] == 2
    stock_db.commit()


def test_bounded_wait_restores_the_session_lock_timeout(stock_db):
    before = stock_db.execute(text("SHOW lock_timeout")).scalar()
    lock_locations(stock_db, ["SOURCE", "DEST"], nowait=True)
    assert stock_db.execute(text("SHOW lock_timeout")).scalar() == before
    stock_db.rollback()


def test_exclusive_mode_still_excludes_writers(stock_db):
    release, holding = Event(), Event()

    def writer(session):
        lock_locations(session, ["DEST"])

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(hold_in_other_transaction, writer, release, holding)
        try:
            assert holding.wait(5)
            with pytest.raises(LockContentionError):
                lock_locations(stock_db, ["DEST"], nowait=True, exclusive=True)
        finally:
            release.set()
            future.result(timeout=10)
    stock_db.rollback()


def test_merge_skips_rows_another_transaction_holds(stock_db):
    stock_db.add(LocationTypes(id="MERGING", merge_inventory_entries=True))
    stock_db.flush()
    stock_db.add(Locations(id="FACE", location_type_id="MERGING"))
    stock_db.flush()
    rows = [Inventory(product_id="OTHER", owner_id="OWNER", quantity=1, location_id="FACE") for _ in range(3)]
    stock_db.add_all(rows)
    stock_db.commit()
    held_id = rows[0].id
    release, holding = Event(), Event()

    def hold_row(session):
        session.query(Inventory).filter(Inventory.id == held_id).with_for_update().one()

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(hold_in_other_transaction, hold_row, release, holding)
        try:
            assert holding.wait(5)
            started = time.monotonic()
            inventory.merge_inventory_records("FACE")
            assert time.monotonic() - started < 0.5
        finally:
            release.set()
            future.result(timeout=10)
    quantities = sorted((row.id == held_id, row.quantity) for row in stock_db.query(Inventory).filter_by(location_id="FACE"))
    # The two free rows merged; the held row was left for the next merge.
    assert quantities == [(False, 2), (True, 1)]
