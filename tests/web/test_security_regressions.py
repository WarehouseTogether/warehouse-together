"""Security boundaries exercised with real authentication and an isolated DB."""

from types import SimpleNamespace

import pytest
from flask import Blueprint, Flask, jsonify
from flask_security import Security, SQLAlchemySessionUserDatastore, hash_password, login_required, login_user
from flask_smorest import Api
from flask_wtf.csrf import CSRFProtect, generate_csrf
from sqlalchemy import text

from Web.api.app_setup import _register_session_api_csrf_gate
from Web.api.auth_utils import require_session_or_api_key
from Web.api.session import blp as session_bp
from Web.database import db
from Web.models import Role, RolesUsers, User
from Web.page_system.routes.labels import routes as labels
from Web.page_system.routes.reports import routes as reports
from Web.security import init_security
from Web.services import user_management


@pytest.fixture
def security_app():
    app = Flask(__name__)
    app.config.update(
        TESTING=True, SECRET_KEY='test-only', SECURITY_PASSWORD_SALT='test-only',
        SQLALCHEMY_DATABASE_URI='sqlite://', SQLALCHEMY_TRACK_MODIFICATIONS=False,
        API_TITLE='Security tests', API_VERSION='v1', OPENAPI_VERSION='3.0.2',
        SECURITY_SEND_PASSWORD_CHANGE_EMAIL=False, SECURITY_SEND_PASSWORD_RESET_NOTICE_EMAIL=False,
    )
    db.init_app(app)
    csrf = CSRFProtect(app)
    Security(app, SQLAlchemySessionUserDatastore(db.session, User, Role))
    init_security(app)
    csrf.exempt(session_bp)
    Api(app).register_blueprint(session_bp)
    app.register_blueprint(reports.reports_bp)
    app.register_blueprint(labels.labels_bp)
    _register_session_api_csrf_gate(app)

    # Like the real handset blueprint, this is exempt and outside /api/.
    handset = Blueprint('handset', __name__, url_prefix='/handset')

    @handset.post('/mutation')
    @require_session_or_api_key
    def mutate():
        app.config['MUTATIONS'] += 1
        return jsonify(ok=True)

    csrf.exempt(handset)
    app.register_blueprint(handset)
    app.config['MUTATIONS'] = 0

    @app.get('/test/login/<role>')
    def sign_in(role):
        login_user(User.query.filter_by(email=f'{role}@example.test').one(), remember=True)
        return jsonify(csrf_token=generate_csrf())

    @app.get('/test/csrf')
    @login_required
    def get_csrf():
        return jsonify(csrf_token=generate_csrf())

    @app.get('/api/test-access')
    @require_session_or_api_key
    def access():
        return jsonify(ok=True)

    with app.app_context():
        with db.engine.begin() as connection:
            connection.connection.driver_connection.create_function('set_config', 3, lambda *args: '')
            db.metadata.create_all(connection, tables=[Role.__table__, User.__table__, RolesUsers.__table__])
            connection.execute(text('CREATE TABLE preview_marker (value TEXT)'))
            connection.execute(text("INSERT INTO preview_marker VALUES ('synthetic')"))
        for index, role in enumerate(('admin', 'viewer'), 1):
            db.session.add(User(
                id=index, email=f'{role}@example.test', password=hash_password('old-password'),
                active=True, fs_uniquifier=f'initial-{role}', handset_token=f'bearer-{role}',
                roles=[Role(name=role)],
            ))
        db.session.commit()
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def login(app, role='viewer'):
    client = app.test_client()
    token = client.get(f'/test/login/{role}').get_json()['csrf_token']
    return client, token


@pytest.mark.parametrize('password_path', ['admin', 'own', 'built_in_change', 'built_in_reset'])
def test_password_changes_revoke_sessions_remember_cookies_and_bearers(security_app, password_path):
    attacker, _ = login(security_app)
    remembered, _ = login(security_app)
    remembered.delete_cookie('session')
    assert attacker.get('/api/test-access').status_code == 200
    with security_app.app_context():
        user = db.session.get(User, 2)
        if password_path == 'admin':
            user_management.update_user(db.session, user.id, password='new-password')
        elif password_path == 'own':
            user_management.change_own_password(
                db.session, user, current_password='old-password', new_password='new-password',
            )
        elif password_path == 'built_in_change':
            from flask_security.changeable import change_user_password
            change_user_password(user, 'new-password', notify=False, autologin=False)
            db.session.commit()
        else:
            from flask_security.recoverable import update_password
            update_password(user, 'new-password')
            db.session.commit()
    assert attacker.get('/api/test-access').status_code == 401
    assert remembered.get('/api/test-access').status_code == 401
    response = security_app.test_client().get('/api/test-access', headers={'X-Handset-Token': 'bearer-viewer'})
    assert response.status_code == 401


