# ruff: noqa: F401, F811 -- imported pytest fixtures
"""Serial tracking against real constraints, indexes and the production audit triggers.

Run with STOCK_POSTGRES_TESTS=1. All tables and functions live in a disposable schema.
"""

import importlib
import os

import pytest
from sqlalchemy import event, func, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, scoped_session, sessionmaker
from sqlalchemy.schema import CreateTable

from Web import audit
from Web.database import db
from Web.engine import packing
from Web.engine.counts import service as counts
from Web.engine.inventory import serials
from Web.engine.inventory import service as inventory
from Web.engine.receiving import service as receiving
from Web.engine.receiving.requests import ReceiptRequestConflict, record_receipt_request
from Web.engine.shipping import service as shipping
from Web.models import (
    AllocationQueue, Allocations, ContainerTypes, Containers, CountResult, CountSubmission, GlobalSettings, InboundShipmentLine,
    InboundShipments, Inventory, InventoryTransactionLog, Locations, LocationTypes, Orderlines,
    OutboundShipmentLines, ProductBarcode, Products, ReasonCode, ReasonCodeType, ReasonCodeTypeLink,
    ReceiptRequests, Receipts,
)
from tests.web.engine.test_stock_regressions_postgres import queue_row, stock_db

pytestmark = pytest.mark.skipif(os.environ.get('STOCK_POSTGRES_TESTS') != '1', reason='isolated PostgreSQL tests')

PRODUCT = 'SER'


class AuditedSession(Session):
    change_type = audit.AuditSession.change_type
    change_source = audit.AuditSession.change_source
    reason_code = audit.AuditSession.reason_code
    _set_action_value = audit.AuditSession._set_action_value


event.listen(AuditedSession, 'before_flush', audit._push_audit_context)
event.listen(AuditedSession, 'after_transaction_end', audit._clear_audit_action)


@pytest.fixture
def serial_db(stock_db, monkeypatch):
    bind = stock_db.get_bind()
    schema = bind.get_execution_options()['schema_translate_map']['wms']
    stock_db.remove()
    legacy = importlib.import_module('Web.alembic.versions.20260405_120001_inventory_audit_context_refactor')
    from deployment.engine_setup.core import _load_inventory_audit_sql

    functions, wrappers = _load_inventory_audit_sql()

    @event.listens_for(bind, 'before_cursor_execute', retval=True)
    def isolate_audit_functions(_conn, _cursor, statement, parameters, _context, _many):
        return statement.replace('public.inventory_', schema + '.inventory_'), parameters

    with bind.begin() as connection:
        for model in (ReasonCode, ReasonCodeType, ReasonCodeTypeLink, InventoryTransactionLog, ProductBarcode,
                      CountResult, CountSubmission, ReceiptRequests, ContainerTypes):
            connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
        for model in (Inventory, InventoryTransactionLog, OutboundShipmentLines, Receipts):
            for index in model.__table__.indexes:
                if 'serial' in index.name:
                    index.create(connection)
        from Web.models import serial_capture_trigger_sql
        connection.execute(text(serial_capture_trigger_sql('wms')))
        legacy._create_audit_context_function(connection)
        for sql in [*functions.values(), *wrappers.values()]:
            connection.execute(text(sql.replace('public.', schema + '.')))
        for action in ('insert', 'update', 'delete'):
            connection.execute(text(
                f'CREATE TRIGGER inventory_txlog_{action} AFTER {action.upper()} ON wms.inventory '
                f'FOR EACH ROW EXECUTE FUNCTION {schema}.inventory_txlog_{action}_fn()'
            ))
    sessions = scoped_session(sessionmaker(bind=bind, class_=AuditedSession))
    monkeypatch.setattr(db, 'session', sessions)
    monkeypatch.setattr(audit, '_table_exists', lambda *_args: True)
    sessions.add_all([
        Products(id=PRODUCT, client_id='CLIENT'),
        ProductBarcode(product_id=PRODUCT, barcode='9506000134352', active=True),
        ReasonCode(code='WRITE_OFF', description='Write-off', active=True),
        ReasonCode(code='FOUND', description='Found stock', active=True),
        ReasonCode(code='COUNT', description='Count', active=True),
        ReasonCodeType(code='ADJUSTMENT_NEGATIVE', description='Negative'),
        ReasonCodeType(code='ADJUSTMENT_POSITIVE', description='Positive'),
        LocationTypes(id='SUSPENSE', allow_negative_inventory=True),
        LocationTypes(id='EXPLODE', explode_container=True),
        Locations(id='SUSPENSE', location_type_id='SUSPENSE'),
        Locations(id='FLOOR', location_type_id='EXPLODE'),
        GlobalSettings(key=inventory.INVENTORY_ADJUSTMENT_SUSPENSE_SETTING_KEY, value='SUSPENSE'),
    ])
    sessions.flush()
    sessions.add_all([
        ReasonCodeTypeLink(reason_code='WRITE_OFF', type_code='ADJUSTMENT_NEGATIVE'),
        ReasonCodeTypeLink(reason_code='COUNT', type_code='ADJUSTMENT_NEGATIVE'),
        ReasonCodeTypeLink(reason_code='FOUND', type_code='ADJUSTMENT_POSITIVE'),
        ReasonCodeTypeLink(reason_code='COUNT', type_code='ADJUSTMENT_POSITIVE'),
        Orderlines(id='OL-SER', order_id='ORDER', product_id=PRODUCT, owner_id='OWNER',
                   ordered_quantity=10, fulfilment_quantity=10),
    ])
    sessions.commit()
    try:
        yield sessions
    finally:
        sessions.remove()


