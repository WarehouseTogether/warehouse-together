"""Independent regressions for committed outcomes, reconciliation and key scopes."""
import importlib.util
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace

import pytest
from flask import Flask, g, request
from flask_smorest import Api
from sqlalchemy import text
from sqlalchemy.schema import CreateTable

from Web.api import auth_utils, events, inventory, orders, scopes, products, client_owner, receipts, inbound_orders
from Web.database import db
from Web.models import (APIRequest, WarehouseEvent, InventorySnapshot, InventoryTransactionLog,
    WorkOrder, WorkOrderCompletion, Inventory, Orders, Orderlines,
    ProductUOM, ProductBarcode, Products, TaskHeader, APIKey, Containers)
from Web.engine.integration.requests import record_request, RequestConflict
from tests.web.engine.test_stock_regressions_postgres import stock_db

pytestmark = pytest.mark.skipif(os.environ.get('STOCK_POSTGRES_TESTS') != '1', reason='requires isolated PostgreSQL')


@pytest.fixture
def platform_db(stock_db):
    session = stock_db
    with session.get_bind().begin() as connection:
        for model in (APIRequest, WarehouseEvent, InventorySnapshot, InventoryTransactionLog,
                      WorkOrder, WorkOrderCompletion, ProductUOM, ProductBarcode, APIKey):
            connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
        spec = importlib.util.spec_from_file_location('integration_migration_test',
            'Web/alembic/versions/20261004_130001_integration_contracts.py')
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        migration.install_event_triggers(connection)
    return session


@pytest.fixture
def platform_app(platform_db, monkeypatch):
    app = Flask(__name__)
    app.config.update(TESTING=True, API_TITLE='Integration regression', API_VERSION='1', OPENAPI_VERSION='3.0.2')
    api = Api(app)
    for module in (events, inventory, orders, products, client_owner, receipts, inbound_orders):
        api.register_blueprint(module.blp)
    def authenticate():
        owner = request.headers.get('X-Test-Owner')
        client = request.headers.get('X-Test-Client')
        g.api_key = SimpleNamespace(id=int(request.headers.get('X-Test-Key', '1')), scopes=['*'],
            owner_ids=[owner] if owner else None, client_ids=[client] if client else None)
        g.api_key_name = 'regression'
        g.audit_actor = {}
        scopes.check_request_capability()
        return True
    monkeypatch.setattr(auth_utils, 'validate_session_or_api_key', authenticate)
    app.teardown_request(lambda _error: platform_db.remove())
    app.extensions['regression_spec'] = api.spec
    return app


def test_event_feed_waits_for_late_commit_and_never_loses_earlier_transaction(platform_db, platform_app):
    bind = platform_db.get_bind()
    first = bind.connect()
    second = bind.connect()
    try:
        first.execute(text("INSERT INTO engine.warehouse_events (transaction_id,event_type,resource,resource_id,payload) VALUES (txid_current(),'test.insert','test','slow','{}')"))
        second.execute(text("INSERT INTO engine.warehouse_events (transaction_id,event_type,resource,resource_id,payload) VALUES (txid_current(),'test.insert','test','fast','{}')"))
        second.commit()
        client = platform_app.test_client()
        empty = client.get('/api/events?filter[resource]=test').get_json()
        assert empty['data'] == []
        first.commit()
        result = client.get('/api/events?filter[resource]=test&limit=1&cursor=' + empty['meta']['next_cursor']).get_json()
        assert [row['resource_id'] for row in result['data']] == ['slow']
        assert result['meta']['has_more'] is True
        final = client.get('/api/events?filter[resource]=test&cursor=' + result['meta']['next_cursor']).get_json()
        assert [row['resource_id'] for row in final['data']] == ['fast']
    finally:
        first.rollback(); first.close(); second.close()


def test_actual_triggers_do_not_emit_rolled_back_or_uncommitted_changes(platform_db, platform_app):
    session = platform_db
    product = session.get(Products, 'SKU')
    product.description = 'Rolled back'
    session.flush()
    assert session.query(WarehouseEvent).count() == 1
    session.rollback()
    assert platform_app.test_client().get('/api/events').get_json()['data'] == []
    product = session.get(Products, 'SKU')
    product.description = 'Committed'
    session.commit()
    result = platform_app.test_client().get('/api/events?filter[resource]=products').get_json()
    assert result['data'][0]['payload']['data']['description'] == 'Committed'
    assert 'key_hash' not in str(result)


