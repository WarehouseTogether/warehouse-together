# ruff: noqa: F401, F811 -- imported pytest fixtures
"""Independent review tests for serial tracking (phase A).

Run with STOCK_POSTGRES_TESTS=1. Every table lives in a disposable schema
created by the ``serial_db`` fixture; no business data is read or written.
Tests marked xfail(strict=True) pin a bug found in review.
"""

import os
import threading
import time

import pytest
from sqlalchemy import func, text
from sqlalchemy.exc import IntegrityError

from Web.database import db
from Web.engine.counts import service as counts
from Web.engine.inventory import serials
from Web.engine.inventory import service as inventory
from Web.engine.receiving import service as receiving
from Web.engine.shipping import service as shipping
from Web.models import Allocations, Inventory, InventoryTransactionLog, Locations, Products, Receipts
from tests.web.engine.inventory.test_serials_postgres import (
    PRODUCT, add_stock, allocate, close, packed_carton, received_in_out_stock, serial_db, set_mode, status,
    stock_db, write_off,
)

pytestmark = pytest.mark.skipif(os.environ.get('STOCK_POSTGRES_TESTS') != '1', reason='isolated PostgreSQL tests')


def found(serial_numbers, location='SOURCE', container=None, **overrides):
    return write_off(
        serial_numbers, quantity=len(serial_numbers), reason_code='FOUND', location_id=location,
        container_id=container, **overrides,
    )


def lines_for(session, *serial_values):
    session.expire_all()
    return session.query(Inventory).filter(
        Inventory.product_id == PRODUCT, Inventory.serial_number.in_(serial_values),
    ).all()


# ---------------------------------------------------------------------------
# Case folding: Python serial_key() vs PostgreSQL upper() under C collation
# ---------------------------------------------------------------------------

# BUG-4 decision: serials are printable ASCII only, so Python and PostgreSQL
# upper() agree. Non-ASCII serials are rejected by normalisation and the database.

@pytest.mark.parametrize('serial', ['é1', 'ß1', 'ǆ1'])
def test_serial_key_matches_the_database_unique_key(serial_db, serial):
    with pytest.raises(serials.SerialError, match='ASCII'):
        serials.normalise_serial(serial)
    ascii_serial = 'aZ-1 ~'
    database_key = serial_db.execute(text('SELECT upper(:serial)'), {'serial': ascii_serial}).scalar()
    assert serials.serial_key(ascii_serial) == database_key


def test_non_ascii_case_variants_are_one_serial(serial_db):
    set_mode(serial_db, 'FULL')
    with pytest.raises(ValueError, match='ASCII'):
        found(['é1'])
    serial_db.rollback()
    # Nor can another writer put one on a line directly.
    add = Inventory(product_id=PRODUCT, owner_id='OWNER', quantity=1, location_id='DEST', serial_number='é1')
    serial_db.add(add)
    with pytest.raises(IntegrityError, match='ck_inventory_serial_number_ascii'):
        serial_db.commit()
    serial_db.rollback()


def test_sharp_s_receipt_key_does_not_match_another_serial(serial_db):
    set_mode(serial_db, 'IN')
    with pytest.raises(ValueError, match='ASCII'):
        receiving.receive(PRODUCT, owner_id='OWNER', quantity=1, location='SOURCE', serial_numbers=['ß1'])
    serial_db.rollback()
    assert status('SS1') == serials.STATUS_UNKNOWN


def test_ascii_case_variants_are_one_serial(serial_db):
    set_mode(serial_db, 'FULL')
    found(['ab1'])
    with pytest.raises(ValueError, match='already on hand'):
        found(['AB1'], location='DEST')
    assert serials.serial_status(PRODUCT, 'AB1')['status'] == serials.STATUS_ON_HAND


# ---------------------------------------------------------------------------
# Concurrency
# ---------------------------------------------------------------------------