def set_mode(session, mode):
    session.get(Products, PRODUCT).serial_capture = mode
    session.commit()
    if mode != 'FULL':
        sweep(session)


def sweep(session):
    """Run the scheduled leaving-FULL serial sweep now, as the scheduler would shortly after a switch."""
    from Web.engine.inventory import serial_mode_sweep
    result = serial_mode_sweep.clear_serials_left_full(session=session)
    session.expire_all()
    return result


def add_stock(session, quantity, *, location='SOURCE', container='TOTE', serial=None, receipt_id=None):
    row = Inventory(product_id=PRODUCT, owner_id='OWNER', quantity=quantity, location_id=location,
                    container_id=container, serial_number=serial, receipt_id=receipt_id)
    session.add(row)
    session.commit()
    return row


def allocate(session, row, quantity, orderline='OL-SER'):
    allocation = Allocations(inventory_id=row.id, orderline_id=orderline, quantity=quantity, status='ALLOCATED',
                             allocation_queue_id=queue_row(session, orderline, row.product_id, row.owner_id))
    session.add(allocation)
    session.commit()
    return allocation.id


def close(carton, *moves, override=None, actor=None):
    request = dict(source_container_id='TOTE', destination_id='DEST', moves=[
        dict(allocation_id=allocation_id, quantity=quantity, **({'serial_numbers': list(found)} if found else {}))
        for allocation_id, quantity, found in moves
    ])
    if override:
        request['serial_override'] = override
    return packing.close_carton(carton, None, request, actor=actor)


def carton_serials(session, carton='CARTON'):
    rows = session.query(Inventory).filter_by(container_id=carton, product_id=PRODUCT)
    return sorted((row.serial_number for row in rows), key=lambda value: (value is not None, value or ''))


def status(serial):
    return serials.serial_status(PRODUCT, serial)['status']


def write_off(serial_numbers, quantity=None, **overrides):
    payload = dict(
        product_id=PRODUCT, location_id='SOURCE', owner_id='OWNER',
        quantity_change=quantity if quantity is not None else -len(serial_numbers or []),
        reason_code='WRITE_OFF', reconciliation_mode='DIRECT', selection_mode='FIFO',
        container_id='TOTE', serial_numbers=serial_numbers,
    )
    payload.update(overrides)
    return inventory.adjust_inventory(**payload)


# ---------------------------------------------------------------------------
# The line rules: database guards, merges, splits and bare quantities
# ---------------------------------------------------------------------------

def test_serial_is_unique_per_product_ignoring_case(serial_db):
    add_stock(serial_db, 1, serial='ab1')
    serial_db.add(Inventory(product_id=PRODUCT, owner_id='OWNER', quantity=1, location_id='DEST', serial_number='AB1'))
    with pytest.raises(IntegrityError, match='uq_inventory_product_serial'):
        serial_db.commit()
    serial_db.rollback()
    # Manufacturers reuse ranges across models: other products may hold the same serial.
    serial_db.add(Inventory(product_id='OTHER', owner_id='OWNER', quantity=1, location_id='DEST', serial_number='AB1'))
    serial_db.commit()


@pytest.mark.parametrize('quantity', [2, -1])
def test_serial_line_holds_zero_or_one_unit(serial_db, quantity):
    row = add_stock(serial_db, 1, serial='S1')
    row.quantity = quantity
    with pytest.raises(IntegrityError, match='ck_inventory_serial_quantity'):
        serial_db.commit()
    serial_db.rollback()
    row = serial_db.get(Inventory, row.id)
    row.quantity = 0  # An emptied line may exist briefly before deletion.
    serial_db.commit()


def test_serial_lines_never_merge_and_unserialised_lines_still_do(serial_db):
    add_stock(serial_db, 1, location='DEST', container=None, serial='S1')
    add_stock(serial_db, 1, location='DEST', container=None, serial='S2')
    add_stock(serial_db, 3, location='DEST', container=None)
    add_stock(serial_db, 4, location='DEST', container=None)
    inventory.merge_inventory_records('DEST')
    rows = serial_db.query(Inventory).filter_by(location_id='DEST', product_id=PRODUCT).all()
    assert sorted((row.serial_number or '', row.quantity) for row in rows) == [('', 7), ('S1', 1), ('S2', 1)]


def test_serial_line_cannot_split_but_moves_whole(serial_db):
    row = add_stock(serial_db, 1, serial='S1')
    with pytest.raises(ValueError, match='cannot be split'):
        inventory._create_split_from_row(serial_db, row, 1, 'DEST', None)
    serial_db.rollback()
    # A NONE product's serial line follows the line's rules; it moves whole.
    inventory.move_loose('SOURCE', PRODUCT, 'DEST', 1, from_container='TOTE', to_container='BOX')
    moved = serial_db.query(Inventory).filter_by(product_id=PRODUCT).one()
    assert (moved.id, moved.location_id) == (row.id, 'DEST')