def test_snapshot_is_immutable_paged_actor_owned_and_has_overlap_cursor(platform_db, platform_app):
    client = platform_app.test_client()
    created = client.post('/api/inventory-snapshots', json={'owner_id': 'OWNER'})
    assert created.status_code == 201, created.get_json()
    snapshot = created.get_json()['data']
    platform_db.query(Inventory).update({'quantity': 22})
    platform_db.commit()
    result = client.get('/api/inventory-snapshots/' + snapshot['id']).get_json()
    assert result['data'][0]['quantity'] == 10
    assert result['meta']['snapshot']['event_cursor'] == snapshot['event_cursor']
    assert 'already be reflected' in result['meta']['snapshot']['event_overlap']
    assert client.get('/api/inventory-snapshots/' + snapshot['id'], headers={'X-Test-Key': '2'}).status_code == 404
    assert client.post('/api/inventory-snapshots', json={}, headers={'X-Test-Owner': 'OWNER'}).status_code == 403
    assert client.get('/api/inventory-snapshots/' + snapshot['id'], headers={'X-Test-Owner': 'OWNER'}).status_code == 403


def test_scoped_keys_do_not_expose_mixed_owner_order_headers(platform_db, platform_app):
    session = platform_db
    session.add_all([Orders(id='MIXED', client_id='CLIENT', status='NEW'),
        Orderlines(id='MIXED-A', order_id='MIXED', product_id='SKU', owner_id='OWNER', ordered_quantity=1, fulfilment_quantity=1),
        Orderlines(id='MIXED-B', order_id='MIXED', product_id='SKU', owner_id='OWNER-B', ordered_quantity=1, fulfilment_quantity=1)])
    session.commit()
    response = platform_app.test_client().get('/api/orders', headers={'X-Test-Owner': 'OWNER'})
    assert response.status_code == 200, response.get_json()
    assert {row['id'] for row in response.get_json()['data']} == {'ORDER'}
    assert platform_app.test_client().get('/api/orders/MIXED', headers={'X-Test-Owner': 'OWNER'}).status_code == 404


def test_scoped_inventory_transactions_hide_both_sides_of_owner_transfers(platform_db, platform_app):
    session = platform_db
    session.add_all([
        InventoryTransactionLog(transaction_id=1, event_type='UPDATE', inventory_id=1,
            old_row={'owner_id':'OWNER-B'}, new_row={'owner_id':'OWNER'}, from_product_id='FOREIGN', to_product_id='SKU'),
        InventoryTransactionLog(transaction_id=2, event_type='INSERT', inventory_id=2,
            new_row={'owner_id':'OWNER'}, to_product_id='SKU'),
    ])
    session.commit()
    client = platform_app.test_client()
    response = client.get('/api/inventory/transactions', headers={'X-Test-Owner': 'OWNER'})
    assert response.status_code == 200, response.get_json()
    assert [row['event_type'] for row in response.get_json()['data']] == ['INSERT']
    result = client.get('/api/events?filter[resource]=inventory-transactions', headers={'X-Test-Owner': 'OWNER'})
    assert result.status_code == 200, result.get_json()
    assert len(result.get_json()['data']) == 1
    assert 'FOREIGN' not in str(result.get_json())


def test_request_replay_is_atomic_and_concurrent(platform_db):
    session = platform_db
    barrier = Barrier(2)
    def worker():
        barrier.wait(timeout=5)
        def mutate():
            row = session.query(Inventory).with_for_update().one()
            row.quantity += 3
            return {'id': row.id, 'quantity': row.quantity}
        try:
            return record_request(session, 'actor', 'operation', 'same-key', {'increment': 3}, mutate)
        finally:
            session.remove()
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(worker) for _ in range(2)]
        results = [future.result(timeout=15) for future in futures]
    assert results[0][:2] == results[1][:2]
    assert sorted(row[2] for row in results) == [False, True]
    assert session.query(Inventory).one().quantity == 13
    with pytest.raises(RequestConflict):
        record_request(session, 'actor', 'operation', 'same-key', {'increment': 4}, lambda: {})
    def failing():
        session.query(Inventory).one().quantity = 99
        session.flush()
        raise ValueError('rollback')
    with pytest.raises(ValueError, match='rollback'):
        record_request(session, 'actor', 'operation', 'failed-key', {}, failing)
    assert session.query(Inventory).one().quantity == 13
    assert session.query(APIRequest).count() == 1


