# ruff: noqa: F401, F811 -- imported pytest fixtures
"""FULL serial mode: receiving, adjustments, picking, counts and mode changes.

Run with STOCK_POSTGRES_TESTS=1. Every table, trigger and function lives in the
disposable schema built by ``serial_db``; no business data is read or written.
"""

import os
import threading
import time

import pytest
from sqlalchemy import func, text
from sqlalchemy.schema import CreateTable

from Web.database import db
from Web.engine.counts import service as counts
from Web.engine.inventory import serials
from Web.engine.inventory import service as inventory
from Web.engine.receiving import service as receiving
from Web.engine.tasks import serial_pick, service as tasks, swap
from Web.models import (
    AllocationQueue, Allocations, Containers, CountResult, InboundShipmentLine, InboundShipments, Inventory, InventoryTransactionLog,
    Orderlines, Products, Receipts, TaskDetail, TaskHeader, WarehouseEvent,
)
from tests.web.engine.inventory.test_serials_postgres import (
    PRODUCT, add_stock, allocate, queue_row, serial_db, set_mode, status, stock_db, sweep, write_off,
)
from tests.web.engine.test_serial_review_postgres import _run_concurrently, found

pytestmark = pytest.mark.skipif(os.environ.get('STOCK_POSTGRES_TESTS') != '1', reason='isolated PostgreSQL tests')


@pytest.fixture
def full_db(serial_db, monkeypatch):
    with serial_db.get_bind().begin() as connection:
        for model in (WarehouseEvent,):  # serial_db creates allocation_queue
            connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
    monkeypatch.setattr(tasks, 'recompute_for_tasks', lambda *_args: None)
    serial_db.add(Orderlines(id='OL-SER2', order_id='ORDER', product_id=PRODUCT, owner_id='OWNER',
                             ordered_quantity=10, fulfilment_quantity=10))
    serial_db.commit()
    set_mode(serial_db, 'FULL')
    return serial_db


def serial_line(session, serial, *, location='SOURCE', container=None):
    return add_stock(session, 1, location=location, container=container, serial=serial)


def on_hand(session, *serial_values):
    session.expire_all()
    rows = session.query(Inventory).filter(Inventory.product_id == PRODUCT, Inventory.quantity > 0)
    if serial_values:
        rows = rows.filter(func.upper(Inventory.serial_number).in_([s.upper() for s in serial_values]))
    return {row.serial_number: row for row in rows}


def unserialised(session, location):
    session.expire_all()
    return int(session.query(func.coalesce(func.sum(Inventory.quantity), 0)).filter(
        Inventory.product_id == PRODUCT, Inventory.location_id == location, Inventory.serial_number.is_(None),
    ).scalar())


# ---------------------------------------------------------------------------
# Receiving
# ---------------------------------------------------------------------------

def test_full_receipt_makes_one_line_per_serial(full_db):
    receipt = receiving.receive(PRODUCT, owner_id='OWNER', quantity=3, location='SOURCE', container='TOTE',
                                serial_numbers=['a1', '(01)09506000134352(21)A2', 'a3'])
    attributes = full_db.get(Receipts, receipt.id).received_attributes
    assert (attributes['serial_numbers'], attributes['serial_keys']) == (['a1', 'A2', 'a3'], ['A1', 'A2', 'A3'])
    # Sorted here because databases order upper and lower case differently.
    rows = sorted(full_db.query(Inventory).filter_by(receipt_id=receipt.id), key=lambda row: row.serial_number)
    assert [(row.serial_number, row.quantity, row.container_id, row.condition_code) for row in rows] == [
        ('A2', 1, 'TOTE', 'GOOD'), ('a1', 1, 'TOTE', 'GOOD'), ('a3', 1, 'TOTE', 'GOOD'),
    ]
    assert serials.serial_status(PRODUCT, 'A1')['decided_by']['inventory_id'] == rows[1].id
    arrivals = full_db.query(InventoryTransactionLog).filter(
        InventoryTransactionLog.serial_number.isnot(None), InventoryTransactionLog.change_type == 'RECEIPT',
    ).count()
    assert arrivals == 3


def test_full_receipt_rejects_serials_on_hand_and_wrong_counts(full_db):
    serial_line(full_db, 'S1', location='DEST')
    with pytest.raises(ValueError, match='already on hand'):
        receiving.receive(PRODUCT, owner_id='OWNER', quantity=1, location='SOURCE', serial_numbers=['s1'])
    full_db.rollback()
    with pytest.raises(ValueError, match='expected 2, got 1'):
        receiving.receive(PRODUCT, owner_id='OWNER', quantity=2, location='SOURCE', serial_numbers=['S2'])
    full_db.rollback()
    assert full_db.query(Receipts).count() == 0


