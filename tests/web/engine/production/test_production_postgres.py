"""Production correctness with full model constraints and real inventory triggers.

Set STOCK_POSTGRES_TESTS=1. Each test owns a disposable schema, including its
functions. Never modifies application schemas or warehouse stock.
"""

import importlib
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from uuid import uuid4

import pytest
from flask import Flask, g
from flask_smorest import Api
from sqlalchemy import create_engine, event, func, text
from sqlalchemy.orm import scoped_session, sessionmaker
from sqlalchemy.schema import CreateSchema, DropSchema

from Web import audit
from Web.database import db
from Web.engine.production import service
from Web.models import (
    Allocations,
    Clients,
    Inventory,
    InventoryLots,
    InventoryTransactionLog,
    LocationTypes,
    Locations,
    Owners,
    ProductUOM,
    Products,
    Receipts,
    UOM,
    WorkOrder,
    WorkOrderCompletion,
)
from tests.web.engine.inventory.test_conditions_postgres import AuditedSession

pytestmark = pytest.mark.skipif(os.environ.get('STOCK_POSTGRES_TESTS') != '1', reason='isolated PostgreSQL tests')


@pytest.fixture
def production_db(monkeypatch):
    from Web.config import SQLALCHEMY_DATABASE_URI
    from deployment.engine_setup.core import _load_inventory_audit_sql

    schema = 'production_test_' + uuid4().hex
    engine = create_engine(os.environ.get('STOCK_POSTGRES_TEST_URL', SQLALCHEMY_DATABASE_URI))
    bind = engine.execution_options(schema_translate_map={'wms': schema, 'engine': schema, None: schema})

    @event.listens_for(engine, 'before_cursor_execute', retval=True)
    def isolate(_conn, _cursor, statement, parameters, _context, _many):
        return statement.replace('wms.', schema + '.').replace('engine.', schema + '.').replace(
            'public.inventory_', schema + '.inventory_'
        ), parameters

    with bind.begin() as connection:
        connection.execute(CreateSchema(schema))
        db.metadata.create_all(connection)
        legacy = importlib.import_module('Web.alembic.versions.20260405_120001_inventory_audit_context_refactor')
        legacy._create_audit_context_function(connection)
        functions, wrappers = _load_inventory_audit_sql()
        for sql in [*functions.values(), *wrappers.values()]:
            connection.execute(text(sql))
        for action in ('insert', 'update', 'delete'):
            connection.execute(
                text(
                    f'CREATE TRIGGER inventory_txlog_{action} AFTER {action.upper()} ON wms.inventory '
                    f'FOR EACH ROW EXECUTE FUNCTION public.inventory_txlog_{action}_fn()'
                )
            )
    sessions = scoped_session(sessionmaker(bind=bind, class_=AuditedSession))
    monkeypatch.setattr(db, 'session', sessions)
    monkeypatch.setattr(audit, '_table_exists', lambda *_args: True)
    try:
        sessions.add_all(
            [UOM(code='EA', name='Each'), Clients(id='CLIENT', name='Client'), Clients(id='OTHER', name='Other')]
        )
        sessions.flush()
        sessions.add_all(
            [
                Owners(id='OWNER', name='Owner', client_id='CLIENT'),
                Owners(id='OTHER', name='Other', client_id='OTHER'),
                LocationTypes(id='KIT', pick_from=False, replenish_from=False),
                LocationTypes(id='BIN'),
            ]
        )
        sessions.flush()
        sessions.add_all([Locations(id='BENCH', location_type_id='KIT'), Locations(id='STOCK', location_type_id='BIN')])
        for product_id in ('KIT-A', 'A', 'B'):
            sessions.add(Products(id=product_id, client_id='CLIENT', description=product_id))
            sessions.add(ProductUOM(product_id=product_id, uom_code='EA', conversion_factor=1))
        sessions.flush()
        sessions.add_all(
            [
                Inventory(product_id='A', owner_id='OWNER', quantity=20, location_id='BENCH'),
                Inventory(product_id='B', owner_id='OWNER', quantity=10, location_id='BENCH'),
            ]
        )
        sessions.commit()
        yield sessions
    finally:
        sessions.remove()
        with bind.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        engine.dispose()


