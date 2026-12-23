"""Exercise receipt permissions through real session/token authentication and role queries."""
from types import SimpleNamespace
from unittest.mock import Mock

from flask import Flask
from flask_smorest import Api
import pytest

from Web.database import db
from Web.models import (
    APIKey, User, Role, RolesUsers, HandsetProcesses,
    HandsetProcessInstalls, HandsetProcessInstallRoles,
)
from Web.api import auth_utils, receipts


@pytest.fixture
def auth_app(monkeypatch):
    app = Flask(__name__)
    app.config.update(
        TESTING=True, SECRET_KEY='receipt-test-only', API_TITLE='Receipt authorization',
        API_VERSION='v1', OPENAPI_VERSION='3.0.2', SQLALCHEMY_DATABASE_URI='sqlite://',
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
    )
    db.init_app(app)
    Api(app).register_blueprint(receipts.blp)
    # The Flask session fallback and handset authentication still use real users.
    monkeypatch.setattr(auth_utils, 'current_user', SimpleNamespace(is_authenticated=False))
    recorder = Mock(return_value={'data': [{'id': 'authorized-receipt'}]})
    monkeypatch.setattr(receipts, 'record_receipt_request', recorder)
    operation = Mock()
    monkeypatch.setattr(receipts, 'receive', operation)
    with app.app_context():
        with db.engine.begin() as connection:
            # Audit context is a PostgreSQL session setting, unrelated to this
            # permission query test. Keep its hook harmless in isolated SQLite.
            connection.connection.driver_connection.create_function('set_config', 3, lambda name, value, local: value)
            connection.exec_driver_sql("ATTACH DATABASE ':memory:' AS engine")
            db.metadata.create_all(connection, tables=[
                Role.__table__, User.__table__, RolesUsers.__table__, APIKey.__table__,
                HandsetProcesses.__table__, HandsetProcessInstalls.__table__, HandsetProcessInstallRoles.__table__,
            ])
        for index, role_name in enumerate(('picker', 'receiver', 'supervisor', 'admin', 'custom_receiving'), 1):
            role = Role(id=index, name=role_name)
            db.session.add(User(
                id=index, email=f'{role_name}@example.test', password='unused', active=True,
                fs_uniquifier=f'fixture-{index}', handset_token=f'token-{role_name}', roles=[role],
            ))
        db.session.commit()
        yield app, recorder, operation
        db.session.remove()
        db.engine.dispose()


def submit(app, role_id=None, token=None, payload=None, extra_headers=None):
    client = app.test_client()
    if role_id is not None:
        with client.session_transaction() as session:
            session['_user_id'] = str(role_id)
    headers = {'Idempotency-Key': 'permission-check'}
    if token:
        headers['X-Handset-Token'] = token
    headers.update(extra_headers or {})
    return client.post('/api/receipts', json=payload or {
        'product_id': 'SKU', 'quantity': 1, 'location': 'INB', 'receipt_type': 'BLIND',
    }, headers=headers)


@pytest.mark.parametrize('receipt_type', ['BLIND', 'PO', 'SHIPMENT', 'ASN', None])
@pytest.mark.parametrize('credentials', [{'role_id': 1}, {'token': 'token-picker'}])
def test_picker_cannot_create_any_receipt(auth_app, receipt_type, credentials):
    app, recorder, operation = auth_app
    payload = {'product_id': 'SKU', 'quantity': 1, 'location': 'INB', 'container': 'BOX'}
    if receipt_type is not None:
        payload['receipt_type'] = receipt_type
    response = submit(app, payload=payload, **credentials)
    assert response.status_code == 403
    recorder.assert_not_called()
    operation.assert_not_called()


@pytest.mark.parametrize('role_id,role', [(2, 'receiver'), (3, 'supervisor'), (4, 'admin')])
@pytest.mark.parametrize('handset', [False, True])
def test_receiving_roles_retain_access(auth_app, role_id, role, handset):
    app, recorder, _ = auth_app
    response = submit(app, **({'token': f'token-{role}'} if handset else {'role_id': role_id}))
    assert response.status_code == 201
    assert recorder.call_args.args[1] == f'user:{role_id}'


def test_supplied_integration_header_cannot_override_denied_browser_user(auth_app):
    app, recorder, _ = auth_app
    assert submit(app, role_id=1, extra_headers={'X-API-Key': 'unverified'}).status_code == 403
    recorder.assert_not_called()


@pytest.mark.parametrize('install_active,process_active,expected', [(True, True, 201), (False, True, 403), (True, False, 403)])
def test_custom_group_uses_active_receiving_process_permissions(auth_app, install_active, process_active, expected):
    app, recorder, _ = auth_app
    process = HandsetProcesses(id=1, name='Blind Receive', script_location='Receive/BlindReceive.py', active=process_active)
    install = HandsetProcessInstalls(id=1, process=process, display_name='Receive', active=install_active,
                                    roles=[db.session.get(Role, 5)])
    db.session.add(install)
    db.session.commit()
    assert submit(app, token='token-custom_receiving').status_code == expected
    assert recorder.call_count == (1 if expected == 201 else 0)


def test_unrelated_handset_process_does_not_grant_receiving(auth_app):
    app, recorder, _ = auth_app
    process = HandsetProcesses(id=1, name='Pick', script_location='Picking/Container_Picking.py', active=True)
    db.session.add(HandsetProcessInstalls(id=1, process=process, display_name='Pick', active=True,
                                        roles=[db.session.get(Role, 1)]))
    db.session.commit()
    assert submit(app, token='token-picker').status_code == 403
    recorder.assert_not_called()


def test_unauthenticated_caller_still_gets_401(auth_app):
    app, recorder, _ = auth_app
    assert submit(app).status_code == 401
    recorder.assert_not_called()


def test_inactive_receiver_cannot_receive(auth_app):
    app, recorder, _ = auth_app
    db.session.get(User, 2).active = False
    db.session.commit()
    assert submit(app, token='token-receiver').status_code == 401
    recorder.assert_not_called()


def test_verified_global_integration_key_retains_access(auth_app):
    app, recorder, _ = auth_app
    db.session.add(APIKey(name='integration-test', key_hash=auth_utils.pbkdf2_sha256.hash('test-key'), is_active=True))
    db.session.commit()
    response = submit(app, extra_headers={'X-API-Key': 'test-key'})
    assert response.status_code == 201
    assert recorder.call_args.args[1] == 'api_key:integration-test'


def test_browser_picker_cannot_use_a_valid_global_key_to_change_principal(auth_app):
    app, recorder, _ = auth_app
    db.session.add(APIKey(name='integration-test', key_hash=auth_utils.pbkdf2_sha256.hash('test-key'), is_active=True))
    db.session.commit()
    assert submit(app, role_id=1, extra_headers={'X-API-Key': 'test-key'}).status_code == 403
    recorder.assert_not_called()