def test_self_change_preserves_only_the_browser_that_verified_password(security_app):
    current, csrf = login(security_app)
    attacker, _ = login(security_app)
    response = current.post('/api/session/change-password', json={
        'current_password': 'old-password', 'new_password': 'new-password',
    }, headers={'X-CSRFToken': csrf})
    assert response.status_code == 200
    assert current.get('/api/test-access').status_code == 200
    assert attacker.get('/api/test-access').status_code == 401
    current.delete_cookie('session')
    assert current.get('/api/test-access').status_code == 200


@pytest.mark.parametrize('remember_only', [False, True])
@pytest.mark.parametrize('path', ['/handset/mutation', '/api/session/change-password'])
def test_session_writes_require_csrf_even_with_remember_cookie_or_bearer(security_app, remember_only, path):
    client, _ = login(security_app)
    if remember_only:
        client.delete_cookie('session')
    response = client.post(path, json={}, headers={
        'Origin': 'https://untrusted.example.test', 'X-Handset-Token': 'bearer-viewer',
    })
    assert response.status_code == 400
    assert response.get_json()['message'] == 'CSRF token missing or invalid'
    assert security_app.config['MUTATIONS'] == 0


def test_handset_browser_and_token_clients_can_still_write(security_app):
    client, csrf = login(security_app)
    assert client.post('/handset/mutation', headers={'X-CSRFToken': csrf}).status_code == 200
    assert security_app.test_client().post(
        '/handset/mutation', headers={'X-Handset-Token': 'bearer-viewer'},
    ).status_code == 200
    assert security_app.config['MUTATIONS'] == 2


@pytest.mark.parametrize('kind,module', [('report', reports), ('label', labels)])
@pytest.mark.parametrize('role,persisted_type,expected', [
    ('viewer', 'Table', 403), ('viewer', 'matching', 403), ('admin', 'Table', 400), ('admin', 'matching', 200),
])
def test_dataset_preview_requires_admin_and_persisted_page_type(
    security_app, monkeypatch, kind, module, role, persisted_type, expected,
):
    page_type = kind.title() if persisted_type == 'matching' else persisted_type
    page = SimpleNamespace(id=1, name='example', alias='Example', type=page_type)
    monkeypatch.setattr(module, 'check_page_access', lambda name: ({'page': page, 'config': {'type': page_type}}, None))
    client, csrf = login(security_app, role)
    response = client.post(f'/gui/page/example/{kind}/preview-dataset', headers={'X-CSRFToken': csrf}, json={
        'dataset_name': 'proof',
        'config': {'type': kind.title(), kind: {'datasets': {'proof': {
            'sql': 'SELECT value FROM preview_marker', 'mode': 'scalar',
        }}}},
    })
    assert response.status_code == expected, response.get_json()
    if expected == 200:
        assert response.get_json()['sample_data'] == 'synthetic'


def test_dataset_preview_is_bounded_and_rejects_writes(security_app):
    from Web.page_system.rendering.helpers.page_runtime import build_dataset_preview
    with security_app.app_context():
        sql = 'WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM n WHERE x<20) SELECT x FROM n LIMIT 20'
        preview = build_dataset_preview('proof', {'sql': sql}, {})
        assert len(preview['sample_data']) == 5
        for sql in ("DELETE FROM preview_marker RETURNING value", "SELECT 1; DELETE FROM preview_marker"):
            with pytest.raises(ValueError):
                build_dataset_preview('proof', {'sql': sql, 'mode': 'scalar'}, {})
        assert db.session.execute(text('SELECT value FROM preview_marker')).scalar() == 'synthetic'


def test_login_source_budget_cannot_block_another_ip():
    from Web.api.login_rate_limit import init_app, login_rate_limited
    app = Flask(__name__)
    app.config.update(SECRET_KEY='test', LOGIN_RATE_LIMIT_SOURCE='2 per minute',
                      LOGIN_RATE_LIMIT_ACCOUNT='5 per minute', RATELIMIT_STORAGE_URI='memory://')
    security = Blueprint('security', __name__)

    @security.route('/login', methods=['GET', 'POST'], endpoint='login')
    def sign_in():
        return 'test'

    app.register_blueprint(security)

    @app.post('/api/session/login')
    @login_rate_limited
    def api_sign_in():
        return 'test'

    init_app(app)
    client = app.test_client()
    for email in ('a@example.test', 'b@example.test'):
        assert client.post('/login', json={'email': email}, environ_base={'REMOTE_ADDR': '192.0.2.1'}).status_code == 200
    assert client.post('/api/session/login', json={'email': 'c@example.test'},
                       environ_base={'REMOTE_ADDR': '192.0.2.1'}).status_code == 429
    assert client.post('/api/session/login', json={'email': 'legitimate@example.test'},
                       environ_base={'REMOTE_ADDR': '198.51.100.1'}).status_code == 200
    assert client.get('/login', environ_base={'REMOTE_ADDR': '192.0.2.1'}).status_code == 200


