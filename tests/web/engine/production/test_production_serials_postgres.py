# ruff: noqa: F401, F811 -- imported pytest fixtures
"""Production with serial products: FULL finished goods and IN_OUT/FULL components.

Set STOCK_POSTGRES_TESTS=1. Uses the disposable schema of ``production_db``.
"""

import os

import pytest
from sqlalchemy import func

from Web.engine.inventory import serials
from Web.engine.production import service
from Web.models import Inventory, InventoryTransactionLog, Products, Receipts
from tests.web.engine.production.test_production_postgres import order, post, production_db, recipe

pytestmark = pytest.mark.skipif(os.environ.get('STOCK_POSTGRES_TESTS') != '1', reason='isolated PostgreSQL tests')


def set_modes(session, **modes):
    for product_id, mode in modes.items():
        session.get(Products, product_id.replace('_', '-')).serial_capture = mode
    session.commit()


def lines(session, product_id):
    session.expire_all()
    return session.query(Inventory).filter(Inventory.product_id == product_id, Inventory.quantity > 0).all()


def test_full_output_and_serial_components_follow_the_receipt_and_write_off_rules(production_db):
    session = production_db
    session.add_all([
        Inventory(product_id='B', owner_id='OWNER', quantity=1, location_id='BENCH', serial_number='B1'),
        Inventory(product_id='B', owner_id='OWNER', quantity=1, location_id='BENCH', serial_number='B2'),
    ])
    session.commit()
    order(session)
    set_modes(session, KIT_A='FULL', A='IN_OUT', B='FULL')

    with pytest.raises(ValueError, match='Component A records serials on consumption'):
        post(session, quantity=2, serial_numbers=['K1', 'K2'], component_serials={'B': ['B1', 'B2']})
    session.rollback()
    with pytest.raises(ValueError, match='expected 2, got 1'):
        post(session, quantity=2, serial_numbers=['K1'],
             component_serials={'A': ['A1', 'A2', 'A3', 'A4'], 'B': ['b1', 'b2']})
    session.rollback()

    result = post(session, quantity=2, serial_numbers=['K1', 'k2'],
                  component_serials={'A': ['A1', 'A2', 'A3', 'A4'], 'B': ['b1', 'B2']})
    kits = lines(session, 'KIT-A')
    assert sorted((row.serial_number, row.quantity, row.receipt_id) for row in kits) == [
        ('K1', 1, result['output_receipt_id']), ('k2', 1, result['output_receipt_id']),
    ]
    assert sorted(result['inventory_ids']) == sorted(row.id for row in kits)
    receipt = session.get(Receipts, result['output_receipt_id'])
    assert receipt.received_attributes['serial_keys'] == ['K1', 'K2']
    # IN_OUT units without serials were stamped then consumed; FULL serial lines were removed by name.
    assert [(row.quantity, row.serial_number) for row in lines(session, 'A')] == [(16, None)]
    assert [(row.quantity, row.serial_number) for row in lines(session, 'B')] == [(10, None)]
    for product_id, serial in (('A', 'A3'), ('B', 'B1')):
        assert serials.serial_status(product_id, serial, session=session)['status'] == serials.STATUS_REMOVED
    assert serials.serial_status('KIT-A', 'K2', session=session)['status'] == serials.STATUS_ON_HAND
    consumed = {entry['product_id']: entry.get('serial_numbers') for entry in result['consumed']}
    assert consumed == {'A': ['A1', 'A2', 'A3', 'A4'], 'B': ['b1', 'B2']}


def test_full_component_serial_must_be_eligible_stock_at_the_bench(production_db):
    session = production_db
    session.add(Inventory(product_id='B', owner_id='OWNER', quantity=1, location_id='STOCK', serial_number='FAR'))
    session.commit()
    order(session)
    set_modes(session, B='FULL')
    with pytest.raises(service.Conflict, match='FAR of B is on hand at STOCK'):
        post(session, quantity=1, component_serials={'B': ['FAR']})
    session.rollback()
    with pytest.raises(ValueError, match='does not record serials on consumption'):
        post(session, quantity=1, component_serials={'A': ['X1', 'X2'], 'B': ['N1']})


def test_in_output_records_serials_on_the_receipt_only(production_db):
    session = production_db
    order(session)
    set_modes(session, KIT_A='IN')
    result = post(session, quantity=2, serial_numbers=['K1', 'K2'])
    assert [(row.quantity, row.serial_number) for row in lines(session, 'KIT-A')] == [(2, None)]
    assert session.get(Receipts, result['output_receipt_id']).received_attributes['serial_numbers'] == ['K1', 'K2']
    with pytest.raises(ValueError, match='already on hand|expected 1'):
        post(session, quantity=1, version=2, key='build2')
