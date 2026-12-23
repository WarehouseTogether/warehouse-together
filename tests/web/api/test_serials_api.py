# ruff: noqa: F401, F811 -- imported pytest fixtures
"""Serial fields on existing contracts and the serial lookup endpoint."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import marshmallow
import pytest

from Web.api import containers, receipts
from Web.api import serials as serials_api
from Web.api.inventory import InventoryAdjustmentSchema
from Web.api.schemas import InventoryRowSchema, OutboundShipmentLineSchema, ProductSchema
from Web.database import db
from Web.models import Role
from tests.web.api.test_receipt_authorization import auth_app


def test_product_schema_validates_and_exposes_serial_capture():
    loaded = ProductSchema().load({'id': 'P', 'description': 'Phone', 'serial_capture': 'IN_OUT'})
    assert loaded['serial_capture'] == 'IN_OUT'
    with pytest.raises(marshmallow.ValidationError):
        ProductSchema().load({'id': 'P', 'description': 'Phone', 'serial_capture': 'SOMETIMES'})
    # A partial update without the field leaves the product's mode alone.
    assert 'serial_capture' not in ProductSchema(partial=True).load({'description': 'Phone'})
    assert ProductSchema().dump(SimpleNamespace(id='P', serial_capture='OUT'))['serial_capture'] == 'OUT'


def test_inventory_and_shipment_schemas_expose_serials():
    row = SimpleNamespace(id=1, serial_number='sn1', quantity=1, lot=None)
    assert InventoryRowSchema().dump(row)['serial_number'] == 'sn1'
    line = SimpleNamespace(id='L', serial_number_snapshot='sn1')
    assert OutboundShipmentLineSchema().dump(line)['serial_number_snapshot'] == 'sn1'


def test_adjustment_schema_accepts_serials():
    data = InventoryAdjustmentSchema().load({
        'product_id': 'P', 'location_id': 'A', 'owner_id': 'O', 'quantity_change': -2,
        'reason_code': 'WRITE_OFF', 'reconciliation_mode': 'DIRECT', 'serial_numbers': ['S1', 'S2'],
    })
    assert data['serial_numbers'] == ['S1', 'S2']


def test_receipt_serials_are_part_of_the_request_payload(auth_app):
    app, recorder, _operation = auth_app
    client = app.test_client()
    with client.session_transaction() as session:
        session['_user_id'] = '2'
    payload = {'product_id': 'SKU', 'quantity': 2, 'location': 'INB', 'serial_numbers': ['S1', 'S2']}
    response = client.post('/api/receipts', json=payload, headers={'Idempotency-Key': 'serial-receipt'})
    assert response.status_code == 201
    # The whole parsed payload, serials included, is hashed for replay detection.
    assert recorder.call_args.args[3]['serial_numbers'] == ['S1', 'S2']
    asn = {'receipt_type': 'ASN', 'container': 'PAL', 'location': 'INB', 'serial_numbers': ['S1']}
    assert client.post('/api/receipts', json=asn, headers={'Idempotency-Key': 'serial-asn'}).status_code == 422


@pytest.fixture
def carton_app(auth_app, monkeypatch):
    app, _, _ = auth_app
    app.extensions['flask-smorest']['apis']['']['ext_obj'].register_blueprint(containers.blp)
    close = Mock(return_value={'id': 'CARTON', 'packing_close': {'closed_at': 'now'}})
    monkeypatch.setattr(containers, 'close_carton', close)
    db.session.get(Role, 1).name = 'packer'
    db.session.commit()
    return app, close


def close_with(app, user_id, **extra):
    client = app.test_client()
    with client.session_transaction() as session:
        session['_user_id'] = str(user_id)
    return client.post('/api/containers/CARTON/packing-completion', json={
        'source_container_id': 'TOTE', 'destination_id': 'PACK_OUT',
        'moves': [{'allocation_id': 1, 'quantity': 2, 'serial_numbers': ['S1', 'S2']}], **extra,
    })


def test_carton_close_passes_serials_and_only_supervisors_override(carton_app):
    app, close = carton_app
    assert close_with(app, 1).status_code == 200
    assert close.call_args.args[2]['moves'][0]['serial_numbers'] == ['S1', 'S2']
    assert close.call_args.kwargs['actor'] is None
    override = {'serial_override': {'reason': 'Relabelled'}}
    refused = close_with(app, 1, **override)
    assert refused.status_code == 403
    assert 'A supervisor is required to override a serial block' in refused.get_data(as_text=True), refused.get_data(as_text=True)
    assert close.call_count == 1
    assert close_with(app, 3, **override).status_code == 200
    assert close.call_args.args[2]['serial_override'] == {'reason': 'Relabelled'}
    assert close.call_args.kwargs['actor']['user_id'] == 3


@pytest.fixture
def serial_app(auth_app, monkeypatch):
    app, _, _ = auth_app
    app.extensions['flask-smorest']['apis']['']['ext_obj'].register_blueprint(serials_api.blp)
    product = SimpleNamespace(id='PHONE', serial_capture='IN_OUT')
    monkeypatch.setattr(serials_api, 'db', SimpleNamespace(session=SimpleNamespace(
        get=lambda model, key: product if key == 'PHONE' else None,
    )))
    at = datetime(2026, 11, 8, 12, tzinfo=timezone.utc)
    status = Mock(return_value={
        'product_id': 'PHONE', 'serial_number': 'sn/1', 'serial_key': 'SN/1', 'status': 'SHIPPED', 'at': at,
        'decided_by': {'source': 'shipment', 'at': at}, 'order_id': 'ORDER',
    })
    history = Mock(return_value=[{'source': 'receipt', 'status': 'IN_WAREHOUSE', 'at': at}])
    monkeypatch.setattr(serials_api, 'serial_status', status)
    monkeypatch.setattr(serials_api, 'serial_history', history)
    return app, status


def test_serial_lookup_returns_status_and_history(serial_app):
    app, status = serial_app
    client = app.test_client()
    with client.session_transaction() as session:
        session['_user_id'] = '1'
    response = client.get('/api/serials/PHONE/sn/1')
    assert response.status_code == 200
    data = response.json['data']
    assert status.call_args.args == ('PHONE', 'sn/1')
    assert (data['status'], data['order_id'], data['serial_capture']) == ('SHIPPED', 'ORDER', 'IN_OUT')
    assert data['at'] == '2026-11-08T12:00:00+00:00'
    assert data['history'][0]['source'] == 'receipt'
    assert client.get('/api/serials/MISSING/sn1').status_code == 404


def test_serial_lookup_requires_authentication(serial_app):
    app, _ = serial_app
    assert app.test_client().get('/api/serials/PHONE/sn1').status_code == 401


def test_invalid_serial_is_rejected(serial_app):
    from Web.engine.inventory.serials import SerialError

    app, status = serial_app
    status.side_effect = SerialError('Serial number is blank')
    client = app.test_client()
    with client.session_transaction() as session:
        session['_user_id'] = '1'
    assert client.get('/api/serials/PHONE/%20').status_code == 422


class _Contention(Exception):
    pgcode = '40P01'


def test_adjust_api_maps_lock_contention_to_a_conflict(auth_app, monkeypatch):
    from sqlalchemy.exc import OperationalError
    from Web.api import inventory as inventory_api

    app, _, _ = auth_app
    app.config['PROPAGATE_EXCEPTIONS'] = False
    app.extensions['flask-smorest']['apis']['']['ext_obj'].register_blueprint(inventory_api.blp)
    monkeypatch.setattr(inventory_api, 'adjust_inventory', Mock(
        side_effect=OperationalError('SELECT pg_advisory_xact_lock(...)', {}, _Contention('deadlock detected')),
    ))
    client = app.test_client()
    with client.session_transaction() as session:
        session['_user_id'] = '3'
    response = client.post('/api/inventory/adjust', json={
        'product_id': 'SER', 'location_id': 'DEST', 'owner_id': 'OWNER', 'quantity_change': 1,
        'reason_code': 'FOUND', 'reconciliation_mode': 'DIRECT', 'serial_numbers': ['S1'],
    })
    assert response.status_code == 409
