"""Run page action SQL against isolated PostgreSQL tables.

Enable with PAGE_POSTGRES_TESTS=1; creates and removes only a unique test schema.
"""
import json
import os
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.schema import CreateSchema, DropSchema
from tests.web.api.test_ingestion_postgres import ingestion_app
from Web.database import db
from Web.models import InboundOrders, InboundOrderLines, InboundShipments, InboundShipmentLine, Receipts

PAGES = Path(__file__).resolve().parents[3] / 'Web/page_system/catalog/pages'
pytestmark = pytest.mark.skipif(os.environ.get('PAGE_POSTGRES_TESTS') != '1' and os.environ.get('API_INTEGRATION_POSTGRES_TESTS') != '1', reason='requires local PostgreSQL')


def action(page):
    config = json.loads((PAGES / (page + '.json')).read_text())
    return next(f['action']['sql'] for f in config['form_structure'] if f.get('type') == 'button')


@pytest.fixture
def connection():
    from Web.config import SQLALCHEMY_DATABASE_URI
    engine = create_engine(os.environ.get('PAGE_POSTGRES_TEST_URL', SQLALCHEMY_DATABASE_URI))
    schema = 'page_test_' + uuid4().hex
    with engine.begin() as conn:
        conn.execute(CreateSchema(schema))
    try:
        with engine.connect() as conn:
            conn.execute(text(f'SET search_path TO "{schema}"'))
            conn.execute(text('''
                CREATE TABLE inbound_orders(id text PRIMARY KEY, owner_id text, type text, status text, closure_date timestamptz);
                CREATE TABLE inbound_orderlines(id text PRIMARY KEY, inbound_order_id text, product_id text, expected_quantity integer, status text);
                CREATE TABLE products(id text PRIMARY KEY, client_id text);
                CREATE TABLE owners(id text PRIMARY KEY, client_id text);
                CREATE TABLE inbound_receipts(inbound_order_line_id text, quantity integer);
                CREATE TABLE inbound_shipment_lines(inbound_order_line_id text);
                CREATE TABLE allocation_templates(id bigserial PRIMARY KEY, code text NOT NULL UNIQUE, description text, usage_type text NOT NULL, is_active boolean NOT NULL, created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL);
                INSERT INTO products VALUES ('SKU', 'CLIENT'), ('OTHER-SKU', 'OTHER-CLIENT');
                INSERT INTO owners VALUES ('OWNER', 'CLIENT');
                INSERT INTO inbound_orders VALUES ('PO', 'OWNER', 'PURCHASE_ORDER', 'OPEN', NULL);
            '''))
            yield conn
            conn.rollback()
    finally:
        with engine.begin() as conn:
            conn.execute(DropSchema(schema, cascade=True, if_exists=True))
        engine.dispose()


def page_request(client, page, values):
    config = json.loads((PAGES / (page + '.json')).read_text())
    request = next(f['action']['request'] for f in config['form_structure'] if f.get('type') == 'button')
    def mapped(mapping):
        return {key: spec['value'] if spec['type'] == 'literal' else values.get(spec['value']) for key, spec in mapping.items()}
    url = request['url'].format(**mapped(request.get('path_mapping', {})))
    return client.open(url, method=request['method'], json=mapped(request.get('json_mapping', {})))


@pytest.mark.parametrize('page', ['add_po_line', 'edit_po_line'])
@pytest.mark.parametrize('status,product,quantity,code', [
    ('OPEN', 'SKU', 3, 200), ('OPEN', 'SKU', -5, 422), ('OPEN', 'SKU', 0, 422),
    ('OPEN', 'SKU', 1.5, 422), ('OPEN', 'OTHER-SKU', 3, 422),
    ('CLOSED', 'SKU', 3, 422), ('CANCELLED', 'SKU', 3, 422),
])
def test_po_line_validates_current_parent_and_demand(ingestion_app, page, status, product, quantity, code):
    with ingestion_app.app_context():
        db.session.get(InboundOrders, 'PO').status = status
        if page == 'edit_po_line':
            db.session.add(InboundOrderLines(id='LINE', inbound_order_id='PO', product_id='SKU', expected_quantity=4, status='OPEN'))
        db.session.commit()
    response = page_request(ingestion_app.test_client(), 'receiving/' + page,
        dict(txt_PO_Line_ID='LINE', txt_poid='PO', txt_product=product, txt_quantity=quantity))
    assert response.status_code == (201 if code == 200 and page == 'add_po_line' else code), response.json
    if code == 200:
        assert response.json['data']['expected_quantity'] == 3


def test_po_close_records_and_preserves_closure_instant(ingestion_app):
    client = ingestion_app.test_client()
    first = page_request(client, 'receiving/frm_purchase_order_close', {'txt_po_number':'PO'})
    assert first.status_code == 200
    assert first.json['data']['status'] == 'CLOSED'
    instant = first.json['data']['closure_date']
    assert instant
    second = page_request(client, 'receiving/frm_purchase_order_close', {'txt_po_number':'PO'})
    assert second.json['data']['closure_date'] == instant


def test_allocation_template_create_and_edit_use_current_columns(connection):
    connection.execute(text(action('allocation/create_allocation_template')), dict(txt_name='TEST', txt_description='Test'))
    row = connection.execute(text('SELECT id, code, usage_type, is_active FROM allocation_templates')).one()
    assert (row.code, row.usage_type, row.is_active) == ('TEST', 'ANY', True)
    connection.execute(text(action('allocation/edit_allocation_template')), dict(txt_id=row.id, txt_name='EDITED', txt_description='Updated'))
    assert connection.execute(text('SELECT code FROM allocation_templates')).scalar() == 'EDITED'


@pytest.mark.parametrize('outstanding_shipment', [False, True])
def test_edit_po_preserves_receipts_and_protects_outstanding_shipment_demand(ingestion_app, outstanding_shipment):
    with ingestion_app.app_context():
        db.session.add(Receipts(id='R', product_id='SKU', owner_id='O', quantity=4, inbound_order_line_id='POL'))
        if outstanding_shipment:
            db.session.add(InboundShipments(id='PLANNED', reference='PLANNED', client_id='C', status='OPEN'))
            db.session.flush()
            db.session.add(InboundShipmentLine(id='PLANNED-LINE', inbound_shipment_id='PLANNED',
                inbound_order_line_id='POL', product_id='SKU', owner_id='O', expected_quantity=2, status='OPEN'))
        db.session.commit()
    response = page_request(ingestion_app.test_client(), 'receiving/edit_po_line',
        dict(txt_poid='PO', txt_PO_Line_ID='POL', txt_product='SKU', txt_quantity=3))
    # Pages now use the same contract as both inbound-order APIs. Historical
    # over-receipts remain immutable; outstanding physical plans block a cut.
    assert response.status_code == (422 if outstanding_shipment else 200), response.json
    with ingestion_app.app_context():
        assert db.session.get(InboundOrderLines, 'POL').expected_quantity == (10 if outstanding_shipment else 3)
        receipt = db.session.get(Receipts, 'R')
        assert (receipt.quantity, receipt.product_id, receipt.owner_id) == (4, 'SKU', 'O')