def test_bare_quantity_adjustments_never_take_serial_lines(serial_db):
    add_stock(serial_db, 1, serial='S1')
    add_stock(serial_db, 3)
    with pytest.raises(ValueError, match='exceeds unallocated'):
        write_off(None, quantity=-4)
    write_off(None, quantity=-3)
    rows = serial_db.query(Inventory).filter(Inventory.product_id == PRODUCT, Inventory.quantity != 0).all()
    assert [(row.serial_number, row.quantity) for row in rows] == [('S1', 1)]
    # Removing a serial line requires naming it, in any mode.
    write_off(['s1'])
    assert serial_db.query(Inventory).filter(Inventory.product_id == PRODUCT, Inventory.quantity != 0).count() == 0
    assert status('S1') == serials.STATUS_REMOVED


def test_suspense_reconciliation_skips_serial_lines(serial_db):
    add_stock(serial_db, 1, serial='S1')
    add_stock(serial_db, 2)
    inventory.adjust_inventory(
        product_id=PRODUCT, location_id='SOURCE', owner_id='OWNER', quantity_change=-2, reason_code='WRITE_OFF',
        reconciliation_mode='SUSPEND', selection_mode='FIFO', container_id='TOTE',
    )
    with pytest.raises(ValueError, match='No inventory found'):
        inventory.adjust_inventory(
            product_id=PRODUCT, location_id='SOURCE', owner_id='OWNER', quantity_change=-1,
            reason_code='WRITE_OFF', reconciliation_mode='SUSPEND', selection_mode='FIFO', container_id='TOTE',
        )
    assert serial_db.query(Inventory).filter_by(serial_number='S1').one().location_id == 'SOURCE'


def test_count_keeps_serial_lines_apart_from_quantities(serial_db):
    add_stock(serial_db, 1, location='DEST', container=None, serial='Ab1')
    add_stock(serial_db, 5, location='DEST', container=None)
    result = counts.submit_location_count(
        location_id='DEST', counted_by_user_id=1, count_mode='COUNT_CHECK', create_task_if_missing=False,
        lines=[
            {'product_id': PRODUCT, 'owner_id': 'OWNER', 'counted_quantity': 5},
            {'product_id': PRODUCT, 'owner_id': 'OWNER', 'serial_number': 'AB1', 'counted_quantity': 1},
        ],
    )
    by_serial = {row['serial_number']: row for row in result['results'] if row['product_id'] == PRODUCT}
    assert {key: (row['expected_quantity'], row['variance_quantity']) for key, row in by_serial.items()} == {
        None: (5, 0), 'Ab1': (1, 0),
    }
    assert serial_db.query(CountResult).filter_by(serial_number='Ab1').count() == 1


def test_posted_serial_count_moves_a_missing_serial_by_naming_it(serial_db):
    add_stock(serial_db, 1, location='DEST', container=None, serial='S1')
    add_stock(serial_db, 5, location='DEST', container=None)
    counts.submit_location_count(
        location_id='DEST', counted_by_user_id=1, count_mode='COUNT', reason_code='COUNT',
        lines=[{'product_id': PRODUCT, 'owner_id': 'OWNER', 'counted_quantity': 5},
               {'product_id': PRODUCT, 'owner_id': 'OWNER', 'serial_number': 's1', 'counted_quantity': 0}],
    )
    # The quantity part matched; the serial counted missing went to suspense whole.
    assert serial_db.query(func.sum(Inventory.quantity)).filter_by(location_id='DEST', product_id=PRODUCT).scalar() == 5
    assert serial_db.query(Inventory).filter_by(location_id='SUSPENSE').one().quantity == 1


def test_quantity_count_includes_serial_lines_but_never_posts_against_them(serial_db):
    add_stock(serial_db, 1, location='DEST', container=None, serial='S1')
    add_stock(serial_db, 5, location='DEST', container=None)
    check = counts.submit_location_count(
        location_id='DEST', counted_by_user_id=1, count_mode='COUNT_CHECK', create_task_if_missing=False,
        lines=[{'product_id': PRODUCT, 'owner_id': 'OWNER', 'counted_quantity': 6}],
    )
    assert [row['variance_quantity'] for row in check['results'] if row['product_id'] == PRODUCT] == [0]
    counts.submit_location_count(
        location_id='DEST', counted_by_user_id=1, count_mode='COUNT', reason_code='COUNT',
        lines=[{'product_id': PRODUCT, 'owner_id': 'OWNER', 'counted_quantity': 4}],
    )
    # The shortfall of 2 came from the unserialised units; the serial line stayed.
    assert serial_db.query(Inventory).filter_by(serial_number='S1').one().location_id == 'DEST'
    assert serial_db.query(func.sum(Inventory.quantity)).filter_by(location_id='SUSPENSE').scalar() == 2
    with pytest.raises(counts.CountSubmissionConflictError, match='count this location by serial'):
        counts.submit_location_count(
            location_id='DEST', counted_by_user_id=1, count_mode='COUNT', reason_code='COUNT',
            lines=[{'product_id': PRODUCT, 'owner_id': 'OWNER', 'counted_quantity': 0}],
        )
    serial_db.rollback()
    assert serial_db.query(Inventory).filter_by(serial_number='S1').one().location_id == 'DEST'


# ---------------------------------------------------------------------------
# IN: receipt capture
# ---------------------------------------------------------------------------

