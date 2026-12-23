# ruff: noqa: F401, F811 -- imported pytest fixtures
"""Independent review tests for FULL serial mode (third review round).

Run with STOCK_POSTGRES_TESTS=1. Every table, trigger and function lives in the
disposable schema built by ``serial_db``. Tests marked xfail(strict=True) pin
a bug found in review.
"""

import os
import threading
import time

import pytest
from sqlalchemy import text

from Web.database import db
from Web.engine import packing
from Web.engine.counts import service as counts
from Web.engine.inventory import serials
from Web.engine.inventory import service as inventory
from Web.engine.tasks import serial_pick, service as tasks
from Web.models import Allocations, Inventory, Products
from tests.web.engine.inventory.test_serials_full_postgres import (
    complete, count, full_db, on_hand, pick_task, quantity, scan, serial_line, unserialised,
)
from tests.web.engine.inventory.test_serials_postgres import (
    PRODUCT, add_stock, allocate, serial_db, set_mode, status, stock_db, sweep,
)

pytestmark = pytest.mark.skipif(os.environ.get('STOCK_POSTGRES_TESTS') != '1', reason='isolated PostgreSQL tests')


def _pre_full_stock(session, quantity_on_hand, **kwargs):
    set_mode(session, 'NONE')
    row = add_stock(session, quantity_on_hand, **kwargs)
    set_mode(session, 'FULL')
    return row


# ---------------------------------------------------------------------------
# Lock order: count bucket locks against picks elsewhere
# ---------------------------------------------------------------------------

