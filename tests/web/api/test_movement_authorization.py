"""Movement permissions use the authenticated user and assigned handset processes."""
from types import SimpleNamespace
from unittest.mock import Mock

from flask import Flask
from flask_smorest import Api
import pytest

from Web.api import auth_utils, move
from Web.database import db
from Web.models import (
    APIKey, User, Role, RolesUsers, HandsetProcesses,
    HandsetProcessInstalls, HandsetProcessInstallRoles,
)


OPERATIONS = {
    'bin-to-bin': ('engine_move_bin', {'from_bin_id': 'SOURCE', 'to_bin_id': 'DEST'}),
    'move-loose': ('engine_move_loose', {
        'from_location_id': 'SOURCE', 'to_location_id': 'DEST', 'item_code': 'SKU', 'quantity_to_move': 1,
    }),
    'merge-inventory': ('engine_merge_inventory_records', {'location_id': 'DEST'}),
}
ROLES = ('viewer', 'inventory_controller', 'supervisor', 'admin', 'packer', 'picker', 'custom_mover')


@pytest.fixture
def movement_app(monkeypatch):
    app = Flask(__name__)
    app.config.update(
        TESTING=True, SECRET_KEY='movement-test-only', API_TITLE='Movement authorization',
        API_VERSION='v1', OPENAPI_VERSION='3.0.2', SQLALCHEMY_DATABASE_URI='sqlite://',
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
    )
    db.init_app(app)
    Api(app).register_blueprint(move.blp)
    monkeypatch.setattr(auth_utils, 'current_user', SimpleNamespace(is_authenticated=False))
    operations = {}
    for endpoint, (name, _) in OPERATIONS.items():
        operations[endpoint] = Mock()
        monkeypatch.setattr(move, name, operations[endpoint])
    with app.app_context():
        with db.engine.begin() as connection:
            connection.connection.driver_connection.create_function('set_config', 3, lambda name, value, local: value)
            connection.exec_driver_sql("ATTACH DATABASE ':memory:' AS engine")
            db.metadata.create_all(connection, tables=[
                Role.__table__, User.__table__, RolesUsers.__table__, APIKey.__table__,
                HandsetProcesses.__table__, HandsetProcessInstalls.__table__, HandsetProcessInstallRoles.__table__,
            ])
        for index, name in enumerate(ROLES, 1):
            db.session.add(User(
                id=index, email=f'{name}@example.test', password='unused', active=True,
                fs_uniquifier=f'movement-{index}', handset_token=f'token-{name}',
                roles=[Role(id=index, name=name)],
            ))
        db.session.commit()
        yield app, operations
        db.session.remove()
        db.engine.dispose()


def submit(app, endpoint, role=None, handset=False, headers=None):
    client = app.test_client()
    headers = dict(headers or {})
    if role:
        if handset:
            headers['X-Handset-Token'] = f'token-{role}'
        else:
            with client.session_transaction() as session:
                session['_user_id'] = str(ROLES.index(role) + 1)
    return client.post(f'/api/move/{endpoint}', json=OPERATIONS[endpoint][1], headers=headers)


@pytest.mark.parametrize('endpoint', OPERATIONS)
@pytest.mark.parametrize('handset', [False, True])
def test_viewer_cannot_move_or_merge_inventory(movement_app, endpoint, handset):
    app, operations = movement_app
    assert submit(app, endpoint, 'viewer', handset).status_code == 403
    operations[endpoint].assert_not_called()


@pytest.mark.parametrize('endpoint', OPERATIONS)
@pytest.mark.parametrize('role', ['inventory_controller', 'supervisor', 'admin'])
@pytest.mark.parametrize('handset', [False, True])
def test_inventory_roles_retain_access(movement_app, endpoint, role, handset):
    app, operations = movement_app
    assert submit(app, endpoint, role, handset).status_code == 200
    operations[endpoint].assert_called_once()


@pytest.mark.parametrize('endpoint', OPERATIONS)
@pytest.mark.parametrize('role,allowed', [
    ('packer', {'move-loose'}),
    ('picker', set()),
])
def test_picking_and_packing_only_grant_required_operations(movement_app, endpoint, role, allowed):
    app, operations = movement_app
    permitted = endpoint in allowed
    assert submit(app, endpoint, role).status_code == (200 if permitted else 403)
    assert operations[endpoint].call_count == int(permitted)


@pytest.mark.parametrize('script,endpoint', [
    ('Move/bin_to_bin_move.py', 'bin-to-bin'),
    ('Move/Move_Loose_Stock.py', 'move-loose'),
    ('Move/single_step_replen.py', 'move-loose'),
])
@pytest.mark.parametrize('install_active,process_active', [(True, True), (False, True), (True, False)])
def test_custom_groups_use_active_process_assignments(movement_app, script, endpoint, install_active, process_active):
    app, operations = movement_app
    process = HandsetProcesses(id=1, name='Move', script_location=script, active=process_active)
    db.session.add(HandsetProcessInstalls(
        id=1, process=process, display_name='Move', active=install_active,
        roles=[db.session.get(Role, ROLES.index('custom_mover') + 1)],
    ))
    db.session.commit()
    permitted = install_active and process_active
    assert submit(app, endpoint, 'custom_mover', handset=True).status_code == (200 if permitted else 403)
    assert operations[endpoint].call_count == int(permitted)
    # A movement process does not grant unrelated maintenance operations.
    assert submit(app, 'merge-inventory', 'custom_mover', handset=True).status_code == 403


@pytest.mark.parametrize('endpoint', OPERATIONS)
def test_anonymous_callers_cannot_move(movement_app, endpoint):
    app, operations = movement_app
    assert submit(app, endpoint).status_code == 401
    operations[endpoint].assert_not_called()


def test_integration_key_cannot_override_authenticated_viewer(movement_app):
    app, operations = movement_app
    db.session.add(APIKey(name='integration', key_hash=auth_utils.pbkdf2_sha256.hash('test-key'), is_active=True))
    db.session.commit()
    for endpoint in OPERATIONS:
        assert submit(app, endpoint, 'viewer', headers={'X-API-Key': 'test-key'}).status_code == 403
        operations[endpoint].assert_not_called()
        assert submit(app, endpoint, headers={'X-API-Key': 'test-key'}).status_code == 200
        operations[endpoint].assert_called_once()