def test_in_receipt_records_serials_and_status(serial_db):
    set_mode(serial_db, 'IN')
    receipt = receiving.receive(PRODUCT, owner_id='OWNER', quantity=2, location='SOURCE', serial_numbers=['sn0001', '(01)09506000134352(21)SN0002'])
    attributes = serial_db.get(Receipts, receipt.id).received_attributes
    assert attributes['serial_numbers'] == ['sn0001', 'SN0002']
    assert attributes['serial_keys'] == ['SN0001', 'SN0002']
    assert serial_db.query(Inventory).filter_by(receipt_id=receipt.id).one().serial_number is None
    assert status('SN0001') == serials.STATUS_IN_WAREHOUSE
    assert status('nope') == serials.STATUS_UNKNOWN
    # Received again before it left: accepted with a warning.
    again = receiving.receive(PRODUCT, owner_id='OWNER', quantity=1, location='SOURCE', serial_numbers=['SN0001'])
    assert again.received_attributes['serial_warnings'][0]['status'] == 'IN_WAREHOUSE'


@pytest.mark.parametrize('scanned,message', [
    (None, 'expected 2, got 0'),
    (['A'], 'expected 2, got 1'),
    (['A', 'a'], 'more than once'),
    (['(01)00000000000017(21)A', 'B'], 'GTIN'),
])
def test_in_receipt_requires_one_valid_serial_per_unit(serial_db, scanned, message):
    set_mode(serial_db, 'IN')
    with pytest.raises(ValueError, match=message):
        receiving.receive(PRODUCT, owner_id='OWNER', quantity=2, location='SOURCE', serial_numbers=scanned)
    serial_db.rollback()
    assert serial_db.query(Receipts).count() == 0


def test_gtin_is_only_checked_when_the_product_has_barcodes(serial_db):
    set_mode(serial_db, 'IN')
    serial_db.query(ProductBarcode).delete()
    serial_db.commit()
    receipt = receiving.receive(
        PRODUCT, owner_id='OWNER', quantity=1, location='SOURCE', serial_numbers=['(01)00000000000017(21)G1'],
    )
    assert receipt.received_attributes['serial_numbers'] == ['G1']


def test_receipt_rejects_serial_on_hand_and_serials_for_other_modes(serial_db):
    add_stock(serial_db, 1, serial='S1')
    set_mode(serial_db, 'IN_OUT')
    with pytest.raises(ValueError, match='already on hand'):
        receiving.receive(PRODUCT, owner_id='OWNER', quantity=1, location='SOURCE', serial_numbers=['s1'])
    serial_db.rollback()
    set_mode(serial_db, 'OUT')
    with pytest.raises(ValueError, match='does not record serials on receipt'):
        receiving.receive(PRODUCT, owner_id='OWNER', quantity=1, location='SOURCE', serial_numbers=['S9'])


def test_receipt_request_hash_includes_serials(serial_db):
    set_mode(serial_db, 'IN')
    payload = dict(product_id=PRODUCT, quantity=1, location='SOURCE', serial_numbers=['S1'])

    def operation(data):
        return lambda: {'receipt': receiving.receive(**data, owner_id='OWNER', commit=False).id}

    first = record_receipt_request(serial_db, 'user:1', 'R1', payload, operation(payload))
    assert record_receipt_request(serial_db, 'user:1', 'R1', payload, operation(payload)) == first
    changed = {**payload, 'serial_numbers': ['S2']}
    with pytest.raises(ReceiptRequestConflict):
        record_receipt_request(serial_db, 'user:1', 'R1', changed, operation(changed))


def test_asn_compares_scanned_serials_with_pre_advice(serial_db):
    set_mode(serial_db, 'IN')
    serial_db.add(InboundShipments(id='ASN', client_id='CLIENT', status='OPEN'))
    serial_db.flush()
    serial_db.add(InboundShipmentLine(
        id='ASN-1', inbound_shipment_id='ASN', product_id=PRODUCT, owner_id='OWNER', expected_quantity=2,
        container_number='PALLET', expected_attributes={'serial_numbers': ['S1', 'S2']},
    ))
    serial_db.commit()
    lines = [{'shipment_line_id': 'ASN-1', 'quantity': 2, 'serial_numbers': ['s1', 'S3']}]
    with pytest.raises(ValueError, match='not pre-advised.*S3'):
        receiving.receive_asn_container(container='PALLET', location='SOURCE', lines=lines)
    receipts = receiving.receive_asn_container(
        container='PALLET', location='SOURCE', lines=lines, allow_attribute_override=True,
    )
    attributes = serial_db.get(Receipts, receipts[0].id).received_attributes
    assert attributes['overridden'] is True
    assert attributes['unexpected_serial_numbers'] == ['S3']
    assert attributes['serial_keys'] == ['S1', 'S3']


# ---------------------------------------------------------------------------
# OUT and IN_OUT: carton close, shipment, unpick
# ---------------------------------------------------------------------------

