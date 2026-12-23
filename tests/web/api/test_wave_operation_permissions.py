"""Operational wave permissions follow the installed workflow's real role grants."""
from types import SimpleNamespace

import pytest
from flask import Flask

from Web.database import db
from Web.models import Pages, PageVersions, Role, PagePermissions
from Web.api import wave_management as wave
from Web.page_system import access


@pytest.fixture
def permission_app(monkeypatch):
    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI='sqlite://', SQLALCHEMY_TRACK_MODIFICATIONS=False)
    db.init_app(app)
    app.add_url_rule('/operate', view_func=wave.wave_operation_required(lambda: {'success': True}))
    app.add_url_rule('/author-sql', endpoint='author_sql', view_func=wave.wave_admin_required(lambda: {'success': True}))
    with app.app_context():
        with db.engine.begin() as connection:
            connection.connection.driver_connection.create_function('set_config', 3, lambda *args: None)
            connection.exec_driver_sql("ATTACH DATABASE ':memory:' AS engine")
            db.metadata.create_all(connection, tables=[Role.__table__, Pages.__table__, PageVersions.__table__, PagePermissions.__table__])
        supervisor = Role(id=1, name='supervisor')
        custom = Role(id=2, name='wave_operator')
        page = Pages(id=1, name='wave_order_selection', type='wave_order_selection', active=True)
        db.session.add_all([supervisor, custom, page, PagePermissions(id=1, page_id=1, role_id=1), PagePermissions(id=2, page_id=1, role_id=2), PageVersions(id=1, page_id=1, live_version=True, data={})])
        db.session.commit()
        def identity(role, authenticated=True):
            user = SimpleNamespace(is_authenticated=authenticated, has_role=lambda name: name == role,
                                   roles=db.session.query(Role).filter_by(name=role).all())
            monkeypatch.setattr(wave, 'current_user', user)
            monkeypatch.setattr(access, 'current_user', user)
        yield app, identity, page
        db.session.remove()
        db.engine.dispose()


@pytest.mark.parametrize('role,expected', [('admin', 200), ('supervisor', 200), ('wave_operator', 200), ('picker', 403)])
def test_operations_follow_grants_and_keep_sql_admin_only(permission_app, role, expected):
    app, identity, _ = permission_app
    identity(role)
    client = app.test_client()
    assert client.get('/operate').status_code == expected
    assert client.get('/author-sql').status_code == (200 if role == 'admin' else 403)


@pytest.mark.parametrize('removed', ['grant', 'active', 'live'])
def test_revoked_workflow_access_removes_operation_access(permission_app, removed):
    app, identity, page = permission_app
    identity('supervisor')
    if removed == 'grant':
        page.roles = []
    elif removed == 'active':
        page.active = False
    else:
        db.session.get(PageVersions, 1).live_version = False
    db.session.commit()
    assert app.test_client().get('/operate').status_code == 403


def test_unauthenticated_caller_denied(permission_app):
    app, identity, _ = permission_app
    identity('supervisor', authenticated=False)
    assert app.test_client().get('/operate').status_code == 401