def test_canonical_host_and_trusted_proxy_reject_host_poisoning(monkeypatch):
    import runpy
    from pathlib import Path
    from flask import url_for

    monkeypatch.setattr('dotenv.load_dotenv', lambda: None)
    for key, value in {
        'SECRET_KEY': 'test-only', 'SECURITY_PASSWORD_SALT': 'test-only',
        'DATABASE_USER': 'test', 'DATABASE_HOST': 'unused', 'DATABASE_PORT': '5432',
        'DATABASE_NAME': 'unused', 'WEB_BASE_URL': 'https://wms.example.test',
        'WAREHOUSE_BASE_URL': 'http://web:5002', 'PROXY_HOPS': '1', 'WEB_TRUSTED_HOSTS': '',
    }.items():
        monkeypatch.setenv(key, value)
    config = runpy.run_path(str(Path(__file__).resolve().parents[2] / 'Web/config.py'))
    app = Flask(__name__)
    app.config.update({key: value for key, value in config.items() if key.isupper()})
    init_security(app)

    @app.get('/reset/<token>', endpoint='security.reset_password')
    def reset(token):
        return 'test'

    @app.get('/link')
    def link():
        return url_for('security.reset_password', token='synthetic', _external=True)


    client = app.test_client()
    assert client.get('/link', headers={'Host': 'attacker.example.test'}).status_code == 400
    response = client.get('/link', headers={
        'Host': 'wms.example.test', 'X-Forwarded-Host': 'attacker.example.test',
        'X-Forwarded-Proto': 'https', 'X-Forwarded-For': '192.0.2.1',
    })
    assert response.get_data(as_text=True) == 'https://wms.example.test/reset/synthetic'
    assert client.get('/link', headers={'Host': 'web:5002'}).status_code == 200
    assert client.get('/link', headers={'Host': '127.0.0.1:5002'}).status_code == 200


def test_postgres_preview_blocks_write_functions_and_times_out():
    """Use only an explicitly provided test database, never application config."""
    import os
    from uuid import uuid4
    from sqlalchemy import create_engine
    from sqlalchemy.exc import DBAPIError
    from Web.page_system.rendering.helpers.page_runtime import build_dataset_preview

    url = os.environ.get('WT_RECEIPT_TEST_DATABASE_URL')
    if not url:
        pytest.skip('requires explicit WT_RECEIPT_TEST_DATABASE_URL')
    schema = 'security_preview_' + uuid4().hex
    app = Flask(__name__)
    app.config.update(SQLALCHEMY_DATABASE_URI=url, SQLALCHEMY_TRACK_MODIFICATIONS=False)
    db.init_app(app)
    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
            connection.execute(text(f'CREATE TABLE "{schema}".marker(value integer)'))
            connection.execute(text(f'''CREATE FUNCTION "{schema}".try_write() RETURNS integer
                LANGUAGE plpgsql AS $$ BEGIN
                    INSERT INTO "{schema}".marker VALUES (1); RETURN 1;
                END $$'''))
        with app.app_context():
            with pytest.raises(DBAPIError) as write_error:
                build_dataset_preview('proof', {'sql': f'SELECT "{schema}".try_write()', 'mode': 'scalar'}, {})
            assert write_error.value.orig.pgcode == '25006'  # read_only_sql_transaction
            with pytest.raises(DBAPIError) as timeout_error:
                build_dataset_preview('proof', {'sql': 'SELECT pg_sleep(10)', 'mode': 'scalar'}, {})
            assert timeout_error.value.orig.pgcode == '57014'  # query_canceled
            assert build_dataset_preview('ok', {'sql': 'SELECT 7', 'mode': 'scalar'}, {})['sample_data'] == 7
            assert db.session.execute(text(f'SELECT count(*) FROM "{schema}".marker')).scalar() == 0
            db.session.remove()
            db.engine.dispose()
    finally:
        with engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        engine.dispose()