def test_out_carton_close_stamps_each_unit_and_ships_its_serial(serial_db):
    set_mode(serial_db, 'OUT')
    row = add_stock(serial_db, 5)
    allocation = allocate(serial_db, row, 5)
    with pytest.raises(ValueError, match='expected 3, got 2'):
        close('CARTON', (allocation, 3, ['A1', 'A2']))
    with pytest.raises(ValueError, match='more than once'):
        close('CARTON', (allocation, 2, ['A1', 'a1']))
    carton = close('CARTON', (allocation, 3, ['a1', 'A2', 'A3']))
    assert carton_serials(serial_db) == ['A2', 'A3', 'a1']
    assert [move['serial_number'] for move in carton.packing_close['moves']] == ['a1', 'A2', 'A3']
    lines = serial_db.query(Inventory).filter_by(container_id='CARTON').all()
    assert {row.quantity for row in lines} == {1}
    assert serial_db.query(Inventory).filter_by(container_id='TOTE', product_id=PRODUCT).one().quantity == 2
    # The audit log records each unit arriving with its serial.
    arrivals = serial_db.query(InventoryTransactionLog).filter(
        InventoryTransactionLog.serial_number.isnot(None), InventoryTransactionLog.quantity_change == 1,
    ).count()
    assert arrivals == 3
    assert status('A1') == serials.STATUS_ON_HAND
    # Replaying the same close returns the original carton.
    assert close('CARTON', (allocation, 3, ['a1', 'A2', 'A3'])).id == 'CARTON'

    shipping.add_lines_from_containers('SHIP', container_ids=['CARTON'])
    assert sorted(line.serial_number_snapshot for line in serial_db.query(OutboundShipmentLines)) == ['A2', 'A3', 'a1']
    shipping.ship_outbound_shipment('SHIP')
    assert serial_db.query(Inventory).filter_by(container_id='CARTON').count() == 0
    shipped = serials.serial_status(PRODUCT, 'A1')
    assert (shipped['status'], shipped['order_id']) == ('SHIPPED', 'ORDER')


def test_carton_close_rejects_serials_for_products_that_do_not_capture_them(serial_db):
    row = add_stock(serial_db, 2)
    allocation = allocate(serial_db, row, 2)
    with pytest.raises(ValueError, match='does not record serials at packing'):
        close('CARTON', (allocation, 2, ['A1', 'A2']))
    close('CARTON', (allocation, 2, None))
    assert carton_serials(serial_db) == [None]


def test_out_mode_change_does_not_strand_packed_cartons(serial_db):
    set_mode(serial_db, 'OUT')
    allocation = allocate(serial_db, add_stock(serial_db, 1), 1)
    close('CARTON', (allocation, 1, ['A1']))
    set_mode(serial_db, 'NONE')
    shipping.add_lines_from_containers('SHIP', container_ids=['CARTON'])
    shipping.ship_outbound_shipment('SHIP')
    assert serial_db.query(OutboundShipmentLines).one().serial_number_snapshot == 'A1'


def received_in_out_stock(session, quantity, received):
    set_mode(session, 'IN_OUT')
    receipt = receiving.receive(PRODUCT, owner_id='OWNER', quantity=quantity, location='SOURCE', container='TOTE', serial_numbers=received)
    return session.query(Inventory).filter_by(receipt_id=receipt.id).one()


def test_in_out_close_blocks_serials_not_in_the_warehouse(serial_db):
    row = received_in_out_stock(serial_db, 2, ['R1', 'R2'])
    allocation = allocate(serial_db, row, 2)
    with pytest.raises(serials.SerialStatusBlocked, match='X9 is unknown'):
        close('CARTON', (allocation, 2, ['R1', 'X9']))
    serial_db.rollback()
    assert serial_db.get(Containers, 'CARTON') is None
    carton = close('CARTON', (allocation, 2, ['r1', 'X9']), override={'reason': 'Label replaced'},
                   actor={'user_id': 7, 'username': 'super'})
    override = carton.packing_close['serial_override']
    assert override['serials'] == [{'product_id': PRODUCT, 'serial_number': 'X9', 'status': 'UNKNOWN'}]
    assert override['approved_by'] == {'user_id': 7, 'username': 'super'}
    assert carton.packing_close['request']['serial_override'] == {'reason': 'Label replaced'}
    assert carton_serials(serial_db) == ['X9', 'r1']


def test_in_out_close_warns_while_unserialised_stock_is_on_hand(serial_db):
    row = received_in_out_stock(serial_db, 2, ['R1', 'R2'])
    add_stock(serial_db, 4, location='DEST', container=None)  # From before IN_OUT: no receipt serials.
    allocation = allocate(serial_db, row, 1)
    carton = close('CARTON', (allocation, 1, ['X9']))
    assert carton.packing_close['serial_warnings'][0]['serial_number'] == 'X9'
    assert 'serial_override' not in carton.packing_close


def test_known_serial_count_drives_the_in_out_warning(serial_db):
    received_in_out_stock(serial_db, 2, ['R1', 'R2'])
    assert not serials.has_units_without_known_serial(serial_db, PRODUCT)
    write_off(['F1'], quantity=1, reason_code='FOUND', location_id='DEST', container_id=None)
    assert not serials.has_units_without_known_serial(serial_db, PRODUCT)
    add_stock(serial_db, 1, location='DEST', container=None)  # A unit with no recorded serial.
    assert serials.has_units_without_known_serial(serial_db, PRODUCT)
    write_off(['R2'])
    # Two units known (R1, F1), three on hand.
    assert serials.has_units_without_known_serial(serial_db, PRODUCT)