def test_client_scope_transfer_events_require_both_sides_in_client(platform_db, platform_app):
    session = platform_db
    session.add_all([
        InventoryTransactionLog(transaction_id=1, event_type='UPDATE', inventory_id=1,
            old_row={'owner_id':'OWNER-B'}, new_row={'owner_id':'OWNER'}, from_product_id='OTHER', to_product_id='SKU'),
        InventoryTransactionLog(transaction_id=2, event_type='UPDATE', inventory_id=2,
            old_row={'owner_id':'FOREIGN'}, new_row={'owner_id':'OWNER'}, from_product_id='FOREIGN', to_product_id='SKU'),
    ])
    session.commit()
    client = platform_app.test_client()
    scoped = client.get('/api/events?filter[resource]=inventory-transactions', headers={'X-Test-Client':'CLIENT'})
    assert scoped.status_code == 200, scoped.get_json()
    assert len(scoped.get_json()['data']) == 1
    assert scoped.get_json()['data'][0]['owner_id'] is None
    assert 'FOREIGN' not in str(scoped.get_json())
    assert len(client.get('/api/events?filter[resource]=inventory-transactions').get_json()['data']) == 2


def test_event_and_snapshot_openapi_responses_have_typed_schemas(platform_app):
    spec = platform_app.extensions['regression_spec'].to_dict()
    for path, method, code, schema in [
        ('/api/events', 'get', '200', 'EventResponse'),
        ('/api/inventory-snapshots', 'post', '201', 'SnapshotCreateResponse'),
        ('/api/inventory-snapshots/{snapshot_id}', 'get', '200', 'SnapshotReadResponse'),
    ]:
        response = spec['paths'][path][method]['responses'][code]
        assert response['content']['application/json']['schema']['$ref'].endswith('/' + schema)
    assert spec['components']['schemas']['WarehouseEvent']['properties']['occurred_at']['format'] == 'date-time'
    assert spec['components']['schemas']['SnapshotInventory']['properties']['expiry_date']['format'] == 'date'


@pytest.mark.parametrize('cursor', ['!', 'YWJj', 'MToyOg', 'LTox', 'MTo5OTk5OTk5OTk5OTk5OTk5OTk5OTk5OTk5'])
def test_invalid_event_cursors_are_rejected(platform_app, cursor):
    assert platform_app.test_client().get('/api/events?cursor=' + cursor).status_code == 422



def test_restricted_reads_and_nested_resources_remain_owner_scoped_across_requests(platform_db, platform_app):
    session = platform_db
    session.add_all([Inventory(id=100, product_id='SKU', owner_id='OWNER-B', quantity=7, location_id='DEST'),
                     Inventory(id=101, product_id='FOREIGN', owner_id='FOREIGN', quantity=9, location_id='DEST')])
    session.commit()
    client = platform_app.test_client()
    for identity, allowed in [('OWNER', {'OWNER'}), ('OWNER-B', {'OWNER-B'}), ('FOREIGN', {'FOREIGN'}), ('OWNER', {'OWNER'})]:
        result = client.get('/api/inventory', headers={'X-Test-Owner': identity})
        assert result.status_code == 200, result.get_json()
        assert {row['owner_id'] for row in result.get_json()['data']} == allowed
        assert result.get_json()['meta']['page']['total'] == 1
    assert client.get('/api/inventory/101', headers={'X-Test-Owner':'OWNER'}).status_code == 404
    result = client.get('/api/inventory', headers={'X-Test-Client':'CLIENT'})
    assert result.get_json()['meta']['page']['total'] == 2
    for path in ['/api/products/FOREIGN', '/api/products/FOREIGN/uoms', '/api/products/FOREIGN/barcodes', '/api/owners/FOREIGN', '/api/clients/FOREIGN']:
        result = client.get(path, headers={'X-Test-Owner':'OWNER'})
        assert result.status_code == 404, (path, result.get_json())
    assert client.post('/api/inventory/adjust', json={}, headers={'X-Test-Owner':'OWNER'}).status_code == 403
    assert client.get('/api/inbound-orders/PO', headers={'X-Test-Owner':'OWNER'}).status_code == 200
    assert client.get('/api/inbound-orders/PO', headers={'X-Test-Owner':'OWNER-B'}).status_code == 404


