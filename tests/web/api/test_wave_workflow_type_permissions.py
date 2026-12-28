"""Page grants authorize wave operations for Manage Wave and older pages of its first type."""
from tests.web.api.test_wave_operation_permissions import permission_app
from Web.database import db


def test_unrelated_page_grant_does_not_authorize_wave_operations(permission_app):
    app, identity, page = permission_app
    identity('supervisor')
    page.name, page.type = 'wave_orders', 'Table'
    db.session.commit()
    assert app.test_client().get('/operate').status_code == 403


def test_manage_wave_keeps_operation_access_as_a_record_page(permission_app):
    app, identity, page = permission_app
    identity('supervisor')
    page.type = 'record'
    db.session.commit()
    assert app.test_client().get('/operate').status_code == 200


def test_renamed_wave_workflow_retains_role_based_operation_access(permission_app):
    app, identity, page = permission_app
    identity('supervisor')
    page.name = 'custom_wave_workflow'
    db.session.commit()
    assert app.test_client().get('/operate').status_code == 200
