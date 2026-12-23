# ruff: noqa: F401, F811 -- imported pytest fixtures
"""FULL serial mode API contracts: pick conflicts, count fields and the stock summary.

SQLite-backed (users and roles only); engine calls are mocked.
"""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy.exc import IntegrityError, OperationalError

from Web.api import serials as serials_api
from Web.api.counts import CountLocationLineSchema, CountResultSchema
from Web.api.tasks import TaskStepCompleteWithSwapSchema, _completion_error_message, _completion_error_status
from tests.web.api.test_receipt_authorization import auth_app


class _Contention(Exception):
    pgcode = '55P03'


def test_pick_completion_maps_serial_races_and_lock_contention_to_conflicts():
    unique = IntegrityError('INSERT', {}, Exception('duplicate key "uq_inventory_product_serial"'))
    assert _completion_error_status(unique) == 409
    assert 'already on hand' in _completion_error_message(unique)
    contention = OperationalError('SELECT ... NOWAIT', {}, _Contention('could not obtain lock'))
    assert _completion_error_status(contention) == 409
    assert _completion_error_status(OperationalError('SELECT', {}, Exception('other'))) == 400


def test_pick_schema_accepts_serial_lists():
    loaded = TaskStepCompleteWithSwapSchema().load({
        'user_id': 1, 'actual_qty': 2, 'picked_serials': ['S1', 'S2'],
    })
    assert loaded['picked_serials'] == ['S1', 'S2']


def test_count_schemas_carry_unlabelled_units_and_serial_resolution():
    line = CountLocationLineSchema().load({
        'product_id': 'P', 'owner_id': 'O', 'counted_quantity': 2, 'unlabelled': True,
    })
    assert line['unlabelled'] is True
    dumped = CountResultSchema().dump({
        'serial_number': 'S1', 'serial_resolution': 'MISPLACED', 'from_location_id': 'A-01',
    })
    assert (dumped['serial_resolution'], dumped['from_location_id']) == ('MISPLACED', 'A-01')


@pytest.fixture
def summary_app(auth_app, monkeypatch):
    app, _, _ = auth_app
    app.extensions['flask-smorest']['apis']['']['ext_obj'].register_blueprint(serials_api.blp)
    product = SimpleNamespace(id='PHONE', serial_capture='FULL')
    monkeypatch.setattr(serials_api, 'db', SimpleNamespace(session=SimpleNamespace(
        get=lambda model, key: product if key == 'PHONE' else None,
    )))
    summary = Mock(return_value={
        'product_id': 'PHONE', 'serial_capture': 'FULL', 'serial_capture_changed_at': None,
        'units_on_hand': 10, 'units_with_serial': 8, 'units_without_serial': 2, 'serial_lines': 8,
    })
    monkeypatch.setattr(serials_api, 'serial_stock_summary', summary)
    return app


def test_serial_stock_summary_endpoint(summary_app):
    client = summary_app.test_client()
    with client.session_transaction() as session:
        session['_user_id'] = '1'
    response = client.get('/api/serials/PHONE')
    assert response.status_code == 200
    assert response.json['data']['units_without_serial'] == 2
    assert client.get('/api/serials/MISSING').status_code == 404


@pytest.fixture
def mutation_app(auth_app):
    from Web.api import containers, inventory as inventory_api

    app, _, _ = auth_app
    app.config['PROPAGATE_EXCEPTIONS'] = False
    api = app.extensions['flask-smorest']['apis']['']['ext_obj']
    api.register_blueprint(inventory_api.blp)
    api.register_blueprint(containers.blp)
    return app


def post_as_supervisor(app, url, payload):
    client = app.test_client()
    with client.session_transaction() as session:
        session['_user_id'] = '3'
    return client.post(url, json=payload)


def test_adjust_rejection_lists_serials_as_sent_and_keeps_the_message(mutation_app, monkeypatch):
    from Web.api import inventory as inventory_api
    from Web.engine.inventory.serials import serial_rejection

    error = serial_rejection('Serial S2 is already on hand for product SER', serial='S2', index=1)
    monkeypatch.setattr(inventory_api, 'adjust_inventory', Mock(side_effect=error))
    response = post_as_supervisor(mutation_app, '/api/inventory/adjust', {
        'product_id': 'SER', 'location_id': 'DEST', 'owner_id': 'OWNER', 'quantity_change': 2,
        'reason_code': 'FOUND', 'reconciliation_mode': 'DIRECT', 'serial_numbers': ['S1', ' s2'],
    })
    assert response.status_code == 400
    assert response.json['message'] == 'Serial S2 is already on hand for product SER'
    assert response.json['errors'] == {'serial_numbers': [
        {'index': 1, 'serial': ' s2', 'message': 'Serial S2 is already on hand for product SER'},
    ]}


def test_plain_rejections_have_no_serial_errors(mutation_app, monkeypatch):
    from Web.api import inventory as inventory_api

    monkeypatch.setattr(inventory_api, 'adjust_inventory', Mock(side_effect=ValueError('Location is locked')))
    response = post_as_supervisor(mutation_app, '/api/inventory/adjust', {
        'product_id': 'SER', 'location_id': 'DEST', 'owner_id': 'OWNER', 'quantity_change': 1,
        'reason_code': 'FOUND', 'reconciliation_mode': 'DIRECT',
    })
    assert response.status_code == 400 and 'errors' not in response.json


def test_carton_close_block_returns_the_override_code(mutation_app, monkeypatch):
    from Web.api import containers
    from Web.engine.inventory import serials

    message = 'Serial X9 is unknown, not in the warehouse; a supervisor can override'
    blocked = serials.serial_rejection(
        message, serial='x9', index=0, allocation_id=1, move_index=0, status='UNKNOWN',
        code=serials.SERIAL_OVERRIDE_REQUIRED, error_class=serials.SerialStatusBlocked,
    )
    monkeypatch.setattr(containers, 'close_carton', Mock(side_effect=blocked))
    response = post_as_supervisor(mutation_app, '/api/containers/CARTON/packing-completion', {
        'source_container_id': 'TOTE', 'destination_id': 'PACK',
        'moves': [{'allocation_id': 1, 'quantity': 1, 'serial_numbers': ['x9']}],
    })
    assert response.status_code == 422
    assert response.json['message'] == message
    (entry,) = response.json['errors']['serial_numbers']
    assert (entry['code'], entry['move_index'], entry['index'], entry['serial']) == (
        'SERIAL_OVERRIDE_REQUIRED', 0, 0, 'x9',
    )