def test_in_out_suspense_write_off_needs_no_serials_and_is_reported(serial_db):
    set_mode(serial_db, 'IN_OUT')
    add_stock(serial_db, 2, location='SUSPENSE', container=None)
    result = write_off(None, quantity=-1, location_id='SUSPENSE', container_id=None)
    assert result['unnamed_serial_quantity'] == 1
    named = write_off(['W1'], location_id='SUSPENSE', container_id=None)
    assert named['unnamed_serial_quantity'] == 0
    assert status('W1') == serials.STATUS_REMOVED


def test_in_out_close_rejects_shipped_serial(serial_db):
    row = received_in_out_stock(serial_db, 3, ['R1', 'R2', 'R3'])
    allocation = allocate(serial_db, row, 3)
    close('CARTON', (allocation, 1, ['R1']))
    shipping.add_lines_from_containers('SHIP', container_ids=['CARTON'])
    shipping.ship_outbound_shipment('SHIP')
    remaining = serial_db.query(Allocations).filter_by(status='ALLOCATED').one().id
    with pytest.raises(serials.SerialStatusBlocked, match='R1 is shipped'):
        close('CARTON-2', (remaining, 1, ['R1']))


def packed_carton(session, mode='OUT', found=('A1', 'A2')):
    set_mode(session, mode)
    row = add_stock(session, len(found))
    allocation = allocate(session, row, len(found))
    close('CARTON', (allocation, len(found), list(found)))
    return session.query(Allocations).filter_by(status='COMMITTED').order_by(Allocations.id).all()


def test_moving_stock_out_of_its_carton_clears_its_serial(serial_db):
    allocations = packed_carton(serial_db)
    inventory.move_allocated(allocations[0].id, 1, 'DEST', 'TOTE-2')
    rows = {row.container_id: row for row in serial_db.query(Inventory).filter(Inventory.product_id == PRODUCT)}
    assert rows['TOTE-2'].serial_number is None
    assert rows['CARTON'].serial_number == 'A2'
    # The history keeps the serial; the unpick shows as in the warehouse.
    assert status('A1') == serials.STATUS_IN_WAREHOUSE


def unpick(session, allocations):
    """Release packed (COMMITTED) stock: only an explicit unpick or unpack may."""
    inventory.release_allocations(session, [(allocation, None) for allocation in allocations], allow_committed=True)
    session.commit()


def test_manual_deallocation_refuses_packed_stock(serial_db):
    allocations = packed_carton(serial_db)
    with pytest.raises(inventory.AllocationCommittedError):
        inventory.deallocate_allocation(allocations[0].id)
    with pytest.raises(inventory.AllocationCommittedError):
        inventory.deallocate_container_allocations('CARTON')
    assert carton_serials(serial_db) == ['A1', 'A2']


def test_deallocation_clears_serial_and_line_merges(serial_db):
    allocations = packed_carton(serial_db)
    unpick(serial_db, allocations[:1])
    unpick(serial_db, allocations[1:])
    assert carton_serials(serial_db) == [None, None]
    assert status('A2') == serials.STATUS_IN_WAREHOUSE
    inventory.merge_inventory_records('DEST')
    assert serial_db.query(Inventory).filter_by(container_id='CARTON', product_id=PRODUCT).one().quantity == 2


def test_whole_carton_move_keeps_serials_but_exploding_destination_clears(serial_db):
    packed_carton(serial_db)
    inventory.move_container('CARTON', 'SOURCE', allocation_policy='allow_all_stock_moves')
    assert carton_serials(serial_db) == ['A1', 'A2']
    inventory.move_container('CARTON', 'FLOOR', allocation_policy='allow_all_stock_moves')
    rows = serial_db.query(Inventory).filter_by(location_id='FLOOR').all()
    assert [row.serial_number for row in rows] == [None, None]


def test_full_lines_keep_serials_on_unpick(serial_db):
    allocations = packed_carton(serial_db, mode='FULL')
    unpick(serial_db, allocations[:1])
    inventory.move_container('CARTON', 'FLOOR', allocation_policy='allow_all_stock_moves')
    assert sorted(row.serial_number for row in serial_db.query(Inventory).filter_by(location_id='FLOOR')) == ['A1', 'A2']


# ---------------------------------------------------------------------------
# IN_OUT: write-offs and found stock; status transitions
# ---------------------------------------------------------------------------

def test_in_out_write_off_stamps_then_removes(serial_db):
    set_mode(serial_db, 'IN_OUT')
    add_stock(serial_db, 5)
    with pytest.raises(ValueError, match='records serials on write-offs'):
        write_off(None, quantity=-1)
    serial_db.rollback()
    with pytest.raises(ValueError, match='expected 2, got 1'):
        write_off(['W1'], quantity=-2)
    serial_db.rollback()
    result = write_off(['W1', 'w2'])
    assert result['serial_numbers'] == ['W1', 'w2']
    assert serial_db.query(Inventory).filter_by(product_id=PRODUCT).one().quantity == 3
    entries = serial_db.query(InventoryTransactionLog).filter(
        func.upper(InventoryTransactionLog.serial_number) == 'W1',
    ).order_by(InventoryTransactionLog.id).all()
    assert [(entry.event_type, entry.change_type, entry.quantity_change) for entry in entries] == [
        ('INSERT', 'ADJUSTMENT', 1), ('DELETE', 'ADJUSTMENT', -1),
    ]
    assert status('w1') == serials.STATUS_REMOVED


