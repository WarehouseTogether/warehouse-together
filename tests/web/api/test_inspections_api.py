from unittest.mock import patch
import pytest
from flask import Flask, g
from flask_smorest import Api
from Web.database import db
from Web.api import inspections


@pytest.fixture
def client():
    app = Flask(__name__)
    app.config.update(
        TESTING=True,
        SECRET_KEY='test',
        SQLALCHEMY_DATABASE_URI='sqlite://',
        API_TITLE='QC',
        API_VERSION='1',
        OPENAPI_VERSION='3.0.2',
    )
    db.init_app(app)
    Api(app).register_blueprint(inspections.blp)
    with app.app_context():
        with patch.object(db.session, 'commit'), patch.object(db.session, 'rollback'):
            yield app.test_client()


def authenticated_key():
    g.api_key_name = 'test-integration'
    g.audit_actor = {'username': 'api_key:test-integration'}


def test_authentication_required(client):
    response = client.post('/api/inspections', json={})
    assert response.status_code == 401


def test_start_returns_no_inspection_when_unconfigured(client):
    with (
        patch('Web.api.auth_utils.validate_session_or_api_key', side_effect=authenticated_key),
        patch.object(inspections.service, 'start', return_value={'inspection_required': False}) as start,
    ):
        response = client.post(
            '/api/inspections', json={'inventory_id': 12, 'inspection_type': 'PRODUCTION', 'request_key': 'start'}
        )
    assert response.status_code == 200 and response.json['data']['inspection_required'] is False
    start.assert_called_once_with(12, 'PRODUCTION', 'start', None)


def test_configuration_requires_admin_user_not_global_key(client):
    with (
        patch('Web.api.auth_utils.validate_session_or_api_key', side_effect=authenticated_key),
        patch.object(inspections.service, 'save_profile') as save,
    ):
        response = client.post('/api/inspections/profiles', json={})
    assert response.status_code == 403
    save.assert_not_called()


def test_actor_and_channel_not_taken_from_body(client):
    payload = {
        'step_code': 'question',
        'revision': 1,
        'request_key': 'q',
        'answer': False,
        'actor': 999,
        'channel': 'HANDSET',
    }
    with (
        patch('Web.api.auth_utils.validate_session_or_api_key', side_effect=authenticated_key),
        patch.object(inspections.service, 'submit', return_value={}) as submit,
    ):
        assert client.post('/api/inspections/7/steps', json=payload).status_code == 200
    submit.assert_called_once_with(7, payload, None, 'SYSTEM')


def test_stale_submit_returns_conflict(client):
    with (
        patch('Web.api.auth_utils.validate_session_or_api_key', side_effect=authenticated_key),
        patch.object(inspections.service, 'submit', side_effect=inspections.service.InspectionConflict('Reload')),
    ):
        response = client.post('/api/inspections/7/steps', json={})
    assert response.status_code == 409
