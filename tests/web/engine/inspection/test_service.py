import os
from unittest.mock import patch
import pytest
from flask import Flask
from sqlalchemy import create_engine, inspect, text
from Web.database import db
from Web.models import (
    InspectionTypes,
    InspectionProfiles,
    ProductInspectionProfiles,
    Inventory,
    Products,
    Owners,
    Clients,
    UOM,
    ProductUOM,
    Inspections,
    InspectionResults,
)
from Web.engine.inspection import service
from tests.web.engine.inspection.test_definition import profile


@pytest.fixture(scope='module')
def app():
    url = os.environ.get('WT_INSPECTION_ENGINE_TEST_DATABASE_URL')
    if not url:
        pytest.skip('Set WT_INSPECTION_ENGINE_TEST_DATABASE_URL to an empty PostgreSQL database')
    app = Flask(__name__)
    app.config.update(SQLALCHEMY_DATABASE_URI=url, TESTING=True)
    db.init_app(app)
    with app.app_context():
        assert not inspect(db.engine).has_table('products', schema='wms')
        with db.engine.begin() as c:
            c.execute(text('CREATE SCHEMA IF NOT EXISTS wms'))
            c.execute(text('CREATE SCHEMA IF NOT EXISTS engine'))
        db.create_all()
        try:
            yield app
        finally:
            db.session.remove()
            db.drop_all()


@pytest.fixture
def stock(app):
    db.session.add_all([Clients(id='CLIENT', name='Client'), UOM(code='EA', name='Each')])
    db.session.flush()
    db.session.add(Owners(id='OWNER', client_id='CLIENT', name='Owner'))
    db.session.add(Products(id='PRODUCT', client_id='CLIENT', base_uom_code='EA'))
    db.session.flush()
    db.session.add(ProductUOM(product_id='PRODUCT', uom_code='EA', conversion_factor=1))
    db.session.add(InspectionTypes(id='RETURN', name='Returns'))
    db.session.flush()
    inventory = Inventory(id=1, product_id='PRODUCT', owner_id='OWNER', quantity=1)
    db.session.add(inventory)
    db.session.flush()
    try:
        yield inventory
    finally:
        db.session.rollback()


def configure():
    service.save_profile(profile())
    db.session.get(InspectionTypes, 'RETURN').default_inspection_profile_id = 'RETURN'
    db.session.flush()


def command(state, key, **extra):
    return service.submit(
        state['id'], {'step_code': key, 'revision': state['revision'], 'request_key': f'key-{key}', **extra}
    )


def test_default_override_and_no_inspection(stock):
    assert service.start(stock.id, 'RETURN', 'start')['inspection_required'] is False
    configure()
    assert service.resolve_profile('PRODUCT', 'RETURN')['id'] == 'RETURN'
    other = profile()
    other['id'] = 'OTHER'
    service.save_profile(other)
    db.session.add(
        ProductInspectionProfiles(product_id='PRODUCT', inspection_type_id='RETURN', inspection_profile_id='OTHER')
    )
    db.session.flush()
    assert service.resolve_profile('PRODUCT', 'RETURN')['id'] == 'OTHER'
    db.session.get(InspectionProfiles, 'OTHER').active = False
    with pytest.raises(ValueError, match='inactive'):
        service.resolve_profile('PRODUCT', 'RETURN')


def test_resume_retry_snapshot_and_completion(stock):
    configure()
    state = service.start(stock.id, 'RETURN', 'start')
    assert service.start(stock.id, 'RETURN', 'other-key')['id'] == state['id']
    changed = profile()
    changed['steps'][0]['label'] = 'New label'
    service.save_profile(changed)
    assert service.state(state['id'])['current_step']['label'] == 'Damaged?'
    payload = {'step_code': 'damage', 'revision': 0, 'request_key': 'answer-1', 'answer': False}
    state = service.submit(state['id'], payload)
    assert service.submit(state['id'], payload)['revision'] == 1
    with pytest.raises(service.InspectionConflict):
        service.submit(state['id'], {**payload, 'answer': True})
    state = command(state, 'good')
    state = command(state, '__finish__')
    assert state['status'] == 'COMPLETED' and state['outcome'] == 'ACCEPT'
    assert command(state, '__finish__')['status'] == 'COMPLETED'
    assert stock.quantity == 1  # No hold, condition or adjustment side effect.