def test_full_count_and_full_pick_of_one_product_elsewhere_both_complete(full_db, monkeypatch):
    serial_line(full_db, 'C1', location='DEST')
    detail_id, _ = pick_task(full_db, serial_line(full_db, 'P1', location='SOURCE'))
    original = counts._build_expected_quantity_by_key
    started = threading.Event()

    def slow_snapshot(*args, **kwargs):
        result = original(*args, **kwargs)
        started.set()
        time.sleep(1.5)  # Hold the product's serial buckets and the location lock.
        return result

    monkeypatch.setattr(counts, '_build_expected_quantity_by_key', slow_snapshot)
    outcome = {}

    def run_count():
        try:
            outcome['count'] = count([scan('C1')], mode='COUNT')
        except Exception as error:
            outcome['count'] = error
            db.session.rollback()
        finally:
            db.session.remove()

    def run_pick():
        started.wait(10)
        try:
            outcome['pick'] = complete(detail_id, picked_serial='P1')
        except Exception as error:
            outcome['pick'] = error
            db.session.rollback()
        finally:
            db.session.remove()

    threads = [threading.Thread(target=run_count), threading.Thread(target=run_pick)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert not any(isinstance(value, Exception) for value in outcome.values()), outcome
    assert on_hand(full_db, 'P1')['P1'].location_id == 'DEST'


# ---------------------------------------------------------------------------
# Leaving FULL
# ---------------------------------------------------------------------------

def test_leaving_full_clears_a_picked_unit_and_carton_close_asks_for_it_again(full_db):
    detail_id, _ = pick_task(full_db, serial_line(full_db, 'P1', location='SOURCE'))
    tasks.complete_pick_step(detail_id, 7, 1, 'SOURCE', to_container_id='TOTE', picked_serial='P1')
    full_db.execute(text("UPDATE wms.products SET serial_capture = 'OUT' WHERE id = :id"), {'id': PRODUCT})
    full_db.commit()
    sweep(full_db)
    picked = full_db.query(Inventory).filter_by(product_id=PRODUCT, container_id='TOTE').one()
    assert picked.serial_number is None  # In a tote, not a packed carton.
    allocation = full_db.query(Allocations).filter_by(inventory_id=picked.id, status='COMMITTED').one()
    request = dict(source_container_id='TOTE', destination_id='DEST',
                   moves=[dict(allocation_id=allocation.id, quantity=1)])
    with pytest.raises(ValueError, match='expected 1, got 0'):
        packing.close_carton('CARTON', None, request)
    full_db.rollback()
    request['moves'][0]['serial_numbers'] = ['p1']
    packing.close_carton('CARTON', None, request)
    assert serials.serial_status(PRODUCT, 'P1')['container_id'] == 'CARTON'


def test_leaving_full_during_an_in_flight_stamping_pick_leaves_no_loose_serial(full_db, monkeypatch):
    row = _pre_full_stock(full_db, 2, container=None)
    detail_id, _ = pick_task(full_db, row, 1)
    original = serial_pick.move_detail_units
    planned = threading.Event()
    switched = threading.Event()

    def pause_before_move(*args, **kwargs):
        planned.set()
        switched.wait(10)
        return original(*args, **kwargs)

    monkeypatch.setattr(serial_pick, 'move_detail_units', pause_before_move)
    outcome = {}

    def run_pick():
        try:
            outcome['pick'] = complete(detail_id, picked_serial='NEW1')
        except Exception as error:
            outcome['pick'] = error
            db.session.rollback()
        finally:
            db.session.remove()

    def run_switch():
        planned.wait(10)
        try:
            db.session.execute(text("UPDATE wms.products SET serial_capture = 'NONE' WHERE id = :id"), {'id': PRODUCT})
            db.session.commit()
            outcome['switch'] = 'ok'
        except Exception as error:
            outcome['switch'] = error
            db.session.rollback()
        finally:
            switched.set()
            db.session.remove()

    threads = [threading.Thread(target=run_pick), threading.Thread(target=run_switch)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert outcome.get('switch') == 'ok', outcome
    full_db.expire_all()
    assert full_db.get(Products, PRODUCT).serial_capture == 'NONE'
    sweep(full_db)  # The scheduled sweep picks up a stamp that committed around the switch.
    # Spec: out of FULL, serials stay only on lines in packed cartons. Either the
    # pick is refused (mode changed) or its stamped line must not keep the serial.
    loose = [
        line for line in full_db.query(Inventory).filter(
            Inventory.product_id == PRODUCT, Inventory.serial_number.isnot(None),
        )
        if serials.packed_carton_holding(full_db, line.container_id) is None
    ]
    assert loose == [], [(line.serial_number, line.container_id) for line in loose]


# ---------------------------------------------------------------------------
# Counts
# ---------------------------------------------------------------------------

def test_full_count_with_unlabelled_zero_and_every_serial_scanned_matches(full_db):
    serial_line(full_db, 'S1', location='DEST')
    serial_line(full_db, 'S2', location='DEST')
    result = count([scan('S1'), scan('s2'), quantity(0, unlabelled=True)], mode='COUNT')
    assert [row for row in result['results'] if int(row['variance_quantity']) != 0] == []
    assert set(on_hand(full_db)) == {'S1', 'S2'}


def test_full_count_quantity_line_without_unlabelled_flag_is_rejected_cleanly(full_db):
    _pre_full_stock(full_db, 2, location='DEST', container=None)
    with pytest.raises(counts.CountSubmissionValidationError, match='unlabelled'):
        count([quantity(2)], mode='COUNT')
    full_db.rollback()
    assert unserialised(full_db, 'DEST') == 2


def test_full_pick_of_stock_without_serial_then_pack_stamps_at_close(full_db):
    row = _pre_full_stock(full_db, 1)
    detail_id, alloc_id = pick_task(full_db, row, 1)
    tasks.complete_pick_step(detail_id, 7, 1, 'SOURCE', to_container_id='TOTE')
    full_db.expire_all()
    picked = full_db.query(Inventory).filter_by(product_id=PRODUCT, container_id='TOTE').one()
    assert picked.serial_number is None
    allocation = full_db.query(Allocations).filter_by(inventory_id=picked.id, status='COMMITTED').one()
    packing.close_carton('CARTON', None, dict(
        source_container_id='TOTE', destination_id='DEST',
        moves=[dict(allocation_id=allocation.id, quantity=1, serial_numbers=['Z1'])],
    ))
    assert serials.serial_status(PRODUCT, 'Z1')['status'] == serials.STATUS_ON_HAND


# ---------------------------------------------------------------------------
# Structured carton-close errors
# ---------------------------------------------------------------------------

def test_carton_close_move_index_points_at_the_move_as_sent(serial_db):
    set_mode(serial_db, 'OUT')
    row = add_stock(serial_db, 2)
    first = allocate(serial_db, row, 1)
    second = allocate(serial_db, row, 1)
    add_stock(serial_db, 1, location='DEST', container=None, serial='DUP')  # Already on hand.
    sent_moves = [
        dict(allocation_id=second, quantity=1, serial_numbers=['NEW1']),
        dict(allocation_id=first, quantity=1, serial_numbers=['DUP']),
    ]
    with pytest.raises(serials.SerialValidationError) as raised:
        packing.close_carton('CARTON', None, dict(source_container_id='TOTE', destination_id='DEST', moves=sent_moves))
    serial_db.rollback()
    entry = next(e for e in raised.value.serial_errors if e.get('allocation_id') == first)
    # The GUI (serialErrorTargets) and API clients read move_index as a position
    # in the moves they sent; here it is the sorted position (0), so the GUI asks
    # to rescan NEW1 instead of DUP.
    assert entry['move_index'] == 1, entry