def test_full_asn_receipt_compares_pre_advice_and_makes_serial_lines(full_db):
    full_db.add(InboundShipments(id='ASN', client_id='CLIENT', status='OPEN'))
    full_db.flush()
    full_db.add(InboundShipmentLine(
        id='ASN-1', inbound_shipment_id='ASN', product_id=PRODUCT, owner_id='OWNER', expected_quantity=2,
        container_number='PALLET', expected_attributes={'serial_numbers': ['S1', 'S2']},
    ))
    full_db.commit()
    with pytest.raises(ValueError, match='not pre-advised.*S3'):
        receiving.receive_asn_container(container='PALLET', location='SOURCE', lines=[
            {'shipment_line_id': 'ASN-1', 'quantity': 2, 'serial_numbers': ['s1', 'S3']},
        ])
    full_db.rollback()
    receipts = receiving.receive_asn_container(container='PALLET', location='SOURCE', lines=[
        {'shipment_line_id': 'ASN-1', 'quantity': 2, 'serial_numbers': ['s2', 'S1']},
    ])
    rows = full_db.query(Inventory).filter_by(receipt_id=receipts[0].id).all()
    assert sorted((row.serial_number, row.container_id) for row in rows) == [('S1', 'PALLET'), ('s2', 'PALLET')]


def test_concurrent_full_receipts_of_one_serial_leave_one_line(full_db):
    outcome = _run_concurrently(
        lambda: receiving.receive(PRODUCT, owner_id='OWNER', quantity=1, location='SOURCE',
                                  serial_numbers=['DUP1'], commit=False).id,
        lambda: receiving.receive(PRODUCT, owner_id='OWNER', quantity=1, location='DEST',
                                  serial_numbers=['dup1']).id,
    )
    assert 'first_error' not in outcome, outcome
    # The second receipt waited on the serial lock, then saw the serial on hand.
    assert isinstance(outcome.get('second_error'), ValueError), outcome
    assert 'already on hand' in str(outcome['second_error'])
    full_db.expire_all()
    assert full_db.query(Inventory).filter(func.upper(Inventory.serial_number) == 'DUP1').count() == 1


# ---------------------------------------------------------------------------
# Adjustments
# ---------------------------------------------------------------------------

def test_full_write_off_names_serial_lines_and_rejects_bare_quantities(full_db):
    found(['W1', 'W2'], container='TOTE')
    with pytest.raises(ValueError, match='records serials on write-offs'):
        write_off(None, quantity=-1)
    full_db.rollback()
    result = write_off(['w1'])
    assert result['serial_numbers'] == ['w1']
    assert set(on_hand(full_db)) == {'W2'}
    assert status('W1') == serials.STATUS_REMOVED


def test_full_write_off_stamps_stock_from_before_the_switch(full_db):
    set_mode(full_db, 'NONE')
    add_stock(full_db, 3)
    set_mode(full_db, 'FULL')
    write_off(['P1'])
    assert unserialised(full_db, 'SOURCE') == 2
    entries = full_db.query(InventoryTransactionLog).filter(InventoryTransactionLog.serial_number == 'P1').all()
    assert sorted(entry.quantity_change for entry in entries) == [-1, 1]
    assert status('P1') == serials.STATUS_REMOVED


def test_full_found_stock_makes_serial_lines(full_db):
    found(['F1', 'F2'], location='DEST', container=None)
    assert {serial: row.location_id for serial, row in on_hand(full_db).items()} == {'F1': 'DEST', 'F2': 'DEST'}


def test_full_reconciliation_that_would_drive_suspense_negative_is_rejected(full_db):
    restore = dict(product_id=PRODUCT, location_id='DEST', owner_id='OWNER', quantity_change=2, reason_code='FOUND',
                   reconciliation_mode='SUSPEND', selection_mode='FIFO')
    with pytest.raises(ValueError, match='tracks every unit by serial'):
        inventory.adjust_inventory(**restore)
    full_db.rollback()
    add_stock(full_db, 2, location='SUSPENSE', container=None)
    # Restoring unserialised units that suspense holds is a move and needs no serials.
    inventory.adjust_inventory(**restore)
    assert unserialised(full_db, 'DEST') == 2
    assert unserialised(full_db, 'SUSPENSE') == 0


# ---------------------------------------------------------------------------
# Picking
# ---------------------------------------------------------------------------

def pick_task(session, row, quantity=1, *, orderline='OL-SER', header=None):
    if header is None:
        header = TaskHeader(task_type='PICK', status='IN_PROGRESS', user_id=7)
        session.add(header)
        session.flush()
    allocation = Allocations(inventory_id=row.id, orderline_id=orderline, quantity=quantity, status='ALLOCATED',
                             allocation_type='Order',
                             allocation_queue_id=queue_row(session, orderline, row.product_id, row.owner_id))
    session.add(allocation)
    session.flush()
    sequence = 1 + session.query(func.count(TaskDetail.id)).filter_by(task_header_id=header.id).scalar()
    detail = TaskDetail(
        task_header_id=header.id, sequence=sequence, status='RELEASED', product_id=PRODUCT,
        planned_quantity=quantity, actual_quantity=0, allocation_id=allocation.id, orderline_id=orderline,
        from_location_id=row.location_id, from_container_id=row.container_id, to_location_id='DEST',
    )
    session.add(detail)
    session.commit()
    return detail.id, allocation.id