def test_stock_change_and_stale_revision_rejected(stock):
    configure()
    state = service.start(1, 'RETURN', 'start')
    stock.quantity = 2
    db.session.flush()
    with pytest.raises(service.InspectionConflict, match='Stock changed'):
        command(state, 'damage', answer=True)
    stock.quantity = 1
    with pytest.raises(service.InspectionConflict, match='changed'):
        service.submit(state['id'], {'step_code': 'damage', 'revision': 99, 'request_key': 'bad', 'answer': True})


def test_cancel_and_reinspect(stock):
    configure()
    state = service.start(1, 'RETURN', 'first')
    service.cancel(state['id'], state['revision'], 'Wrong goods selected')
    assert service.start(1, 'RETURN', 'second')['id'] != state['id']


def locations():
    from Web.models import LocationTypes, Locations

    db.session.add(LocationTypes(id='QC', name='QC'))
    db.session.flush()
    db.session.add_all([Locations(id='QC', location_type_id='QC'), Locations(id='RESTOCK', location_type_id='QC')])
    db.session.flush()


def test_move_is_exact_atomic_and_not_repeated(stock):
    locations()
    stock.location_id = 'QC'
    p = profile()
    p['steps'].insert(
        1,
        {
            'step_code': 'move',
            'step_type': 'ACTION',
            'label': 'Move goods',
            'configuration': {'action': 'MOVE_STOCK', 'location_id': 'RESTOCK'},
        },
    )
    service.save_profile(p)
    db.session.get(InspectionTypes, 'RETURN').default_inspection_profile_id = 'RETURN'
    db.session.flush()
    state = service.start(1, 'RETURN', 'start')
    state = command(state, 'damage', answer=False)
    with pytest.raises(ValueError, match='Confirm'):
        command(state, 'move', confirm_location='WRONG')
    assert stock.location_id == 'QC'
    assert db.session.query(InspectionResults).filter_by(step_code='move').one().status == 'PENDING'
    payload = {
        'step_code': 'move',
        'revision': state['revision'],
        'request_key': 'move-key',
        'confirm_location': 'RESTOCK',
    }
    state = service.submit(state['id'], payload)
    assert stock.location_id == 'RESTOCK'
    assert state['subject']['original']['location_id'] == 'QC'
    assert service.submit(state['id'], payload)['revision'] == state['revision']
    state = command(state, 'good')
    assert command(state, '__finish__')['status'] == 'COMPLETED'


def test_receiving_holds_stock_until_explicit_condition_change(stock):
    from Web.engine.receiving.service import receive
    from Web.models import Receipts

    locations()
    service.seed_types()
    configure()
    db.session.get(InspectionTypes, 'INBOUND').default_inspection_profile_id = 'RETURN'
    db.session.execute(text("SELECT setval(pg_get_serial_sequence('wms.inventory','id'), 10)"))
    receipt = receive(product_id='PRODUCT', quantity=3, location='QC', owner_id='OWNER', commit=False)
    inspection = db.session.query(Inspections).filter_by(receipt_id=receipt.id).one()
    assert inspection.context == 'INBOUND' and inspection.quantity == 3
    assert inspection.status == 'PENDING'
    goods = db.session.get(Inventory, inspection.inventory_id)
    assert goods.location_id == 'QC'
    from Web.engine.inventory.conditions import is_fulfillable
    assert not is_fulfillable(db.session, goods)
    state = command(service.state(inspection), 'damage', answer=False)
    state = command(state, 'good')
    command(state, '__finish__')
    assert goods.condition_code == service.RECEIPT_HOLD
    assert not is_fulfillable(db.session, goods)
    db.session.rollback()
    assert db.session.get(Receipts, receipt.id) is None