def test_in_out_found_stock_stamps_then_clears_and_merges(serial_db):
    set_mode(serial_db, 'IN_OUT')
    add_stock(serial_db, 2)
    with pytest.raises(ValueError, match='records serials on found stock'):
        write_off(None, quantity=2, reason_code='FOUND')
    serial_db.rollback()
    write_off(['F1', 'F2'], quantity=2, reason_code='FOUND')
    rows = serial_db.query(Inventory).filter_by(product_id=PRODUCT).all()
    assert [(row.quantity, row.serial_number) for row in rows] == [(4, None)]
    assert status('F1') == serials.STATUS_IN_WAREHOUSE
    with pytest.raises(ValueError, match='expected 1, got 2'):
        write_off(['F3', 'F4'], quantity=1, reason_code='FOUND')


def test_full_found_stock_keeps_one_line_per_serial(serial_db):
    set_mode(serial_db, 'FULL')
    write_off(['F1', 'F2'], quantity=2, reason_code='FOUND')
    assert sorted(row.serial_number for row in serial_db.query(Inventory).filter_by(product_id=PRODUCT)) == ['F1', 'F2']
    with pytest.raises(ValueError, match='already on hand'):
        write_off(['f1'], quantity=1, reason_code='FOUND')


def test_other_modes_reject_serials_on_found_stock(serial_db):
    set_mode(serial_db, 'OUT')
    with pytest.raises(ValueError, match='does not record serials on found stock'):
        write_off(['F1'], quantity=1, reason_code='FOUND')


def test_serial_status_follows_receipt_pack_ship_return_and_write_off(serial_db):
    assert status('R1') == serials.STATUS_UNKNOWN
    row = received_in_out_stock(serial_db, 2, ['R1', 'R2'])
    assert status('r1') == serials.STATUS_IN_WAREHOUSE
    allocation = allocate(serial_db, row, 1)
    close('CARTON', (allocation, 1, ['R1']))
    on_hand = serials.serial_status(PRODUCT, 'R1')
    assert (on_hand['status'], on_hand['container_id']) == ('ON_HAND', 'CARTON')
    shipping.add_lines_from_containers('SHIP', container_ids=['CARTON'])
    shipping.ship_outbound_shipment('SHIP')
    assert status('R1') == serials.STATUS_SHIPPED
    # A return receipt makes the serial in the warehouse again.
    receiving.receive(PRODUCT, owner_id='OWNER', quantity=1, location='DEST', serial_numbers=['R1'])
    assert status('R1') == serials.STATUS_IN_WAREHOUSE
    write_off(['R1'], location_id='DEST', container_id=None)
    assert status('R1') == serials.STATUS_REMOVED
    history = serials.serial_history(PRODUCT, 'r1')
    assert [event['source'] for event in history][0] == 'receipt'
    assert {event['status'] for event in history} >= {'IN_WAREHOUSE', 'SHIPPED', 'REMOVED'}


def test_any_mode_change_is_timestamped_by_the_database(serial_db):
    assert serial_db.get(Products, PRODUCT).serial_capture_changed_at is None
    serial_db.execute(text("UPDATE wms.products SET serial_capture = 'IN' WHERE id = :id"), {'id': PRODUCT})
    serial_db.commit()
    serial_db.expire_all()
    first = serial_db.get(Products, PRODUCT).serial_capture_changed_at
    assert first is not None
    serial_db.execute(text("UPDATE wms.products SET description = 'same mode' WHERE id = :id"), {'id': PRODUCT})
    serial_db.commit()
    serial_db.expire_all()
    assert serial_db.get(Products, PRODUCT).serial_capture_changed_at == first


def test_serial_locks_are_bucketed_per_product(serial_db):
    serials.lock_serials(serial_db, PRODUCT, [f'S{n}' for n in range(500)])
    serials.lock_serials(serial_db, 'OTHER', ['S1'])
    held = serial_db.execute(text(
        "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND pid = pg_backend_pid()"
    )).scalar()
    serial_db.rollback()
    assert held == serials.SERIAL_LOCK_BUCKETS + 1
    assert serials.serial_lock_bucket('ab1') == serials.serial_lock_bucket('AB1')


def test_writing_off_a_held_serial_confirms_the_loss(serial_db):
    set_mode(serial_db, 'FULL')
    row = add_stock(serial_db, 1, serial='S1')
    hold = Allocations(inventory_id=row.id, quantity=1, status='ALLOCATED', allocation_type='SHORT_HOLD')
    serial_db.add(hold)
    serial_db.commit()
    result = write_off(['S1'])
    assert result['released_short_hold_ids'] == [hold.id]
    serial_db.expire_all()
    assert serial_db.get(Allocations, hold.id).status == 'RELEASED'
    assert status('S1') != 'ON_HAND'


def test_writing_off_an_allocated_serial_reallocates_its_order_line(serial_db):
    set_mode(serial_db, 'FULL')
    row = add_stock(serial_db, 1, serial='S1')
    allocation_id = allocate(serial_db, row, 1)
    result = write_off(['S1'])
    assert result['reallocated_allocation_ids'] == [allocation_id]
    serial_db.expire_all()
    assert serial_db.get(Allocations, allocation_id).status == 'RELEASED'
    queued = serial_db.query(AllocationQueue).one()
    assert (queued.orderline_id, queued.requested_quantity) == ('OL-SER', 10)