def recipe(session, **overrides):
    payload = dict(
        code='KIT-A',
        product_id='KIT-A',
        output_quantity=1,
        lines=[dict(product_id='A', quantity=2), dict(product_id='B', quantity=1)],
    )
    payload.update(overrides)
    bom = service.create_bom(payload, 'tester')
    bom = service.update_bom(bom['id'], dict(expected_version=bom['version'], status='RELEASED'), 'tester')
    session.commit()
    return bom


def order(session, *, order_id='WO1', quantity=10, bom=None):
    bom = bom or recipe(session)
    result = service.create_order(
        dict(id=order_id, bom_id=bom['id'], owner_id='OWNER', location_id='BENCH', quantity=quantity, release=True),
        'tester',
    )
    session.commit()
    return result


def post(session, *, order_id='WO1', quantity=6, version=1, key='build1', **extra):
    result = service.complete_order(
        order_id, dict(request_id=key, quantity=quantity, expected_version=version, **extra), 'tester'
    )
    session.commit()
    return result


def quantities(session):
    return dict(session.query(Inventory.product_id, func.sum(Inventory.quantity)).group_by(Inventory.product_id).all())


def test_partial_completion_retry_finish_and_normal_move(production_db):
    session = production_db
    order(session)
    result = post(session)
    assert quantities(session) == {'A': 8, 'B': 4, 'KIT-A': 6}
    assert result['status'] == 'IN_PROGRESS'
    assert post(session) == result
    assert session.query(WorkOrderCompletion).count() == 1
    history = service.completion_data(session.get(WorkOrderCompletion, result['id']), history=True)['transactions']
    assert sum(r['quantity_change'] for r in history if r['change_type'] == 'PRODUCTION_CONSUME') == -18
    final = post(session, quantity=4, version=2, key='build2')
    assert final['status'] == 'COMPLETED'
    assert quantities(session) == {'KIT-A': 10}
    from Web.engine.inventory.service import move_loose

    move_loose(
        from_location_id='BENCH', to_location_id='STOCK', product_id='KIT-A', owner_id='OWNER', quantity_to_move=10
    )
    assert session.query(func.sum(Inventory.quantity)).filter_by(location_id='STOCK').scalar() == 10
    assert session.query(WorkOrderCompletion).count() == 2


def test_failure_after_component_consumption_rolls_everything_back(production_db, monkeypatch):
    session = production_db
    order(session)
    before = session.query(InventoryTransactionLog).count()

    def fail(*_args):
        raise ValueError('injected after stock writes')

    monkeypatch.setattr(service, '_validate_container_contents_colocated', fail)
    with pytest.raises(ValueError, match='injected'):
        post(session)
    session.rollback()
    assert quantities(session) == {'A': 20, 'B': 10}
    assert session.query(Receipts).count() == session.query(WorkOrderCompletion).count() == 0
    assert session.query(InventoryTransactionLog).count() == before
    assert session.get(WorkOrder, 'WO1').version == 1


@pytest.mark.parametrize('problem', ['shortage', 'allocated', 'blocked', 'expired', 'wrong-owner'])
def test_ineligible_or_insufficient_components_do_not_produce_stock(production_db, problem):
    session = production_db
    order(session)
    row = session.query(Inventory).filter_by(product_id='B').one()
    if problem == 'shortage':
        row.quantity = 5
    if problem == 'allocated':
        session.add(Allocations(inventory_id=row.id, quantity=5, status='ALLOCATED'))
    if problem == 'blocked':
        row.condition_code = 'DAMAGED'
    if problem == 'expired':
        row.expiry_date = date(2000, 1, 1)
    if problem == 'wrong-owner':
        row.owner_id = 'OTHER'
    session.commit()
    with pytest.raises(service.Conflict, match='Insufficient'):
        post(session)
    session.rollback()
    assert 'KIT-A' not in quantities(session)
    assert session.query(WorkOrderCompletion).count() == 0


def test_recipe_immutable_copy_and_original_order_keeps_recipe(production_db):
    session = production_db
    original = recipe(session)
    order(session, bom=original)
    with pytest.raises(service.Conflict, match='immutable'):
        service.update_bom(original['id'], dict(expected_version=2, output_quantity=2), 'tester')
    session.rollback()
    second = service.create_bom(dict(copy_from_id=original['id']), 'tester')
    assert second['revision'] == 2
    service.change_line(second['id'], dict(expected_version=1, quantity=3), product_id='A')
    session.commit()
    post(session)
    assert quantities(session)['A'] == 8


