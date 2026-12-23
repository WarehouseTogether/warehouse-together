"""Atomic bulk PO receiving uses the same engine as individual receipts."""
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import func

from tests.web.engine.receive.test_receiving_postgres import receiving_db
from Web.engine.receiving.purchase_order import receive_purchase_order
from Web.engine.receiving.service import receive
from Web.models import InboundOrders, InboundOrderLines, Inventory, Receipts

pytestmark = pytest.mark.skipif(os.environ.get('RECEIVING_POSTGRES_TESTS') != '1', reason='requires local PostgreSQL')


def test_receive_all_stores_owner_and_only_remaining_quantity(receiving_db):
    session = receiving_db
    receive('SKU', 4, 'RECV', purchase_order_line_id='POL')
    result = receive_purchase_order('PO', 'RECV')
    assert result['received_quantity'] == 6
    assert result['received_line_count'] == 1
    assert {r.owner_id for r in session.query(Receipts)} == {'OWNER'}
    assert {i.owner_id for i in session.query(Inventory)} == {'OWNER'}
    assert session.query(func.sum(Inventory.quantity)).scalar() == 10
    assert receive_purchase_order('PO', 'RECV')['received_quantity'] == 0
    assert session.query(Receipts).count() == 2


def test_receive_all_rolls_back_earlier_lines_when_later_line_fails(receiving_db):
    session = receiving_db
    session.add(InboundOrderLines(id='ZZ-INVALID', inbound_order_id='PO', product_id='MISSING', expected_quantity=3, status='OPEN'))
    session.commit()
    with pytest.raises(ValueError, match='No product found'):
        receive_purchase_order('PO', 'RECV')
    assert session.query(Receipts).count() == 0
    assert session.query(Inventory).count() == 0


@pytest.mark.parametrize('status', ['CLOSED', 'CANCELLED', 'RECEIVED'])
def test_receive_all_rejects_terminal_orders(receiving_db, status):
    session = receiving_db
    session.get(InboundOrders, 'PO').status = status
    session.commit()
    with pytest.raises(ValueError, match='cannot be received'):
        receive_purchase_order('PO', 'RECV')
    assert session.query(Receipts).count() == 0


def test_receive_all_accepts_expected_below_received_as_no_remaining_demand(receiving_db):
    session = receiving_db
    receive('SKU', 4, 'RECV', purchase_order_line_id='POL')
    session.get(InboundOrderLines, 'POL').expected_quantity = 3
    session.commit()
    assert receive_purchase_order('PO', 'RECV')['received_quantity'] == 0
    assert session.query(func.sum(Inventory.quantity)).scalar() == 4


def test_concurrent_receive_all_cannot_duplicate_stock(receiving_db):
    sessions = receiving_db
    start = Barrier(2)
    def run():
        try:
            start.wait(timeout=5)
            return receive_purchase_order('PO', 'RECV')['received_quantity']
        finally:
            sessions.remove()
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: run(), range(2)))
    assert sorted(results) == [0, 10]
    assert sessions.query(Receipts).count() == 1
    assert sessions.query(func.sum(Inventory.quantity)).scalar() == 10


@pytest.mark.parametrize('restriction', ['in_lock', 'expiry'])
def test_receive_all_preserves_engine_location_and_traceability_checks(receiving_db, restriction):
    from Web.models import LocationLocks, Locations, Products
    session = receiving_db
    if restriction == 'in_lock':
        lock = LocationLocks(reason_code='TEST', comment='Test lock', in_lock=True, status='ACTIVE')
        session.add(lock)
        session.flush()
        session.get(Locations, 'RECV').location_lock_id = lock.id
        message = 'IN lock'
    else:
        session.get(Products, 'SKU').expiry_tracked = True
        message = 'expiry_date is required'
    session.commit()
    with pytest.raises(ValueError, match=message):
        receive_purchase_order('PO', 'RECV')
    assert session.query(Receipts).count() == 0
    assert session.query(Inventory).count() == 0
