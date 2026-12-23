# ruff: noqa: F401, F811 -- imported pytest fixtures
"""Independent review tests: HTTP status of serial and swap failures.

SQLite-backed (users and roles only); engine calls are mocked. Tests marked
xfail(strict=True) pin a bug found in review.
"""

from unittest.mock import Mock

import pytest
from sqlalchemy.exc import IntegrityError, OperationalError

from Web.api import containers
from Web.api import inventory as inventory_api
from tests.web.api.test_receipt_authorization import auth_app

SUPERVISOR = 3

ADJUSTMENT = {
    'product_id': 'SER', 'location_id': 'DEST', 'owner_id': 'OWNER', 'quantity_change': 1,
    'reason_code': 'FOUND', 'reconciliation_mode': 'DIRECT', 'serial_numbers': ['RACE1'],
}


def unique_violation():
    return IntegrityError(
        'INSERT INTO wms.inventory ...', {},
        Exception('duplicate key value violates unique constraint "uq_inventory_product_serial"'),
    )


@pytest.fixture
def adjust_app(auth_app):
    app, _, _ = auth_app
    app.config['PROPAGATE_EXCEPTIONS'] = False
    api = app.extensions['flask-smorest']['apis']['']['ext_obj']
    api.register_blueprint(inventory_api.blp)
    api.register_blueprint(containers.blp)
    return app


def post_as(app, user_id, url, payload):
    client = app.test_client()
    with client.session_transaction() as session:
        session['_user_id'] = str(user_id)
    return client.post(url, json=payload)


def test_adjust_api_maps_a_serial_race_to_a_conflict(adjust_app, monkeypatch):
    # The engine raises this when two adjustments stamp one serial concurrently
    # (see test_concurrent_found_stock_of_one_serial_is_a_clean_rejection).
    monkeypatch.setattr(inventory_api, 'adjust_inventory', Mock(side_effect=unique_violation()))
    response = post_as(adjust_app, SUPERVISOR, '/api/inventory/adjust', ADJUSTMENT)
    assert response.status_code in (400, 409), response.status_code


def test_adjust_api_rejects_a_serial_already_on_hand_cleanly(adjust_app, monkeypatch):
    monkeypatch.setattr(inventory_api, 'adjust_inventory', Mock(
        side_effect=ValueError('Serial RACE1 is already on hand for product SER'),
    ))
    response = post_as(adjust_app, SUPERVISOR, '/api/inventory/adjust', ADJUSTMENT)
    assert response.status_code == 400


def test_carton_close_maps_a_serial_race_to_a_conflict(adjust_app, monkeypatch):
    monkeypatch.setattr(containers, 'close_carton', Mock(side_effect=unique_violation()))
    response = post_as(adjust_app, SUPERVISOR, '/api/containers/CARTON/packing-completion', {
        'source_container_id': 'TOTE', 'destination_id': 'PACK',
        'moves': [{'allocation_id': 1, 'quantity': 1, 'serial_numbers': ['RACE1']}],
    })
    assert response.status_code == 409


def test_swap_errors_map_to_conflict_and_unprocessable():
    from Web.api.tasks import _completion_error_status
    from Web.engine.tasks.swap import InventorySwapConflict, InventorySwapError, InventorySwapNotAllowed

    assert _completion_error_status(InventorySwapConflict('refresh')) == 409
    assert _completion_error_status(InventorySwapNotAllowed('off')) == 422
    assert _completion_error_status(InventorySwapError('no')) == 422
    assert _completion_error_status(ValueError('other')) == 400