def test_changed_payload_stale_version_overproduction_and_terminal_guards(production_db):
    session = production_db
    order(session)
    post(session)
    for kwargs in (dict(quantity=5), dict(key='new'), dict(quantity=5, version=2, key='too-many')):
        with pytest.raises(service.Conflict):
            post(session, **kwargs)
        session.rollback()
    service.update_order('WO1', dict(expected_version=2, status='CLOSED_SHORT', reason='Stop requested'), 'tester')
    session.commit()
    with pytest.raises(service.Conflict):
        post(session, quantity=1, version=3, key='after-close')
    session.rollback()
    assert quantities(session) == {'A': 8, 'B': 4, 'KIT-A': 6}


def test_fractional_batches_and_cycles_rejected(production_db):
    session = production_db
    bom = recipe(session, output_quantity=2, lines=[dict(product_id='A', quantity=1)])
    with pytest.raises(ValueError, match='fractional'):
        order(session, bom=bom, quantity=1)
    session.rollback()
    nested = service.create_bom(dict(code='A', product_id='A', lines=[dict(product_id='KIT-A', quantity=1)]), 'tester')
    with pytest.raises(ValueError, match='recursive'):
        service.update_bom(nested['id'], dict(expected_version=1, status='RELEASED'), 'tester')
    session.rollback()


def test_concurrent_retries_and_competing_work_orders(production_db):
    session = production_db
    bom = recipe(session)
    order(session, bom=bom)
    order(session, bom=bom, order_id='WO2')

    def run(order_id, key):
        try:
            return post(session, order_id=order_id, quantity=10, key=key)
        except service.Conflict as exc:
            session.rollback()
            return str(exc)
        finally:
            session.remove()

    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(run, 'WO1', 'same')
        b = pool.submit(run, 'WO1', 'same')
        assert a.result(timeout=15) == b.result(timeout=15)
    session.remove()
    assert session.query(WorkOrderCompletion).count() == 1
    assert isinstance(run('WO2', 'second'), str)
    assert quantities(session) == {'KIT-A': 10}


def test_expiry_lots_and_audit_survive_lot_edit(production_db):
    session = production_db
    for pid in ('A', 'KIT-A'):
        product = session.get(Products, pid)
        product.lot_tracked = product.expiry_tracked = True
    lot = InventoryLots(owner_id='OWNER', product_id='A', lot_code='A-LOT', attributes={'original': 'yes'})
    session.add(lot)
    session.flush()
    row = session.query(Inventory).filter_by(product_id='A').one()
    row.lot_id, row.expiry_date = lot.id, date(2030, 1, 1)
    session.commit()
    order(session)
    result = post(session, lot={'lot_code': 'KIT-LOT'})
    output = session.query(Inventory).filter_by(product_id='KIT-A').one()
    assert output.expiry_date == date(2030, 1, 1)
    lot.attributes = {'original': 'changed'}
    session.commit()
    audit_row = session.query(InventoryTransactionLog).filter_by(completion_id=result['id'], from_product_id='A').one()
    assert audit_row.old_row['lot_snapshot']['attributes'] == {'original': 'yes'}


def test_audit_required_and_context_not_leaked(production_db):
    session = production_db
    order(session)
    post(session)
    row = session.query(Inventory).filter_by(product_id='A').one()
    row.quantity += 1
    session.commit()
    latest = session.query(InventoryTransactionLog).order_by(InventoryTransactionLog.id.desc()).first()
    assert latest.completion_id is None
    session.execute(text('ALTER TABLE wms.inventory DISABLE TRIGGER inventory_txlog_insert'))
    session.commit()
    with pytest.raises(service.Conflict, match='audit'):
        post(session, quantity=1, version=2, key='missing-audit')
    session.rollback()
    assert session.query(WorkOrderCompletion).count() == 1


