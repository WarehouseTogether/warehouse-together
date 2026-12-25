"""Database errors must not show their SQL to people who can't administer it."""

from types import SimpleNamespace

import pytest
from flask import Flask
from sqlalchemy.exc import IntegrityError, ProgrammingError

from Web import error_text
from Web.api import app_setup, wave_management
from Web.error_text import public_error_text
from Web.page_system.rendering.helpers import page_operations
from Web.page_system.routes.forms import routes as forms
from Web.page_system.routes.tables import routes as tables

SECRET = "SELECT secret_column FROM secret_table"


def database_error(kind=ProgrammingError, **original):
    cause = Exception("driver text")
    cause.__dict__.update(original)
    return kind(SECRET, {"value": "secret-value"}, cause)


def sign_in(monkeypatch, *, admin):
    user = SimpleNamespace(is_authenticated=True, has_role=lambda role: admin and role == "admin")
    monkeypatch.setattr(error_text, "current_user", user)


def test_only_administrators_see_the_sql(monkeypatch):
    sign_in(monkeypatch, admin=False)
    assert public_error_text(database_error()) == error_text.DATABASE_ERROR
    assert public_error_text(database_error(IntegrityError)) == error_text.CONFLICT
    sign_in(monkeypatch, admin=True)
    assert SECRET in public_error_text(database_error())


def test_messages_written_for_people_are_kept(monkeypatch):
    sign_in(monkeypatch, admin=False)
    assert public_error_text(ValueError("Bin is full")) == "Bin is full"
    raised = database_error(pgcode="P0001", diag=SimpleNamespace(message_primary="Unit is in use"))
    assert public_error_text(raised) == "Unit is in use"


class Query:
    def __init__(self, result):
        self.result = result

    def filter_by(self, **_):
        return self

    def first(self):
        return self.result


@pytest.mark.parametrize("admin", [False, True])
def test_table_form_and_wave_errors(monkeypatch, admin):
    sign_in(monkeypatch, admin=admin)
    rollbacks = []

    def fail(*_args, **_kwargs):
        raise database_error()

    table = SimpleNamespace(id=1, name="t", active=True, type="Table")
    session = SimpleNamespace(
        query=lambda model: Query(table if model is tables.Pages else SimpleNamespace(data={})),
        rollback=lambda: rollbacks.append(True), execute=fail,
    )
    fake_db = SimpleNamespace(session=session)
    monkeypatch.setattr(tables, "db", fake_db)
    monkeypatch.setattr(tables, "user_has_access_to_page", lambda page: True)
    monkeypatch.setattr(tables, "TableRenderer", fail)

    monkeypatch.setattr(forms, "db", fake_db)
    monkeypatch.setattr(forms, "get_page_by_name", lambda name: SimpleNamespace(active=True, type="Form"))
    monkeypatch.setattr(forms, "user_has_access_to_page", lambda page: True)
    monkeypatch.setattr(forms, "get_live_version", lambda page: object())
    monkeypatch.setattr(forms, "_is_form_page", lambda *_: True)
    monkeypatch.setattr(page_operations, "execute_page_operation", fail)

    monkeypatch.setattr(wave_management, "db", fake_db)
    monkeypatch.setattr(wave_management, "serialize_available_orders", fail)

    app = Flask(__name__)
    bodies = []
    with app.test_request_context("/", method="POST", json={}):
        response, status = tables.datatables_json.__wrapped__(page="t")
        assert status == 500
        bodies.append(response.get_data(as_text=True))
        monkeypatch.setattr(
            forms, "parse_page_config", lambda _: {"load_source": {"type": "operation", "operation": "x"}}
        )
        response, status = forms.gui_form_load.__wrapped__("f")
        assert status == 500
        bodies.append(response.get_data(as_text=True))
        monkeypatch.setattr(forms, "parse_page_config", lambda _: {"load_sql": "SELECT 1"})
        response, status = forms.gui_form_preview_load.__wrapped__("f")
        assert status == 500
        bodies.append(response.get_data(as_text=True))
        bodies.append(wave_management.get_available_orders.__wrapped__().get_data(as_text=True))
    assert [SECRET in body for body in bodies] == [admin] * 4
    assert len(rollbacks) == 3


def test_api_documentation_ignores_specs_named_in_its_address():
    """Swagger UI before 4.1.3 loads any spec given as ?url= or ?configUrl=."""
    app = Flask(__name__)
    app_setup.configure_api(app, SimpleNamespace(exempt=lambda _: None))
    version = app.config["OPENAPI_SWAGGER_UI_URL"].rstrip("/").rsplit("@", 1)[1]
    assert tuple(map(int, version.split("."))) >= (4, 1, 3)