def complete(detail_id, quantity=1, **kwargs):
    return tasks.complete_pick_step(detail_id, 7, quantity, 'DEST', to_container_id='PICKTOTE', **kwargs)


def allocated_line(session, allocation_id):
    session.expire_all()
    return session.get(Inventory, session.get(Allocations, allocation_id).inventory_id)


def test_full_pick_confirms_the_allocated_serial(full_db):
    detail_id, alloc_id = pick_task(full_db, serial_line(full_db, 'S1'))
    serial_line(full_db, 'S2')
    result = complete(detail_id, picked_serial='s1')
    assert result['detail_status'] == 'COMPLETE'
    assert not result['inventory_swap']['swapped']
    line = allocated_line(full_db, alloc_id)
    assert (line.serial_number, line.location_id, line.container_id) == ('S1', 'DEST', 'PICKTOTE')
    assert [unit['action'] for unit in result['move_result']['serial_units']] == ['confirm']


def test_full_pick_of_a_serial_line_must_identify_the_unit(full_db):
    row = serial_line(full_db, 'S1')
    detail_id, alloc_id = pick_task(full_db, row)
    with pytest.raises(serial_pick.SerialPickError, match='scan the serial'):
        complete(detail_id)
    full_db.rollback()
    # Naming the exact line does not identify the unit: the picker must scan it.
    with pytest.raises(serial_pick.SerialPickError, match='scan the serial'):
        complete(detail_id, picked_inventory_id=row.id)
    full_db.rollback()
    assert allocated_line(full_db, alloc_id).location_id == 'SOURCE'
    complete(detail_id, picked_serial='S1')
    assert allocated_line(full_db, alloc_id).location_id == 'DEST'


def test_full_pick_of_stock_without_serials_may_still_pick_by_quantity(full_db):
    set_mode(full_db, 'NONE')
    row = add_stock(full_db, 2, container=None)
    set_mode(full_db, 'FULL')
    detail_id, _ = pick_task(full_db, row, 2)
    complete(detail_id, 2)
    assert unserialised(full_db, 'DEST') == 2


def test_full_pick_swaps_onto_an_unallocated_serial_without_the_setting(full_db):
    detail_id, alloc_id = pick_task(full_db, serial_line(full_db, 'S1'))
    serial_line(full_db, 'S2')
    result = complete(detail_id, picked_serial='S2')
    assert result['inventory_swap']['swapped'] and not result['inventory_swap']['exchanged']
    assert allocated_line(full_db, alloc_id).serial_number == 'S2'
    assert on_hand(full_db, 'S1')['S1'].location_id == 'SOURCE'
    assert 'Inventory swap (line)' in full_db.get(TaskDetail, detail_id).header.notes
    assert full_db.query(WarehouseEvent).filter_by(event_type='allocations.source_swapped').count() == 1


def test_full_pick_exchange_with_another_orders_serial_needs_the_setting(full_db):
    detail_id, alloc_id = pick_task(full_db, serial_line(full_db, 'S1'))
    other = allocate(full_db, serial_line(full_db, 'S2'), 1, orderline='OL-SER2')
    with pytest.raises(swap.InventorySwapNotAllowed):
        complete(detail_id, picked_serial='S2')
    full_db.rollback()
    assert allocated_line(full_db, other).serial_number == 'S2'
    result = complete(detail_id, picked_serial='S2', allow_inventory_swap=True)
    assert result['inventory_swap']['exchanged']
    assert allocated_line(full_db, alloc_id).serial_number == 'S2'
    assert allocated_line(full_db, other).serial_number == 'S1'


def test_full_pick_never_swaps_onto_a_packed_or_shipment_serial(full_db):
    detail_id, alloc_id = pick_task(full_db, serial_line(full_db, 'S1'))
    full_db.add(Containers(id='OUTER', packing_close={'request': {}}))
    full_db.flush()
    full_db.add(Containers(id='INNER', parent_container_id='OUTER'))
    full_db.commit()
    serial_line(full_db, 'S2', container='INNER')
    with pytest.raises(swap.InventorySwapError, match='packed carton OUTER'):
        complete(detail_id, picked_serial='S2', allow_inventory_swap=True)
    full_db.rollback()
    assert allocated_line(full_db, alloc_id).serial_number == 'S1'


def test_full_pick_rejects_a_serial_that_is_not_this_unit(full_db):
    detail_id, _ = pick_task(full_db, serial_line(full_db, 'S1'))
    serial_line(full_db, 'ELSEWHERE', location='DEST')
    with pytest.raises(serial_pick.SerialPickError, match='not on hand; this pick is for serial S1'):
        complete(detail_id, picked_serial='NEW1')
    full_db.rollback()
    with pytest.raises(swap.InventorySwapError, match='location'):
        complete(detail_id, picked_serial='ELSEWHERE')