def test_old_event_owner_tag_cannot_bypass_ledger_scope(platform_db, platform_app):
    session = platform_db
    row = InventoryTransactionLog(transaction_id=1, event_type='UPDATE', inventory_id=1,
        old_row={'owner_id':'FOREIGN'}, new_row={'owner_id':'OWNER'}, from_product_id='FOREIGN', to_product_id='SKU')
    session.add(row)
    session.flush()
    # Model an event generated by a previous trigger version that tagged only
    # the destination owner. Scope must still inspect both immutable sides.
    event = session.query(WarehouseEvent).one()
    event.owner_id = 'OWNER'
    event.client_id = 'CLIENT'
    session.commit()
    result = platform_app.test_client().get('/api/events', headers={'X-Test-Owner':'OWNER'})
    assert result.status_code == 200, result.get_json()
    assert result.get_json()['data'] == []



def test_real_key_authentication_survives_commits_with_scope_loader_installed(platform_db, monkeypatch):
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY='regression-only')
    platform_db.add(APIKey(name='integration', key_hash=auth_utils.pbkdf2_sha256.hash('regression-key'),
                          is_active=True, scopes=['inventory:read'], owner_ids=['OWNER']))
    platform_db.commit()
    monkeypatch.setattr(auth_utils, '_get_session_authenticated_user', lambda: None)
    scopes.install_scope_loader()
    @app.route('/api/inventory')
    @auth_utils.require_session_or_api_key
    def visible_stock():
        # Exercise a second expiration after authentication as well.
        platform_db.commit()
        return {'owners': [row.owner_id for row in platform_db.query(Inventory).all()], 'key': g.api_key.name}
    app.teardown_request(lambda _error: platform_db.remove())
    for _ in range(2):
        response = app.test_client().get('/api/inventory', headers={'X-API-Key':'regression-key'})
        assert response.status_code == 200, response.get_json()
        assert response.get_json() == {'owners': ['OWNER'], 'key':'integration'}



def test_scoped_inventory_does_not_embed_unscoped_mixed_owner_container_metadata(platform_db, platform_app):
    session = platform_db
    container = session.get(Containers, 'TOTE')
    container.packing_close = {'foreign_order': 'CONFIDENTIAL-ORDER', 'moves': [{'owner_id': 'FOREIGN'}]}
    container.planned_outbound_shipment_id = 'CONFIDENTIAL-SHIPMENT'
    session.add(Inventory(id=100, product_id='FOREIGN', owner_id='FOREIGN', quantity=1, location_id='SOURCE', container_id='TOTE'))
    session.commit()
    client = platform_app.test_client()
    result = client.get('/api/inventory?include=container', headers={'X-Test-Owner':'OWNER'})
    assert result.status_code == 200, result.get_json()
    assert result.get_json()['data'][0]['container_id'] == 'TOTE'
    assert result.get_json()['data'][0]['container'] is None
    assert 'CONFIDENTIAL' not in str(result.get_json())
    unrestricted = client.get('/api/inventory?include=container')
    assert 'CONFIDENTIAL-ORDER' in str(unrestricted.get_json())



@pytest.mark.parametrize('old_row,new_row', [(None, None), ({}, None), (None, {})])
def test_unverifiable_legacy_inventory_history_is_not_visible_to_restricted_keys(platform_db, platform_app, old_row, new_row):
    session = platform_db
    row = InventoryTransactionLog(transaction_id=1, event_type='UPDATE', inventory_id=1,
                                  old_row=old_row, new_row=new_row, from_product_id='PRIVATE')
    session.add(row)
    session.flush()
    event = session.query(WarehouseEvent).one()
    event.owner_id = 'OWNER'
    event.client_id = 'CLIENT'
    session.commit()
    client = platform_app.test_client()
    for headers in [{'X-Test-Owner':'OWNER'}, {'X-Test-Client':'CLIENT'}]:
        assert client.get('/api/inventory/transactions', headers=headers).get_json()['data'] == []
        assert client.get('/api/events', headers=headers).get_json()['data'] == []
    assert len(client.get('/api/inventory/transactions').get_json()['data']) == 1
