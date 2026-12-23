from types import SimpleNamespace
from unittest.mock import patch

import pytest
from flask import Flask
from flask_smorest import Api
from flask_wtf.csrf import generate_csrf
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateTable

from Web import models as m
from Web.api import handset, session as session_api, auth_utils
from Web.services.handset_support import detach_operator
from Handset_Server.diagnostics import credential_hash
from Handset_Server.support_auth import sign


@pytest.fixture
def recovery_db():
    engine = create_engine('sqlite://').execution_options(schema_translate_map={'wms': None, 'engine': None})
    with engine.begin() as connection:
        for model in (m.User, m.Role, m.RolesUsers, m.Equipment, m.TaskHeader):
            connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
    with Session(engine) as session:
        admin = m.Role(id=1, name='admin')
        session.add_all([
            admin,
            m.User(id=1, email='admin@test', password='unused', fs_uniquifier='a', active=True, roles=[admin]),
            m.User(id=2, email='picker@test', password='unused', fs_uniquifier='b', active=True, handset_token='operator'),
            m.User(id=3, email='other@test', password='unused', fs_uniquifier='c', active=True, handset_token='other'),
            m.Equipment(id='E1', equipment_type_id='TROLLEY', location_id='BIN', current_user_id=2),
            m.Equipment(id='E2', equipment_type_id='TROLLEY', location_id='BIN', current_user_id=3),
            m.TaskHeader(id=1, task_type='PICK', status='IN_PROGRESS', user_id=2, equipment_id='E1', container_id='TOTE'),
            m.TaskHeader(id=2, task_type='COUNT', status='IN_PROGRESS', user_id=2),
            m.TaskHeader(id=3, task_type='PICK', status='IN_PROGRESS', user_id=3, equipment_id='E2'),
        ])
        session.commit()
        yield session
    engine.dispose()


def test_detach_preserves_work_links_and_other_operator(recovery_db):
    db = recovery_db
    result = detach_operator(db, user_id=2, expected_credential=credential_hash('operator'), actor_id=1)
    assert result == {'equipment_ids': ['E1'], 'task_ids': [1, 2]}
    task = db.get(m.TaskHeader, 1)
    assert (task.user_id, task.equipment_id, task.container_id, task.status) == (None, 'E1', 'TOTE', 'ASSIGNED')
    assert db.get(m.TaskHeader, 2).status == 'RELEASED'
    assert db.get(m.TaskHeader, 3).user_id == 3
    assert db.get(m.Equipment, 'E1').current_user_id is None
    assert db.get(m.Equipment, 'E1').location_id == 'BIN'
    assert db.get(m.Equipment, 'E2').current_user_id == 3
    assert detach_operator(db, user_id=2, expected_credential=credential_hash('operator'), actor_id=1) == {'equipment_ids': [], 'task_ids': []}


def test_new_login_and_revoked_admin_prevent_detachment(recovery_db):
    with pytest.raises(ValueError, match='sign-in has changed'):
        detach_operator(recovery_db, user_id=2, expected_credential=credential_hash('old-token'), actor_id=1)
    with pytest.raises(PermissionError):
        detach_operator(recovery_db, user_id=2, expected_credential=credential_hash('operator'), actor_id=3)
    assert recovery_db.get(m.Equipment, 'E1').current_user_id == 2


def test_end_session_revokes_bearer_without_disabling_account_and_is_repeatable(recovery_db):
    expected = credential_hash('operator')
    detach_operator(recovery_db, user_id=2, expected_credential=expected, actor_id=1, end_session=True)
    user = recovery_db.get(m.User, 2)
    assert user.handset_token == 'revoked:' + expected
    assert user.active
    assert user.fs_uniquifier == 'b'
    repeated = detach_operator(recovery_db, user_id=2, expected_credential=expected, actor_id=1, end_session=True)
    assert repeated['already_ended']