def test_full_multi_unit_pick_stamps_stock_from_before_the_switch(full_db):
    set_mode(full_db, 'NONE')
    row = add_stock(full_db, 3, container='TOTE')
    set_mode(full_db, 'FULL')
    detail_id, _ = pick_task(full_db, row, 3)
    result = complete(detail_id, 3, picked_serials=['N1', 'n2', 'N3'])
    assert result['detail_status'] == 'COMPLETE'
    lines = on_hand(full_db)
    assert {serial: (line.location_id, line.container_id, line.quantity) for serial, line in lines.items()} == {
        'N1': ('DEST', 'PICKTOTE', 1), 'n2': ('DEST', 'PICKTOTE', 1), 'N3': ('DEST', 'PICKTOTE', 1),
    }
    assert unserialised(full_db, 'SOURCE') == 0
    # Each stamped unit arrived on its own line with its serial, and every unit's allocation is picked.
    assert status('N2') == serials.STATUS_ON_HAND
    allocations = full_db.query(Allocations).filter(Allocations.status == 'COMMITTED').all()
    assert len(allocations) == 3 and all(a.status == "COMMITTED" for a in allocations)


def test_full_multi_unit_pick_mixes_swap_and_stamp_atomically(full_db):
    set_mode(full_db, 'NONE')
    row = add_stock(full_db, 3, container=None)
    set_mode(full_db, 'FULL')
    serial_line(full_db, 'S9')
    serial_line(full_db, 'TAKEN', location='SOURCE')
    allocate(full_db, on_hand(full_db, 'TAKEN')['TAKEN'], 1, orderline='OL-SER2')
    detail_id, alloc_id = pick_task(full_db, row, 3)
    # The third unit is another order's serial and the setting is off: nothing changes.
    with pytest.raises(swap.InventorySwapNotAllowed):
        complete(detail_id, 3, picked_serials=['S9', 'N1', 'TAKEN'])
    full_db.rollback()
    assert set(on_hand(full_db)) == {'S9', 'TAKEN', None}
    assert allocated_line(full_db, alloc_id).id == row.id
    assert full_db.get(Allocations, alloc_id).quantity == 3

    result = complete(detail_id, 2, picked_serials=['S9', 'N1'])
    assert result['detail_status'] == 'PARTIAL'
    assert [unit['action'] for unit in result['move_result']['serial_units']] == ['swap', 'stamp']
    assert {serial: line.location_id for serial, line in on_hand(full_db, 'S9', 'N1').items()} == {
        'S9': 'DEST', 'N1': 'DEST',
    }
    # One unit is still allocated on the unserialised line for the rest of the step.
    detail = full_db.get(TaskDetail, detail_id)
    remaining = full_db.get(Allocations, detail.allocation_id)
    assert (remaining.inventory_id, remaining.quantity, remaining.status) == (row.id, 1, "ALLOCATED")
    assert unserialised(full_db, 'SOURCE') == 2  # One unit was swapped for S9, so it stays free here.


def test_full_batch_pick_shares_serials_and_stamps(full_db):
    set_mode(full_db, 'NONE')
    row = add_stock(full_db, 2, container=None)
    set_mode(full_db, 'FULL')
    header = TaskHeader(task_type='PICK', status='IN_PROGRESS', user_id=7)
    full_db.add(header)
    full_db.flush()
    first, _ = pick_task(full_db, serial_line(full_db, 'S1'), header=header)
    second, _ = pick_task(full_db, row, 2, header=header, orderline='OL-SER2')
    with pytest.raises(serial_pick.SerialPickError, match='expected 3, got 2'):
        tasks.complete_pick_steps_batch(task_detail_ids=[first, second], user_id=7, actual_qty=3,
                                        to_location_id='DEST', picked_serials=['S1', 'N1'])
    result = tasks.complete_pick_steps_batch(
        task_detail_ids=[first, second], user_id=7, actual_qty=3, to_location_id='DEST',
        picked_serials=['N1', 's1', 'N2'],
    )
    assert sorted(result['completed_detail_ids']) == sorted([first, second])
    assert {(unit['task_detail_id'], unit['serial_number'], unit['action']) for unit in result['serial_units']} == {
        (first, 'S1', 'confirm'), (second, 'N1', 'stamp'), (second, 'N2', 'stamp'),
    }
    assert {serial: line.location_id for serial, line in on_hand(full_db).items()} == {
        'S1': 'DEST', 'N1': 'DEST', 'N2': 'DEST',
    }


