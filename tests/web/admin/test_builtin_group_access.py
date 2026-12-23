"""Group labels remain presentation-only; only Admin reaches user administration."""
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from flask import Flask, abort, g, request
from flask_principal import Identity, RoleNeed
from flask_smorest import Api
from jinja2 import ChoiceLoader, DictLoader, Environment, FileSystemLoader

from Web.admin.users.user_administration import user_administration, _role_choices
from Web.api.users import blp as users_api
from Web.models import Role
from Web.services.user_management import is_builtin_role_name


@pytest.fixture
def admin_app():
    app = Flask(__name__)
    app.config.update(TESTING=True, SECRET_KEY='test', WTF_CSRF_ENABLED=False,
                      API_TITLE='Admin role tests', API_VERSION='v1', OPENAPI_VERSION='3.0.2')
    app.extensions['security'] = SimpleNamespace(_unauthorized_callback=None, _unauthz_handler=lambda *_: abort(403))
    app.register_blueprint(user_administration, url_prefix='/useradmin')
    Api(app).register_blueprint(users_api)

    @app.before_request
    def principal():
        g.identity = Identity('test')
        g.identity.provides.add(RoleNeed(request.headers.get('X-Test-Group', 'operative')))
    return app


@pytest.mark.parametrize('group', ['superuser', 'operative', 'stock_control', 'custom_group'])
def test_non_admin_groups_cannot_reach_any_user_or_group_management_action(admin_app, group):
    client = admin_app.test_client()
    headers = {'X-Test-Group': group}
    with patch('Web.api.auth_utils.validate_session_or_api_key', return_value=True):
        for path, method in (
            ('/useradmin/users', 'GET'), ('/useradmin/roles', 'GET'),
            ('/useradmin/add_role', 'POST'), ('/useradmin/rename_role/1', 'POST'),
            ('/useradmin/delete_role/1', 'POST'), ('/useradmin/user/create', 'POST'),
            ('/useradmin/user/edit/1', 'POST'), ('/useradmin/user/assign-roles/1', 'POST'),
            ('/useradmin/user/enable/1', 'POST'), ('/useradmin/user/disable/1', 'POST'),
            ('/useradmin/user/change-password/1', 'POST'), ('/api/roles', 'GET'),
            ('/api/roles', 'POST'), ('/api/users', 'GET'), ('/api/users', 'POST'),
            ('/api/users/1', 'PATCH'), ('/api/users/1', 'DELETE'),
        ):
            response = client.open(path, method=method, headers=headers, json={})
            assert response.status_code == 403, (group, method, path, response.status_code)


def test_admin_reaches_group_management_and_role_choices_use_friendly_labels(admin_app):
    roles = [Role(id=n, name=name) for n, name in enumerate(('admin', 'superuser', 'operative', 'stock_control', 'custom'), 1)]
    module = import_module('Web.admin.users.user_administration')
    with patch.object(module.user_management, 'list_roles', return_value=roles), patch.object(module, 'render_template', return_value='allowed'):
        assert admin_app.test_client().get('/useradmin/roles', headers={'X-Test-Group': 'admin'}).status_code == 200
        assert _role_choices() == [(1, 'Admin'), (2, 'Superuser'), (3, 'Operative'), (4, 'Stock Control'), (5, 'custom')]


def test_builtin_groups_show_friendly_labels_without_delete_actions():
    templates = Path(__file__).resolve().parents[3] / 'Web/admin/users/templates'
    env = Environment(loader=ChoiceLoader([DictLoader({'base.html': '{% block content %}{% endblock %}'}), FileSystemLoader(templates)]))
    roles = [Role(id=n, name=name) for n, name in enumerate(('admin', 'superuser', 'operative', 'stock_control', 'custom'), 1)]
    html = env.get_template('list_roles.html').render(
        roles=roles, is_builtin_role_name=is_builtin_role_name, csrf_token=lambda: 'token',
        url_for=lambda endpoint, **kwargs: endpoint + '/' + str(kwargs.get('role_id', '')),
    )
    for label in ('Admin', 'Superuser', 'Operative', 'Stock Control'):
        assert label in html
    assert html.count('Edit Description') == 4
    assert html.count('user_administration.delete_role/') == 1
    assert 'user_administration.delete_role/5' in html