def test_whoami_cannot_reissue_ended_handset_bearer(app):
    user = SimpleNamespace(id=2, is_authenticated=True, handset_token='revoked:abc', roles=[], force_password_change=False)
    with app.test_request_context('/api/session/whoami'), patch.object(session_api, 'current_user', user), patch.object(auth_utils, 'validate_session_or_api_key'), patch.object(session_api, 'db') as db:
        response = session_api.WhoAmI().get()
        assert response.json['user']['handset_token'] is None
        assert response.json['user']['handset_reauthentication_required']
        db.session.commit.assert_not_called()


def test_ended_marker_is_never_accepted_as_a_bearer(app):
    from werkzeug.exceptions import Unauthorized
    with app.test_request_context('/handset/user/self', headers={'X-Handset-Token': 'revoked:abc'}), patch.object(auth_utils, '_get_session_authenticated_user', return_value=None), patch.object(auth_utils, 'User') as user:
        with pytest.raises(Unauthorized):
            auth_utils.validate_session_or_api_key()
        user.query.filter_by.assert_not_called()


@pytest.fixture
def app():
    instance = Flask(__name__)
    instance.config.update(TESTING=True, SECRET_KEY='test-secret', API_TITLE='Test', API_VERSION='1', OPENAPI_VERSION='3.0.3')
    Api(instance).register_blueprint(handset.blp)
    @instance.get('/test-csrf')
    def csrf():
        return {'token': generate_csrf()}
    return instance


def test_sessions_require_browser_admin_and_csrf(app):
    browser = app.test_client()
    viewer = SimpleNamespace(id=1, is_authenticated=True, active=True, has_role=lambda role: False)
    with patch.object(handset, 'validate_session_or_api_key'), patch.object(handset, 'current_user', viewer), patch('Web.services.handset_support.proxy') as proxy:
        assert browser.get('/handset/sessions').status_code == 403
        assert browser.get('/handset/sessions/one').status_code == 403
        proxy.assert_not_called()
        viewer.has_role = lambda role: role == 'admin'
        proxy.return_value = ({'sessions': []}, 200)
        assert browser.get('/handset/sessions').status_code == 200
        proxy.reset_mock()
        assert browser.post('/handset/sessions/one', json={'action': 'reset', 'command_id': 'c1'}).status_code == 400
        proxy.assert_not_called()
        csrf = browser.get('/test-csrf').json['token']
        assert browser.post('/handset/sessions/one', json={'action': 'reset', 'command_id': 'c1'}, headers={'X-CSRFToken': csrf}).status_code == 200
        assert proxy.call_args.args[0]['actor_id'] == 1


def test_internal_recovery_rejects_unsigned_or_wrong_purpose_even_with_browser_auth(app):
    browser = app.test_client()
    with patch('Web.services.handset_support.detach_operator') as detach:
        assert browser.post('/handset/sessions/recovery').status_code == 403
        wrong = sign('test-secret', 'control', {'actor_id': 1})
        assert browser.post('/handset/sessions/recovery', headers={'X-Handset-Support': wrong}).status_code == 403
        detach.assert_not_called()


def test_signed_recovery_uses_separate_admin_authority(app):
    payload = {'session_id': 'one', 'command_id': 'command-1', 'user_id': 2, 'credential_hash': 'hash', 'actor_id': 1}
    token = sign('test-secret', 'recover', payload)
    with patch('Web.services.handset_support.detach_operator', return_value={'task_ids': [1]}), patch('Web.services.handset_support.proxy', return_value=({'ready': True}, 200)), patch.object(handset, 'db'):
        response = app.test_client().post('/handset/sessions/recovery', headers={'X-Handset-Support': token})
    assert response.status_code == 200
    assert response.json == {'task_ids': [1]}


def test_delayed_recovery_cannot_release_new_work_after_process_restarted(app):
    payload = {'session_id': 'one', 'command_id': 'old-command', 'user_id': 2, 'credential_hash': 'hash', 'actor_id': 1}
    token = sign('test-secret', 'recover', payload)
    with patch('Web.services.handset_support.detach_operator') as detach, patch('Web.services.handset_support.proxy', return_value=({'ready': False}, 409)):
        response = app.test_client().post('/handset/sessions/recovery', headers={'X-Handset-Support': token})
    assert response.status_code == 409
    detach.assert_not_called()