def test_full_short_pick_with_serials_stamps_but_never_swaps(full_db):
    set_mode(full_db, 'NONE')
    row = add_stock(full_db, 3, container=None)
    set_mode(full_db, 'FULL')
    serial_line(full_db, 'S9')
    detail_id, _ = pick_task(full_db, row, 3)
    with pytest.raises(serial_pick.SerialPickError, match='short pick'):
        tasks.short_pick_step(detail_id, 7, 1, 'DEST', picked_serials=['S9'])
    full_db.rollback()
    tasks.short_pick_step(detail_id, 7, 1, 'DEST', picked_serials=['N1'])
    assert on_hand(full_db, 'N1')['N1'].location_id == 'DEST'
    assert full_db.get(TaskDetail, detail_id).status == 'SHORT'


def test_concurrent_full_picks_of_one_serial_give_one_success(full_db, monkeypatch):
    first, _ = pick_task(full_db, serial_line(full_db, 'S1'))
    second, _ = pick_task(full_db, serial_line(full_db, 'S2'), orderline='OL-SER2')
    serial_line(full_db, 'FRONT')
    original = serial_pick.plan_detail_units
    barrier = threading.Barrier(2, timeout=10)

    def slow_plan(*args, **kwargs):
        plan = original(*args, **kwargs)
        time.sleep(1)  # Hold the serial lock while the other picker waits for it.
        return plan

    monkeypatch.setattr(serial_pick, 'plan_detail_units', slow_plan)
    outcome = {}

    def run(name, detail_id):
        try:
            barrier.wait()
            outcome[name] = complete(detail_id, picked_serial='FRONT')
        except Exception as error:
            outcome[name] = error
            db.session.rollback()
        finally:
            db.session.remove()

    threads = [threading.Thread(target=run, args=(name, detail)) for name, detail in (('a', first), ('b', second))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    errors = [value for value in outcome.values() if isinstance(value, Exception)]
    assert len(errors) == 1 and len(outcome) == 2, outcome
    from Web.api.tasks import _completion_error_status
    assert isinstance(errors[0], swap.InventorySwapError), repr(errors[0])
    assert _completion_error_status(errors[0]) in (409, 422)
    full_db.expire_all()
    front = on_hand(full_db, 'FRONT')['FRONT']
    assert front.location_id == 'DEST'
    assert full_db.query(Allocations).filter_by(inventory_id=front.id, status='COMMITTED').count() == 1


# ---------------------------------------------------------------------------
# Counts
# ---------------------------------------------------------------------------

def count(lines, *, mode='COUNT_CHECK', location='DEST'):
    return counts.submit_location_count(
        location_id=location, counted_by_user_id=1, count_mode=mode, create_task_if_missing=False,
        reason_code='COUNT' if mode == 'COUNT' else None, lines=lines,
    )


def scan(serial, counted=1, **extra):
    return {'product_id': PRODUCT, 'owner_id': 'OWNER', 'serial_number': serial, 'counted_quantity': counted, **extra}


def quantity(counted, **extra):
    return {'product_id': PRODUCT, 'owner_id': 'OWNER', 'counted_quantity': counted, **extra}


def by_serial(result):
    return {row['serial_number']: (row['serial_resolution'], row['expected_quantity'], row['variance_quantity'])
            for row in result['results'] if row['product_id'] == PRODUCT and row['serial_number']}


def test_full_quantity_only_count_is_rejected(full_db):
    serial_line(full_db, 'S1', location='DEST')
    serial_line(full_db, 'S2', location='DEST')
    with pytest.raises(counts.CountSubmissionValidationError, match='tracks every unit by serial'):
        count([quantity(2)])
    full_db.rollback()
    # Explicitly unlabelled units are a quantity part; the serials are then missing.
    result = count([quantity(2, unlabelled=True)])
    assert by_serial(result) == {'S1': ('MISSING', 1, -1), 'S2': ('MISSING', 1, -1)}
    quantity_rows = [row for row in result['results'] if row['serial_number'] is None]
    assert [(row['expected_quantity'], row['counted_quantity']) for row in quantity_rows] == [(0, 2)]
    # An empty count needs no serials.
    assert by_serial(count([quantity(0)]))['S1'][0] == 'MISSING'


def test_full_check_count_resolves_each_scan_and_changes_nothing(full_db):
    serial_line(full_db, 'S1', location='DEST')
    serial_line(full_db, 'S2', location='DEST')
    serial_line(full_db, 'ELSE', location='SOURCE')
    result = count([scan('s1'), scan('else'), scan('NEW')])
    assert by_serial(result) == {
        'S1': ('MATCHED', 1, 0), 'ELSE': ('MISPLACED', 1, 0), 'NEW': ('FOUND', 0, 1), 'S2': ('MISSING', 1, -1),
    }
    misplaced = [row for row in result['results'] if row['serial_number'] == 'ELSE'][0]
    assert misplaced['from_location_id'] == 'SOURCE'
    stored = {row.serial_number for row in full_db.query(CountResult).filter_by(submission_id=result['submission_id'])}
    assert stored == {'S1', 'ELSE', 'NEW', 'S2'}
    assert result['follow_up_count_task_created']
    assert on_hand(full_db, 'ELSE')['ELSE'].location_id == 'SOURCE'
    assert 'NEW' not in on_hand(full_db)


def test_full_committing_count_posts_found_missing_and_misplaced(full_db):
    serial_line(full_db, 'S1', location='DEST')
    serial_line(full_db, 'S2', location='DEST')
    serial_line(full_db, 'ELSE', location='SOURCE', container='TOTE')
    count([scan('S1'), scan('ELSE'), scan('NEW')], mode='COUNT')
    lines = on_hand(full_db)
    assert {serial: line.location_id for serial, line in lines.items()} == {
        'S1': 'DEST', 'ELSE': 'DEST', 'NEW': 'DEST',
    }
    assert lines['ELSE'].container_id is None
    assert status('S2') == serials.STATUS_REMOVED
    removal = full_db.query(InventoryTransactionLog).filter(
        InventoryTransactionLog.serial_number == 'S2', InventoryTransactionLog.quantity_change < 0,
    ).one()
    assert (removal.change_type, removal.reason_code) == ('ADJUSTMENT', 'COUNT')
    # Counting again by the same serials now matches.
    assert {v[0] for v in by_serial(count([scan('S1'), scan('ELSE'), scan('NEW')])).values()} == {'MATCHED'}


def test_serialisation_count_stamps_stock_from_before_the_switch(full_db):
    # Proposal example: 10 units without serials; 8 scanned and 1 unlabelled unit counted.
    set_mode(full_db, 'NONE')
    add_stock(full_db, 10, location='DEST', container=None)
    set_mode(full_db, 'FULL')
    scans = [scan(f'U{n}') for n in range(8)]
    result = count(scans + [quantity(1)], mode='COUNT')
    assert {v for v in by_serial(result).values()} == {('STAMPED', 1, 0)}
    quantity_rows = [row for row in result['results'] if row['serial_number'] is None]
    assert [(row['expected_quantity'], row['counted_quantity'], row['variance_quantity']) for row in quantity_rows] == [
        (2, 1, -1),
    ]
    assert len([s for s in on_hand(full_db) if s]) == 8
    assert unserialised(full_db, 'DEST') == 1
    assert unserialised(full_db, 'SUSPENSE') == 1  # The quantity variance posts as today.
    assert serials.serial_stock_summary(full_db, PRODUCT)['units_without_serial'] == 2
    assert {e.change_type for e in full_db.query(InventoryTransactionLog).filter(
        InventoryTransactionLog.serial_number == 'U0')} == {'SERIAL_STAMP'}


def test_full_count_never_stamps_allocated_stock_and_rejects_moving_allocated_serials(full_db):
    set_mode(full_db, 'NONE')
    row = add_stock(full_db, 1, location='DEST', container=None)
    set_mode(full_db, 'FULL')
    allocate(full_db, row, 1)
    elsewhere = serial_line(full_db, 'BUSY', location='SOURCE')
    allocate(full_db, elsewhere, 1, orderline='OL-SER2')
    result = count([scan('X1'), quantity(1)])
    assert by_serial(result)['X1'] == ('FOUND', 0, 1)
    with pytest.raises(counts.CountSubmissionConflictError, match='allocated'):
        count([scan('BUSY'), quantity(1)], mode='COUNT')
    full_db.rollback()
    assert on_hand(full_db, 'BUSY')['BUSY'].location_id == 'SOURCE'


def test_non_full_serial_counts_keep_phase_a_rules(full_db):
    set_mode(full_db, 'OUT')
    serial_line(full_db, 'A1', location='DEST')
    with pytest.raises(counts.CountSubmissionValidationError, match='record it as found stock'):
        count([scan('A1'), scan('A9')], mode='COUNT')
    full_db.rollback()
    result = count([quantity(1)])  # Quantity-only counts are fine outside FULL.
    assert [row['variance_quantity'] for row in result['results']] == [0]


# ---------------------------------------------------------------------------
# Mode changes
# ---------------------------------------------------------------------------

def test_leaving_full_clears_serials_outside_packed_cartons(full_db):
    full_db.add(Containers(id='OUTER', packing_close={'request': {}}))
    full_db.flush()
    full_db.add(Containers(id='INNER', parent_container_id='OUTER'))
    full_db.commit()
    serial_line(full_db, 'LOOSE', location='DEST')
    serial_line(full_db, 'TOTED', location='DEST', container='TOTE')
    serial_line(full_db, 'PACKED', location='DEST', container='INNER')
    add_stock(full_db, 2, location='DEST', container=None)
    # Page-system SQL updates products directly; the switch itself changes no stock.
    full_db.execute(text("UPDATE wms.products SET serial_capture = 'IN_OUT' WHERE id = :id"), {'id': PRODUCT})
    full_db.commit()
    full_db.expire_all()
    rows = full_db.query(Inventory).filter_by(product_id=PRODUCT, location_id='DEST').all()
    assert sorted(row.serial_number or '' for row in rows) == ['', 'LOOSE', 'PACKED', 'TOTED']
    # The scheduled sweep clears serials outside packed cartons, then merges the cleared lines.
    result = sweep(full_db)
    assert (result['products'], result['cleared']) == (1, 2)
    rows = full_db.query(Inventory).filter_by(product_id=PRODUCT, location_id='DEST').all()
    assert sorted(row.serial_number or '' for row in rows) == ['', '', 'PACKED']
    assert status('LOOSE') == serials.STATUS_IN_WAREHOUSE
    loose = full_db.query(Inventory).filter_by(product_id=PRODUCT, location_id='DEST', container_id=None).all()
    assert [(row.quantity, row.serial_number) for row in loose] == [(3, None)]
    # The request is served: a re-run finds nothing to do, and packed serials stay.
    assert full_db.get(Products, PRODUCT).serial_clear_requested_at is None
    assert sweep(full_db)['products'] == 0


def test_serial_sweep_skips_a_product_back_in_full_and_resumes_after_it_leaves_again(full_db):
    serial_line(full_db, 'A1', location='DEST', container=None)
    serial_line(full_db, 'A2', location='DEST', container=None)
    full_db.execute(text("UPDATE wms.products SET serial_capture = 'OUT' WHERE id = :id"), {'id': PRODUCT})
    full_db.execute(text("UPDATE wms.products SET serial_capture = 'FULL' WHERE id = :id"), {'id': PRODUCT})
    full_db.commit()
    # Back in FULL before the job ran: the lines keep their serials.
    assert sweep(full_db)['cleared'] == 0
    assert sorted(on_hand(full_db, 'A1', 'A2')) == ['A1', 'A2']
    full_db.execute(text("UPDATE wms.products SET serial_capture = 'NONE' WHERE id = :id"), {'id': PRODUCT})
    full_db.commit()
    from Web.engine.inventory import serial_mode_sweep
    result = serial_mode_sweep.clear_serials_left_full(batch_size=1, session=full_db)  # One line per batch.
    full_db.expire_all()
    assert (result['cleared'], result['results'][0]['batches']) == (2, 3)
    assert full_db.query(Inventory).filter(Inventory.serial_number.isnot(None)).count() == 0


def test_entering_full_changes_no_lines_and_summary_counts_units_without_serials(full_db):
    set_mode(full_db, 'NONE')
    add_stock(full_db, 4, location='DEST', container=None)
    full_db.get(Products, PRODUCT).serial_capture = 'FULL'  # ORM writer, same trigger.
    full_db.commit()
    serial_line(full_db, 'S1', location='DEST')
    summary = serials.serial_stock_summary(full_db, PRODUCT)
    assert (summary['units_on_hand'], summary['units_with_serial'], summary['units_without_serial']) == (5, 1, 4)
    assert summary['serial_capture'] == 'FULL' and summary['serial_capture_changed_at'] is not None
    set_mode(full_db, 'NONE')
    assert serials.serial_stock_summary(full_db, PRODUCT)['units_with_serial'] == 0


# ---------------------------------------------------------------------------
# Structured serial errors and the suspense flag
# ---------------------------------------------------------------------------

def details(error, sent=None):
    return [(entry['index'], entry['serial']) for entry in serials.serial_error_details(error, sent)]


def test_normalisation_lists_every_rejected_serial_with_the_first_message(full_db):
    with pytest.raises(serials.SerialValidationError, match='ASCII') as raised:
        serials.normalise_serials(['OK1', 'é1', '', 'OK2'])
    assert details(raised.value) == [(1, 'é1'), (2, '')]
    with pytest.raises(serials.SerialValidationError, match='more than once') as raised:
        serials.normalise_serials(['ab1', ' AB1 '])
    assert details(raised.value) == [(1, ' AB1 ')]
    with pytest.raises(serials.SerialValidationError, match='expected 2, got 1') as raised:
        serials.normalise_serials(['A'], expected_count=2)
    assert details(raised.value) == [(None, None)]


def test_receipt_adjustment_and_carton_close_rejections_carry_the_serial(full_db):
    serial_line(full_db, 'S1', location='DEST')
    with pytest.raises(ValueError, match='already on hand') as raised:
        receiving.receive(PRODUCT, owner_id='OWNER', quantity=2, location='SOURCE', serial_numbers=['N1', 's1'])
    assert details(raised.value) == [(1, 's1')]
    full_db.rollback()
    with pytest.raises(ValueError, match='not at location SOURCE') as raised:
        write_off(['NONE1', ' s1 '])
    assert details(raised.value) == [(1, 's1')]  # As normalised; an API maps it back to the serial sent.
    assert details(raised.value, ['NONE1', ' s1 ']) == [(1, ' s1 ')]
    full_db.rollback()

    from tests.web.engine.inventory.test_serials_postgres import close
    set_mode(full_db, 'NONE')
    row = add_stock(full_db, 2)
    set_mode(full_db, 'OUT')
    allocation = allocate(full_db, row, 2)
    serial_line(full_db, 'K1', location='DEST')  # Leaving FULL cleared S1; this serial is on hand under OUT.
    with pytest.raises(serials.SerialValidationError, match='already on hand') as raised:
        close('CARTON', (allocation, 2, ['N9', 'k1']))
    (entry,) = raised.value.serial_errors
    assert (entry['index'], entry['serial'], entry['move_index'], entry['allocation_id']) == (1, 'k1', 0, allocation)


def test_count_and_pick_rejections_index_into_the_request(full_db):
    serial_line(full_db, 'S1', location='DEST')
    with pytest.raises(counts.CountSubmissionValidationError, match='more than once') as raised:
        count([quantity(0), scan('S1'), scan('s1')])
    assert details(raised.value) == [(2, 's1')]
    full_db.rollback()
    with pytest.raises(counts.CountSubmissionValidationError, match='tracks every unit') as raised:
        count([scan('S1', 0), quantity(1)])
    assert details(raised.value) == [(1, None)]
    full_db.rollback()

    detail_id, _ = pick_task(full_db, serial_line(full_db, 'P1'))
    with pytest.raises(serial_pick.SerialPickError, match='not on hand') as raised:
        complete(detail_id, picked_serials=['new1'])
    assert details(raised.value, ['new1']) == [(0, 'new1')]
    full_db.rollback()
    serial_line(full_db, 'FAR', location='DEST')
    with pytest.raises(swap.InventorySwapError, match='location') as raised:
        complete(detail_id, picked_serial='far')
    assert details(raised.value, ['far']) == [(0, 'far')]
    full_db.rollback()
    with pytest.raises(serial_pick.SerialPickError, match='one serial per unit') as raised:
        complete(detail_id, picked_serials=[])
    assert details(raised.value) == [(None, None)]


def test_location_endpoints_flag_the_suspense_location(full_db, monkeypatch):
    from flask import Flask
    from flask_smorest import Api
    from Web.api import auth_utils, locations

    app = Flask(__name__)
    app.config.update(TESTING=True, API_TITLE='T', API_VERSION='v1', OPENAPI_VERSION='3.0.2')
    monkeypatch.setattr(auth_utils, 'validate_session_or_api_key', lambda: True)
    Api(app).register_blueprint(locations.blp)
    app.teardown_request(lambda _exc: full_db.remove())
    client = app.test_client()
    assert client.get('/api/locations/SUSPENSE').json['data']['is_suspense'] is True
    assert client.get('/api/locations/DEST').json['data']['is_suspense'] is False
    listed = {row['id']: row['is_suspense'] for row in client.get('/api/locations').json['data']}
    assert listed['SUSPENSE'] is True and listed['SOURCE'] is False


def test_in_out_close_block_carries_a_stable_override_code(full_db):
    from tests.web.engine.inventory.test_serials_postgres import close, received_in_out_stock
    row = received_in_out_stock(full_db, 2, ['R1', 'R2'])
    allocation = allocate(full_db, row, 2)
    with pytest.raises(serials.SerialStatusBlocked, match='a supervisor can override') as raised:
        close('CARTON', (allocation, 2, ['r1', 'x9']))
    (entry,) = raised.value.serial_errors
    assert (entry['code'], entry['index'], entry['serial'], entry['status'], entry['move_index']) == (
        serials.SERIAL_OVERRIDE_REQUIRED, 1, 'x9', 'UNKNOWN', 0,
    )


def test_leaving_full_during_an_in_flight_full_receipt_leaves_no_loose_serial(full_db):
    def switch_out_of_full():
        db.session.execute(text("UPDATE wms.products SET serial_capture = 'IN_OUT' WHERE id = :id"), {'id': PRODUCT})
        db.session.commit()
        return 'switched'

    # The receipt holds the product's mode (FOR SHARE) until it commits; the
    # switch waits for it, and the scheduled sweep then clears the lines it made.
    outcome = _run_concurrently(
        lambda: receiving.receive(PRODUCT, owner_id='OWNER', quantity=2, location='SOURCE',
                                  serial_numbers=['R1', 'R2'], commit=False).id,
        switch_out_of_full,
    )
    assert 'first_error' not in outcome and outcome.get('second') == 'switched', outcome
    full_db.expire_all()
    assert full_db.get(Products, PRODUCT).serial_capture == 'IN_OUT'
    sweep(full_db)
    rows = full_db.query(Inventory).filter_by(receipt_id=outcome['first']).all()
    assert {row.serial_number for row in rows} == {None} and sum(row.quantity for row in rows) == 2
    # The receipt still records the serials, so IN_OUT knows they are in the warehouse.
    assert status('R1') == serials.STATUS_IN_WAREHOUSE


def test_a_writer_that_acted_on_a_stale_mode_is_rejected(full_db):
    # A switch that commits between a writer's first read and its share lock is caught.
    with pytest.raises(serials.SerialError, match='mode changed from IN to FULL'):
        serials.lock_product_serial_mode(full_db, PRODUCT, expected='IN')
    full_db.rollback()
