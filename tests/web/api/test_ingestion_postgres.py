"""Ingestion contracts on isolated PostgreSQL tables, never warehouse records."""
import os
from types import SimpleNamespace
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor

import pytest
from flask import Flask, g
from flask_smorest import Api
from sqlalchemy import create_engine
from sqlalchemy.schema import CreateSchema, CreateTable, DropSchema

from Web.database import db
from Web import models as m
from Web.api import auth_utils, orders, inbound_shipments, inbound_orders, products

pytestmark = pytest.mark.skipif(os.environ.get('API_INTEGRATION_POSTGRES_TESTS') != '1', reason='requires PostgreSQL')


@pytest.fixture
def ingestion_app(monkeypatch):
    from Web.config import SQLALCHEMY_DATABASE_URI
    url = os.environ.get('API_INTEGRATION_POSTGRES_TEST_URL', SQLALCHEMY_DATABASE_URI)
    schema = 'ingestion_' + uuid4().hex
    engine = create_engine(url)
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY='isolated', API_TITLE='Ingestion', API_VERSION='v1', OPENAPI_VERSION='3.0.2',
        SQLALCHEMY_DATABASE_URI=url, SQLALCHEMY_ENGINE_OPTIONS={'execution_options': {
            'schema_translate_map': {None: schema, 'wms': schema, 'engine': schema}}})
    db.init_app(app)
    api = Api(app)
    for module in (orders, inbound_shipments, inbound_orders, products):
        api.register_blueprint(module.blp)
    def authenticated():
        g.api_key_name = 'test-ingestion'
        g.audit_actor = {}
        return True
    monkeypatch.setattr(auth_utils, 'validate_session_or_api_key', authenticated)
    with engine.begin() as connection:
        connection.execute(CreateSchema(schema))
    try:
        with app.app_context():
            with db.engine.begin() as connection:
                for model in (m.Clients, m.Owners, m.UOM, m.Products, m.ProductUOM, m.ProductBarcode, m.CarrierServices,
                              m.Orders, m.Orderlines, m.OrderlineQuantityAdjustments, m.GlobalSettings, m.TaskHeader, m.TaskDetail, m.OutboundShipments, m.Waves, m.Allocations, m.AllocationQueue, m.WaveOrderlines,
                              m.OutboundShipmentLines, m.InboundOrders, m.InboundOrderLines, m.InboundShipments,
                              m.InboundShipmentLine, m.ReceivingSlots, m.Receipts, m.APIRequest):
                    connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
            db.session.add_all([m.Clients(id='C', name='Client', active=True), m.Clients(id='OTHER', name='Other', active=True),
                               m.Owners(id='O', client_id='C', name='Owner', active=True),
                               m.Owners(id='OTHER-O', client_id='OTHER', name='Other', active=True),
                               m.Products(id='SKU', client_id='C', description='Widget', active=True),
                               m.Products(id='OTHER-SKU', client_id='OTHER', description='Other', active=True),
                               m.InboundOrders(id='PO', owner_id='O', type='PURCHASE_ORDER', status='OPEN'),
                               m.InboundOrderLines(id='POL', inbound_order_id='PO', product_id='SKU', expected_quantity=10, status='OPEN')])
            db.session.commit()
        yield app
    finally:
        with app.app_context():
            db.session.remove()
            db.engine.dispose()
        with engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        engine.dispose()


def order_payload():
    return {'id':'ORD', 'client_id':'C', 'lines':[{'id':'LINE', 'product_id':'SKU', 'owner_id':'O', 'ordered_quantity':3}]}


def shipment_payload():
    return {'id':'ASN', 'reference':'ASN-REF', 'client_id':'C', 'type':'ASN',
            'lines':[{'id':'ASNL', 'inbound_order_line_id':'POL', 'expected_quantity':4, 'container_number':' box '}]}


def test_order_create_is_atomic_replayable_and_rejects_changed_retry(ingestion_app):
    client = ingestion_app.test_client()
    data = order_payload()
    invalid = {**data, 'lines':data['lines'] + [{'id':'BAD','product_id':'OTHER-SKU','owner_id':'O','ordered_quantity':1}]}
    assert client.post('/api/orders', json=invalid).status_code == 422
    assert client.get('/api/orders/ORD').status_code == 404
    headers = {'Idempotency-Key':'create-1'}
    first = client.post('/api/orders', json=data, headers=headers)
    assert first.status_code == 201, first.json
    second = client.post('/api/orders', json=data, headers=headers)
    assert second.status_code == 201 and second.json == first.json
    assert second.headers['Idempotency-Replayed'] == 'true'
    assert client.post('/api/orders', json={**data,'customer':'changed'}, headers=headers).status_code == 409
    assert client.post('/api/orders', json=data).status_code == 409