def _run_concurrently(first, second, *, hold_seconds=1.5):
    """Run ``first`` in a transaction held open while ``second`` runs, then commit ``first``."""
    outcome = {}
    started = threading.Event()

    def run_first():
        try:
            outcome['first'] = first()
            started.set()
            time.sleep(hold_seconds)
            db.session.commit()
        except Exception as error:  # pragma: no cover - reported via outcome
            outcome['first_error'] = error
            started.set()
            db.session.rollback()
        finally:
            db.session.remove()

    def run_second():
        started.wait(10)
        try:
            outcome['second'] = second()
        except Exception as error:
            outcome['second_error'] = error
            db.session.rollback()
        finally:
            db.session.remove()

    threads = [threading.Thread(target=run_first), threading.Thread(target=run_second)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    return outcome


def test_concurrent_found_stock_of_one_serial_is_a_clean_rejection(serial_db):
    set_mode(serial_db, 'FULL')
    outcome = _run_concurrently(
        lambda: found(['RACE1'], location='SOURCE', auto_commit=False),
        lambda: found(['RACE1'], location='DEST'),
    )
    assert 'first_error' not in outcome, outcome
    assert serial_db.query(Inventory).filter_by(serial_number='RACE1').count() == 1
    error = outcome.get('second_error')
    assert error is not None
    # The API maps ValueError to 400; anything else is an unhandled 500.
    assert isinstance(error, ValueError), repr(error)


def test_concurrent_receipts_of_one_serial_warn_on_the_second(serial_db):
    set_mode(serial_db, 'IN')
    outcome = _run_concurrently(
        lambda: receiving.receive(PRODUCT, owner_id='OWNER', quantity=1, location='SOURCE',
                                  serial_numbers=['DUP1'], commit=False).id,
        lambda: receiving.receive(PRODUCT, owner_id='OWNER', quantity=1, location='DEST',
                                  serial_numbers=['DUP1']).id,
    )
    assert 'first_error' not in outcome and 'second_error' not in outcome, outcome
    serial_db.expire_all()
    second = serial_db.get(Receipts, outcome['second'])
    # Sequentially the second receipt carries an IN_WAREHOUSE warning
    # (test_in_receipt_records_serials_and_status); concurrently it does not.
    assert second.received_attributes.get('serial_warnings'), second.received_attributes


# ---------------------------------------------------------------------------
# IN_OUT status check and adjustments
# ---------------------------------------------------------------------------

def test_in_out_found_stock_does_not_disable_the_carton_close_block(serial_db):
    row = received_in_out_stock(serial_db, 2, ['R1', 'R2'])
    # Found stock records each serial arriving, so its serials are known.
    found(['F1'], location='DEST')
    assert status('F1') == serials.STATUS_IN_WAREHOUSE
    allocation = allocate(serial_db, row, 1)
    with pytest.raises(serials.SerialStatusBlocked):
        close('CARTON', (allocation, 1, ['NEVER-SEEN']))


def test_in_out_close_blocks_once_unserialised_stock_has_gone(serial_db):
    row = received_in_out_stock(serial_db, 2, ['R1', 'R2'])
    allocation = allocate(serial_db, row, 1)
    with pytest.raises(serials.SerialStatusBlocked):
        close('CARTON', (allocation, 1, ['NEVER-SEEN']))


def test_in_out_suspense_stock_from_a_count_can_be_resolved(serial_db):
    received_in_out_stock(serial_db, 3, ['R1', 'R2', 'R3'])
    set_mode(serial_db, 'IN_OUT')
    counts.submit_location_count(
        location_id='SOURCE', counted_by_user_id=1, count_mode='COUNT', reason_code='COUNT',
        lines=[{'product_id': PRODUCT, 'owner_id': 'OWNER', 'container_id': 'TOTE', 'counted_quantity': 2}],
    )
    suspense = serial_db.query(Inventory).filter_by(location_id='SUSPENSE', product_id=PRODUCT).one()
    assert suspense.quantity == 1
    # The same request the suspense_resolve page sends: which serial is missing is unknown.
    inventory.adjust_inventory(
        product_id=PRODUCT, location_id='SUSPENSE', owner_id='OWNER', quantity_change=-1, expected_quantity=1,
        inventory_id=suspense.id, reason_code='WRITE_OFF', reconciliation_mode='DIRECT', selection_mode='STRICT',
        receipt_id=suspense.receipt_id,
    )


def test_unpick_then_repack_then_ship_and_return_follow_the_status_rules(serial_db):
    row = received_in_out_stock(serial_db, 2, ['R1', 'R2'])
    allocation = allocate(serial_db, row, 1)
    close('CARTON', (allocation, 1, ['R1']))
    assert status('R1') == serials.STATUS_ON_HAND
    packed = serial_db.query(Allocations).filter_by(status='COMMITTED').one()
    # Unpicking packed stock is an explicit committed release.
    inventory.release_allocations(serial_db, [(packed, None)], allow_committed=True)
    serial_db.commit()
    assert status('R1') == serials.STATUS_IN_WAREHOUSE
    assert not lines_for(serial_db, 'R1')
    # Move the unpicked unit back to the tote and pack it again with the same serial.
    inventory.move_loose('DEST', PRODUCT, 'SOURCE', 1, from_container='CARTON', to_container='TOTE')
    inventory.merge_inventory_records('SOURCE')
    tote = serial_db.query(Inventory).filter_by(container_id='TOTE', product_id=PRODUCT).one()
    assert tote.quantity == 2
    again = allocate(serial_db, tote, 1)
    close('CARTON-2', (again, 1, ['r1']))
    assert serials.serial_status(PRODUCT, 'R1')['container_id'] == 'CARTON-2'
    shipping.add_lines_from_containers('SHIP', container_ids=['CARTON-2'])
    shipping.ship_outbound_shipment('SHIP')
    assert status('R1') == serials.STATUS_SHIPPED
    receiving.receive(PRODUCT, owner_id='OWNER', quantity=1, location='DEST', serial_numbers=['R1'])
    assert status('R1') == serials.STATUS_IN_WAREHOUSE


def test_write_off_then_found_then_pack_follow_the_status_rules(serial_db):
    row = received_in_out_stock(serial_db, 3, ['R1', 'R2', 'R3'])
    write_off(['R1'])
    assert status('R1') == serials.STATUS_REMOVED
    found(['R1'], location='SOURCE', container='TOTE')
    assert status('R1') == serials.STATUS_IN_WAREHOUSE
    serial_db.expire_all()
    tote = serial_db.query(Inventory).filter(
        Inventory.container_id == 'TOTE', Inventory.product_id == PRODUCT, Inventory.quantity > 0,
    ).order_by(Inventory.id).first()
    allocation = allocate(serial_db, tote, 1)
    close('CARTON', (allocation, 1, ['R1']))
    assert status('R1') == serials.STATUS_ON_HAND


def test_packed_serial_cannot_be_written_off_or_counted_away(serial_db):
    packed_carton(serial_db, mode='IN_OUT', found=('A1',))
    with pytest.raises(ValueError, match='allocated|not at location|picked or packed'):
        write_off(['A1'], location_id='DEST', container_id='CARTON')
    serial_db.rollback()
    assert lines_for(serial_db, 'A1')


def test_carton_close_replay_with_serials_is_idempotent_and_detects_changes(serial_db):
    set_mode(serial_db, 'OUT')
    row = add_stock(serial_db, 2)
    allocation = allocate(serial_db, row, 2)
    first = close('CARTON', (allocation, 2, ['A1', 'A2']))
    assert close('CARTON', (allocation, 2, ['A1', 'A2'])).id == first.id
    assert serial_db.query(Inventory).filter_by(container_id='CARTON').count() == 2
    from Web.engine.packing import CartonCloseConflict
    with pytest.raises(CartonCloseConflict):
        close('CARTON', (allocation, 2, ['A1', 'B2']))


def test_ship_snapshot_uses_the_line_serial_after_mode_change_to_none(serial_db):
    packed_carton(serial_db, mode='IN_OUT', found=('A1', 'A2'))
    set_mode(serial_db, 'NONE')
    shipping.add_lines_from_containers('SHIP', container_ids=['CARTON'])
    shipping.ship_outbound_shipment('SHIP')
    assert status('A1') == serials.STATUS_SHIPPED
    # Shipping must not record the serial as removed (a non-SHIPMENT negative change).
    log = serial_db.query(InventoryTransactionLog).filter(
        InventoryTransactionLog.serial_number == 'A1', InventoryTransactionLog.quantity_change < 0,
    ).all()
    assert {entry.change_type for entry in log} <= {'SHIPMENT'}


# ---------------------------------------------------------------------------
# Counts of locations holding packed serial cartons
# ---------------------------------------------------------------------------

def test_quantity_count_of_a_packed_serial_carton_still_matches(serial_db):
    packed_carton(serial_db, mode='OUT', found=('A1', 'A2'))
    # The handset location count (Stock/location_count.py) submits quantities per
    # container and never asks for serials; before serial tracking this matched.
    result = counts.submit_location_count(
        location_id='DEST', counted_by_user_id=1, count_mode='COUNT_CHECK', create_task_if_missing=False,
        lines=[{'product_id': PRODUCT, 'owner_id': 'OWNER', 'container_id': 'CARTON', 'counted_quantity': 2}],
    )
    variances = [row for row in result['results'] if int(row['variance_quantity']) != 0]
    assert variances == []


def test_committing_count_of_a_location_with_a_packed_serial_carton_posts(serial_db):
    packed_carton(serial_db, mode='OUT', found=('A1', 'A2'))
    counts.submit_location_count(
        location_id='DEST', counted_by_user_id=1, count_mode='COUNT', reason_code='COUNT',
        lines=[{'product_id': PRODUCT, 'owner_id': 'OWNER', 'container_id': 'CARTON', 'counted_quantity': 2}],
    )
    assert sorted(row.serial_number for row in lines_for(serial_db, 'A1', 'A2')) == ['A1', 'A2']


def test_quantity_count_shortfall_posts_only_from_stock_without_serials(serial_db):
    packed_carton(serial_db, mode='OUT', found=('A1', 'A2'))
    # One unserialised unit sits in the same carton key (e.g. packed before OUT).
    add_stock(serial_db, 1, location='DEST', container='CARTON')
    counts.submit_location_count(
        location_id='DEST', counted_by_user_id=1, count_mode='COUNT', reason_code='COUNT',
        lines=[{'product_id': PRODUCT, 'owner_id': 'OWNER', 'container_id': 'CARTON', 'counted_quantity': 2}],
    )
    assert sorted(row.serial_number for row in lines_for(serial_db, 'A1', 'A2')) == ['A1', 'A2']
    assert serial_db.query(Inventory).filter_by(location_id='SUSPENSE', product_id=PRODUCT).one().quantity == 1


def test_quantity_count_shortfall_beyond_unserialised_stock_is_a_conflict(serial_db):
    packed_carton(serial_db, mode='OUT', found=('A1', 'A2'))
    with pytest.raises(counts.CountSubmissionConflictError, match='count this location by serial'):
        counts.submit_location_count(
            location_id='DEST', counted_by_user_id=1, count_mode='COUNT', reason_code='COUNT',
            lines=[{'product_id': PRODUCT, 'owner_id': 'OWNER', 'container_id': 'CARTON', 'counted_quantity': 1}],
        )
    serial_db.rollback()
    assert sorted(row.serial_number for row in lines_for(serial_db, 'A1', 'A2')) == ['A1', 'A2']


# ---------------------------------------------------------------------------
# Second review: the fixes
# ---------------------------------------------------------------------------

def test_in_to_in_out_switch_warns_for_units_received_without_serials(serial_db):
    set_mode(serial_db, 'IN')
    before_in = add_stock(serial_db, 1)  # Received before IN: its serial was never recorded.
    receipt = receiving.receive(PRODUCT, owner_id='OWNER', quantity=3, location='SOURCE', container='TOTE',
                                serial_numbers=['R1', 'R2', 'R3'])
    received = serial_db.query(Inventory).filter_by(receipt_id=receipt.id).one()
    # IN does not capture serials on the way out, so the shipment names none.
    close('CARTON', (allocate(serial_db, received, 3), 3, None))
    shipping.add_lines_from_containers('SHIP', container_ids=['CARTON'])
    shipping.ship_outbound_shipment('SHIP')
    set_mode(serial_db, 'IN_OUT')
    # Spec (mode changes, "Into IN_OUT"): warn instead of blocking while stock
    # received without serials is on hand. The one unit on hand is such stock.
    carton = close('CARTON-2', (allocate(serial_db, before_in, 1), 1, ['X9']))
    assert carton.packing_close['serial_warnings'][0]['serial_number'] == 'X9'


def test_receipt_serial_locks_are_bounded(serial_db):
    set_mode(serial_db, 'IN')
    receiving.receive(PRODUCT, owner_id='OWNER', quantity=100, location='SOURCE',
                      serial_numbers=[f'L{n:04d}' for n in range(100)], commit=False)
    held = serial_db.execute(text(
        "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND pid = pg_backend_pid()"
    )).scalar()
    budget = int(serial_db.execute(text('SHOW max_locks_per_transaction')).scalar())
    serial_db.rollback()
    # The shared lock table holds max_locks_per_transaction x max_connections
    # entries for the whole server (64 x 100 here); one receipt must not scale into it.
    assert held <= budget, f'{held} advisory locks held for one 100-serial receipt'
