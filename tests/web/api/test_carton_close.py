# ruff: noqa: F401, F811 -- imported pytest fixtures
"""The existing container API validates and authorizes atomic packing requests."""

from unittest.mock import Mock

import pytest

from Web.api import containers
from Web.database import db
from Web.models import Role
from tests.web.api.test_receipt_authorization import auth_app


@pytest.fixture
def carton_app(auth_app, monkeypatch):
    app, _, _ = auth_app
    app.extensions['flask-smorest']['apis']['']['ext_obj'].register_blueprint(containers.blp)
    close = Mock(return_value={'id': 'CARTON', 'packing_close': {'closed_at': 'now'}})
    monkeypatch.setattr(containers, 'close_carton', close)
    return app, close


def submit(app, role_id=3, quantity=2):
    client = app.test_client()
    if role_id:
        with client.session_transaction() as session:
            session['_user_id'] = str(role_id)
    return client.post(
        '/api/containers',
        json={
            'id': 'CARTON',
            'type_id': 'carton',
            'close_carton': {
                'source_container_id': 'TOTE',
                'destination_id': 'PACK_OUT',
                'moves': [{'allocation_id': 1, 'quantity': quantity}],
            },
        },
    )


@pytest.mark.parametrize('role,expected', [(None, 401), (1, 403), (2, 403), (3, 201), (4, 201)])
def test_close_permissions(carton_app, role, expected):
    app, close = carton_app
    assert submit(app, role).status_code == expected
    assert close.called == (expected == 201)


def test_packer_can_close(carton_app):
    app, close = carton_app
    db.session.get(Role, 1).name = 'packer'
    db.session.commit()
    assert submit(app, 1).status_code == 201
    close.assert_called_once()


@pytest.mark.parametrize('quantity', [0, -1, 1.5, True, 'NaN'])
def test_invalid_quantities_never_reach_stock_service(carton_app, quantity):
    app, close = carton_app
    assert submit(app, quantity=quantity).status_code == 422
    close.assert_not_called()