def test_order_lines_enforce_scope_whole_quantities_and_started_work(ingestion_app):
    client = ingestion_app.test_client()
    assert client.post('/api/orders', json=order_payload()).status_code == 201
    assert client.patch('/api/orders/ORD/lines/LINE', json={'ordered_quantity':1.5}).status_code == 422
    result = client.patch('/api/orders/ORD/lines/LINE', json={'ordered_quantity':'7'})
    assert result.status_code == 200, result.json
    assert result.json['data']['fulfilment_quantity'] == 7
    assert client.patch('/api/orders/ORD', json={'client_id':'OTHER'}).status_code == 422
    with ingestion_app.app_context():
        db.session.add(m.AllocationQueue(product_id='SKU', owner_id='O', requested_quantity=7, orderline_id='LINE'))
        db.session.commit()
    assert client.patch('/api/orders/ORD/lines/LINE', json={'ordered_quantity':8}).status_code == 409
    assert client.delete('/api/orders/ORD/lines/LINE').status_code == 409
    # Stock has been asked for but not picked, so the order can still be cancelled.
    assert client.post('/api/orders/ORD/cancel', json={'reason': 'Changed mind'}).status_code == 200
    with ingestion_app.app_context():
        assert db.session.get(m.Orders, 'ORD').cancel_reason == 'Changed mind'
        assert db.session.query(m.AllocationQueue).one().status not in m.ACTIVE_QUEUE_STATUSES


def test_asn_atomic_capacity_and_receipt_history_guards(ingestion_app):
    client = ingestion_app.test_client()
    data = shipment_payload()
    bad = {**data,'lines':data['lines'] + [{'id':'OVER','inbound_order_line_id':'POL','expected_quantity':7}]}
    assert client.post('/api/inbound-shipments', json=bad).status_code == 409
    assert client.get('/api/inbound-shipments/ASN').status_code == 404
    headers={'Idempotency-Key':'asn-create'}
    first = client.post('/api/inbound-shipments', json=data, headers=headers)
    assert first.status_code == 201, first.json
    assert first.json['data']['lines'][0]['container_number'] == 'BOX'
    assert client.post('/api/inbound-shipments', json=data, headers=headers).json == first.json
    assert client.patch('/api/inbound-shipments/ASN/lines/ASNL',json={'owner_id':'OTHER-O'}).status_code == 422
    assert client.patch('/api/inbound-shipments/ASN',json={'client_id':'OTHER'}).status_code == 422
    with ingestion_app.app_context():
        db.session.add(m.Receipts(id='R', product_id='SKU', owner_id='O', quantity=1, inbound_shipment_line_id='ASNL', inbound_order_line_id='POL'))
        db.session.commit()
    assert client.patch('/api/inbound-shipments/ASN/lines/ASNL',json={'expected_quantity':5}).status_code == 409
    assert client.delete('/api/inbound-shipments/ASN/lines/ASNL').status_code == 409


def test_parallel_asns_cannot_over_plan_same_order_line(ingestion_app):
    def create(n):
        payload = shipment_payload()
        payload.update(id=f'ASN-{n}',reference=f'REF-{n}')
        payload['lines']=[{'id':f'L-{n}','inbound_order_line_id':'POL','expected_quantity':6}]
        return ingestion_app.test_client().post('/api/inbound-shipments',json=payload).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(create, (1,2))) == [201,409]


def test_barcode_primary_rollback_scope_and_activation(ingestion_app):
    client=ingestion_app.test_client()
    endpoint='/api/products/SKU/barcodes'
    assert client.post(endpoint,json={'barcode':' \t '}).status_code == 422
    assert client.post(endpoint,json={'barcode':'OTHER-SKU'}).status_code == 409
    first=client.post(endpoint,json={'barcode':' A ','is_primary':True})
    assert first.status_code == 201,first.json
    second=client.post(endpoint,json={'barcode':'B','is_primary':True})
    assert second.status_code == 201
    assert client.post(endpoint,json={'barcode':'A','is_primary':True}).status_code == 409
    rows=client.get(endpoint).json['data']
    assert [(r['barcode'],r['is_primary']) for r in rows]==[('A',False),('B',True)]
    bid=second.json['data']['id']
    assert client.delete(f'/api/products/OTHER-SKU/barcodes/{bid}').status_code == 404
    response=client.patch(f'{endpoint}/{bid}',json={'active':False})
    assert response.status_code==200 and response.json['data']['is_primary'] is False
    assert client.patch('/api/products/SKU',json={'active':False}).status_code==200
    assert client.get('/api/products/SKU').json['data']['active'] is False


