"""Independent regressions for document capacity and simultaneous retries."""
import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from Web.database import db
from Web import models as m
from tests.web.api.test_ingestion_postgres import ingestion_app, order_payload, shipment_payload

pytestmark = pytest.mark.skipif(os.environ.get('API_INTEGRATION_POSTGRES_TESTS') != '1', reason='requires PostgreSQL')


def test_cancelling_partially_received_asn_releases_only_unreceived_quantity(ingestion_app):
    client = ingestion_app.test_client()
    assert client.post('/api/inbound-shipments', json=shipment_payload()).status_code == 201
    with ingestion_app.app_context():
        db.session.add(m.Receipts(id='RECEIVED', product_id='SKU', owner_id='O', quantity=2,
            inbound_shipment_line_id='ASNL', inbound_order_line_id='POL'))
        db.session.commit()
    assert client.patch('/api/inbound-shipments/ASN', json={'status': 'CANCELLED'}).status_code == 200
    additional = {'id': 'SECOND', 'client_id': 'C', 'lines': [
        {'id': 'SECOND-LINE', 'inbound_order_line_id': 'POL', 'expected_quantity': 9},
    ]}
    rejected = client.post('/api/inbound-shipments', json=additional)
    assert rejected.status_code == 409, rejected.json
    additional['lines'][0]['expected_quantity'] = 8
    assert client.post('/api/inbound-shipments', json=additional).status_code == 201


def test_inbound_quantity_amendment_preserves_direct_receipts_and_asn_reservations(ingestion_app):
    client = ingestion_app.test_client()
    with ingestion_app.app_context():
        db.session.add(m.Receipts(id='DIRECT', product_id='SKU', owner_id='O', quantity=2, inbound_order_line_id='POL'))
        db.session.commit()
    assert client.post('/api/inbound-shipments', json=shipment_payload()).status_code == 201
    rejected = client.patch('/api/inbound-orders/PO/lines/POL', json={'expected_quantity': 5})
    assert rejected.status_code == 422, rejected.json
    assert client.patch('/api/inbound-orders/PO/lines/POL', json={'expected_quantity': 6}).status_code == 200


@pytest.mark.parametrize('path,payload,model', [
    ('/api/orders', order_payload, m.Orders),
    ('/api/inbound-shipments', shipment_payload, m.InboundShipments),
])
def test_simultaneous_identical_create_keys_return_one_stored_document(ingestion_app, path, payload, model):
    def create(_n):
        return ingestion_app.test_client().post(path, json=payload(), headers={'Idempotency-Key': 'concurrent-create'})
    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = list(pool.map(create, range(2)))
    assert first.status_code == second.status_code == 201
    assert first.json == second.json
    assert sorted([first.headers['Idempotency-Replayed'], second.headers['Idempotency-Replayed']]) == ['false', 'true']
    with ingestion_app.app_context():
        assert db.session.query(model).count() == 1


@pytest.mark.parametrize('path,payload', [
    ('/api/orders/ORD/lines/LINE', {'owner_id': 'OTHER-O'}),
    ('/api/orders/ORD/lines/LINE', {'product_id': 'OTHER-SKU'}),
    ('/api/inbound-orders/PO', {'owner_id': 'OTHER-O'}),
    ('/api/inbound-orders/PO/lines/POL', {'product_id': 'OTHER-SKU'}),
])
def test_client_ownership_cannot_be_crossed_by_document_amendments(ingestion_app, path, payload):
    client = ingestion_app.test_client()
    assert client.post('/api/orders', json=order_payload()).status_code == 201
    result = client.patch(path, json=payload)
    assert result.status_code == 422, result.json
    with ingestion_app.app_context():
        assert db.session.get(m.Orderlines, 'LINE').owner_id == 'O'
        assert db.session.get(m.InboundOrders, 'PO').owner_id == 'O'
        assert db.session.get(m.InboundOrderLines, 'POL').product_id == 'SKU'