# ---------------------------------------------------------------------------
# Set-based moves: a carton costs the same statements however many serials
# ---------------------------------------------------------------------------

def count_statements(session, action):
    bind = session.get_bind()
    statements = []

    def record(_conn, _cursor, statement, *_args):
        statements.append(statement)

    event.listen(bind, 'before_cursor_execute', record)
    try:
        action()
    finally:
        event.remove(bind, 'before_cursor_execute', record)
    return len(statements)


def big_orderline(session, quantity):
    session.add(Orderlines(id='OL-BIG', order_id='ORDER', product_id=PRODUCT, owner_id='OWNER',
                           ordered_quantity=quantity, fulfilment_quantity=quantity))
    session.commit()


def test_carton_close_statements_do_not_grow_with_serials(serial_db):
    set_mode(serial_db, 'OUT')
    big_orderline(serial_db, 100)
    few = allocate(serial_db, add_stock(serial_db, 3), 3, 'OL-BIG')
    few_statements = count_statements(serial_db, lambda: close('C-FEW', (few, 3, ['S1', 'S2', 'S3'])))
    many_serials = [f'M{n:03d}' for n in range(60)]
    many = allocate(serial_db, add_stock(serial_db, 60), 60, 'OL-BIG')
    many_statements = count_statements(serial_db, lambda: close('C-MANY', (many, 60, many_serials)))
    # Only the serial bucket locks (at most one per bucket) grow with the serials.
    assert many_statements <= few_statements + serials.SERIAL_LOCK_BUCKETS
    lines = serial_db.query(Inventory).filter_by(container_id='C-MANY').all()
    assert sorted(line.serial_number for line in lines) == many_serials
    assert {line.quantity for line in lines} == {1}
    committed = serial_db.query(Allocations).filter(Allocations.inventory_id.in_([line.id for line in lines]))
    assert {(a.quantity, a.status) for a in committed} == {(1, 'COMMITTED')} and committed.count() == 60
    assert serial_db.query(Inventory).filter_by(container_id='TOTE', product_id=PRODUCT).count() == 0
    arrivals = serial_db.query(InventoryTransactionLog).filter(
        InventoryTransactionLog.serial_number.in_(many_serials), InventoryTransactionLog.quantity_change == 1,
    ).all()
    assert len(arrivals) == 60
    assert {(log.change_type, log.change_source) for log in arrivals} == {('MOVE', 'packing.close')}


def test_bulk_line_move_is_one_update_logged_under_its_own_action(serial_db):
    set_mode(serial_db, 'FULL')
    lines = [add_stock(serial_db, 1, serial=f'F{n}') for n in range(3)]
    allocation_ids = [allocate(serial_db, line, 1) for line in lines]
    line_ids = [line.id for line in lines]
    # Loose at the destination: no container record to save, nothing pending,
    # so no flush sends the audit context and the move must send it itself.
    results = inventory.move_allocated_lines(allocation_ids, 'DEST', change_source='test.bulk')
    serial_db.commit()
    assert [result['moved_inventory_id'] for result in results] == line_ids
    moved = serial_db.query(Inventory).filter(Inventory.id.in_(line_ids)).order_by(Inventory.id).all()
    assert [(row.location_id, row.container_id, row.serial_number) for row in moved] == [
        ('DEST', None, 'F0'), ('DEST', None, 'F1'), ('DEST', None, 'F2'),
    ]
    # The allocations follow their lines untouched.
    assert sorted(a.inventory_id for a in serial_db.query(Allocations).filter(Allocations.id.in_(allocation_ids))) == line_ids
    logs = serial_db.query(InventoryTransactionLog).filter(
        InventoryTransactionLog.inventory_id.in_(line_ids), InventoryTransactionLog.to_location_id == 'DEST',
    ).all()
    assert len(logs) == 3
    assert {(log.change_type, log.change_source) for log in logs} == {('MOVE', 'test.bulk')}


def test_packing_full_serial_lines_moves_them_in_place(serial_db):
    set_mode(serial_db, 'FULL')
    big_orderline(serial_db, 100)
    lines = [add_stock(serial_db, 1, serial=f'P{n}') for n in range(5)]
    allocation_ids = [allocate(serial_db, line, 1, 'OL-BIG') for line in lines]
    carton = close('CARTON', *[(allocation_id, 1, None) for allocation_id in allocation_ids])
    assert sorted(move['moved_inventory_id'] for move in carton.packing_close['moves']) == [line.id for line in lines]
    assert carton_serials(serial_db) == ['P0', 'P1', 'P2', 'P3', 'P4']
    assert {a.status for a in serial_db.query(Allocations).filter(Allocations.id.in_(allocation_ids))} == {'COMMITTED'}


def test_bulk_line_move_refuses_part_of_a_line(serial_db):
    row = add_stock(serial_db, 4)
    allocation = allocate(serial_db, row, 2)
    with pytest.raises(ValueError, match='whole stock line'):
        inventory.move_allocated_lines([allocation], 'DEST')
    serial_db.rollback()