def test_concurrent_primary_barcodes_have_one_winner(ingestion_app):
    def create(code):
        return ingestion_app.test_client().post('/api/products/SKU/barcodes',json={'barcode':code,'is_primary':True}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(create,('A','B')))==[201,201]
    rows=ingestion_app.test_client().get('/api/products/SKU/barcodes').json['data']
    assert len(rows)==2 and sum(row['is_primary'] for row in rows)==1


def test_date_controls_and_optional_blank_values_are_accepted(ingestion_app):
    client = ingestion_app.test_client()
    result = client.post('/api/orders', json={'id':'FORM', 'client_id':'C', 'ship_by_date':'2026-12-01'})
    assert result.status_code == 201, result.json
    assert result.json['data']['ship_by_date'].startswith('2026-12-01T00:00:00')
    result = client.patch('/api/inbound-orders/PO',json={'expected_arrival_date':'2026-12-01'})
    assert result.status_code == 200, result.json
    result = client.patch('/api/inbound-orders/PO',json={'expected_arrival_date':''})
    assert result.status_code == 200 and result.json['data']['expected_arrival_date'] is None


def test_manual_creation_requires_active_client_and_rejects_duplicate_shipment_reference(ingestion_app):
    client = ingestion_app.test_client()
    with ingestion_app.app_context():
        db.session.get(m.Clients, 'C').active = False
        db.session.commit()
    assert client.post('/api/orders', json={'id': 'MANUAL', 'client_id': 'C'}).status_code == 422
    with ingestion_app.app_context():
        assert db.session.get(m.Orders, 'MANUAL') is None
        db.session.get(m.Clients, 'C').active = True
        db.session.commit()
    response = client.post('/api/inbound-shipments', json={'id': 'FIRST', 'client_id': 'C', 'reference': '  BOOKING  '})
    assert response.status_code == 201, response.json
    duplicate = client.post('/api/inbound-shipments', json={'id': 'SECOND', 'client_id': 'C', 'reference': 'BOOKING'})
    assert duplicate.status_code == 409, duplicate.json
    with ingestion_app.app_context():
        assert db.session.get(m.InboundShipments, 'SECOND') is None
        assert db.session.get(m.InboundShipments, 'FIRST').reference == 'BOOKING'


def test_order_line_and_asn_line_maintenance_before_processing(ingestion_app):
    client=ingestion_app.test_client()
    assert client.post('/api/orders',json={'id':'EMPTY','client_id':'C'}).status_code == 201
    response=client.post('/api/orders/EMPTY/lines',json={'id':'ADDED','product_id':'SKU','owner_id':'O','ordered_quantity':'3'})
    assert response.status_code == 201, response.json
    assert client.delete('/api/orders/EMPTY/lines/ADDED').status_code == 204
    assert client.post('/api/inbound-shipments',json={'id':'EMPTY-ASN','client_id':'C'}).status_code == 201
    response=client.post('/api/inbound-shipments/EMPTY-ASN/lines',json={'id':'NEW-ASNL','inbound_order_line_id':'POL','expected_quantity':'3'})
    assert response.status_code == 201, response.json
    assert client.patch('/api/inbound-shipments/EMPTY-ASN/lines/NEW-ASNL',json={'expected_quantity':4}).status_code == 200
    assert client.delete('/api/inbound-shipments/EMPTY-ASN/lines/NEW-ASNL').status_code == 204


def test_order_cancellation_derives_lifecycle_and_is_replay_safe(ingestion_app):
    client = ingestion_app.test_client()
    assert client.post('/api/orders',json=order_payload()).status_code == 201
    first = client.post('/api/orders/ORD/cancel')
    assert first.status_code == 200, first.json
    assert first.json['data']['status'] == 'CANCELLED'
    assert first.json['data']['cancelled_at']
    second = client.post('/api/orders/ORD/cancel')
    assert second.status_code == 200 and second.json == first.json
    assert client.patch('/api/orders/ORD',json={'customer':'changed'}).status_code == 409