@pytest.fixture
def api_client(production_db, monkeypatch):
    from Web.api import auth_utils
    from Web.api.production import boms_blp, work_orders_blp

    app = Flask(__name__)
    app.config.update(TESTING=True, API_TITLE='Production', API_VERSION='v1', OPENAPI_VERSION='3.0.2')
    api = Api(app)
    api.register_blueprint(boms_blp)
    api.register_blueprint(work_orders_blp)

    def authenticated():
        g.audit_actor = {'username': 'test-key'}
        g.api_key_name = 'test-key'

    monkeypatch.setattr(auth_utils, 'validate_session_or_api_key', authenticated)
    yield app.test_client()


def test_api_contract_and_creation_retries(production_db, api_client):
    client = api_client
    response = client.post(
        '/api/boms',
        json=dict(
            code='K',
            product_id='KIT-A',
            output_quantity=1,
            lines=[dict(product_id='A', quantity=2), dict(product_id='B', quantity=1)],
        ),
    )
    assert response.status_code == 201, response.json
    bid = response.json['data']['id']
    assert client.patch(f'/api/boms/{bid}', json=dict(expected_version=1, status='RELEASED')).status_code == 200
    payload = dict(id='API-WO', bom_id=bid, owner_id='OWNER', location_id='BENCH', quantity=10, release=True)
    assert client.post('/api/work-orders', json=payload).status_code == 201
    assert client.post('/api/work-orders', json=payload).status_code == 201
    assert client.post('/api/work-orders', json=dict(payload, quantity=9)).status_code == 409
    assert production_db.query(WorkOrder).count() == 1
    payload = dict(request_id='api-build', quantity=6, expected_version=1)
    response = client.post('/api/work-orders/API-WO/completions', json=payload)
    assert response.status_code == 201, response.json
    assert client.post('/api/work-orders/API-WO/completions', json=payload).json == response.json
    response = client.get('/api/work-orders/API-WO')
    assert response.status_code == 200, response.json
    detail = response.json['data']
    assert detail['components'][0]['remaining_quantity'] == 8
    assert client.post('/api/work-orders/API-WO/completions', json=dict(payload, quantity=1.5)).status_code == 400
    assert client.post('/api/work-orders/API-WO/completions', json=dict(payload, kind='REVERSAL')).status_code == 400


def test_additive_upgrade_and_stock_audit(production_db):
    """Exercise actual upgrade DDL, not just create_all model declarations."""
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    migration = importlib.import_module('Web.alembic.versions.20260928_120001_add_kitting')
    session = production_db
    bind = session.get_bind()
    session.remove()
    with bind.begin() as connection:
        connection.execute(text('ALTER TABLE wms.inventory_transaction_log DROP COLUMN completion_id'))
        for name in ('work_order_completions', 'work_orders', 'bom_lines', 'boms'):
            connection.execute(text('DROP TABLE wms.' + name))
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
    order(session)
    result = post(session)
    assert session.query(InventoryTransactionLog).filter_by(completion_id=result['id']).count() == 3


def test_concurrent_different_orders_cannot_consume_same_stock(production_db):
    session = production_db
    bom = recipe(session)
    order(session, bom=bom)
    order(session, bom=bom, order_id='WO2')

    def run(oid):
        try:
            post(session, order_id=oid, quantity=10)
            return True
        except service.Conflict:
            session.rollback()
            return False
        finally:
            session.remove()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, ['WO1', 'WO2']))
    session.remove()
    assert sorted(results) == [False, True]
    assert session.query(WorkOrderCompletion).count() == 1


def test_api_rejects_session_without_operational_role(production_db, api_client, monkeypatch):
    from Web.api import auth_utils

    def no_access():
        g.audit_actor = {}

    monkeypatch.setattr(auth_utils, 'validate_session_or_api_key', no_access)
    response = api_client.post('/api/work-orders', json={})
    assert response.status_code == 403


def test_browser_blank_date_and_flat_lot_fields(production_db, api_client):
    session = production_db
    bom = recipe(session)
    response = api_client.post(
        '/api/work-orders',
        json=dict(
            id='WO1',
            bom_id=bom['id'],
            owner_id='OWNER',
            location_id='BENCH',
            quantity=10,
            due_date='',
            notes=None,
            release=True,
        ),
    )
    assert response.status_code == 201, response.json
    response = api_client.post(
        '/api/work-orders/WO1/completions',
        json=dict(
            request_id='form1', quantity=6, expected_version=1, expiry_date='', lot_code='', output_container_id=''
        ),
    )
    assert response.status_code == 201, response.json
