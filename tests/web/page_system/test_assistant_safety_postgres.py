"""Designer SQL checks against PostgreSQL. Set WT_ASSISTANT_TEST_DATABASE_URL to an empty test database."""

import json
import os

import pytest
from flask import Flask
from sqlalchemy import text

from Web.database import db
from Web.models import GlobalSettings
from Web.page_system import assistant_library as lib
from Web.services import secret_settings

SECRET = "example-secret"
KEY = "(SELECT value FROM engine.global_settings WHERE key = 'google_api_key')"


@pytest.fixture(scope="module")
def database():
    url = os.environ.get("WT_ASSISTANT_TEST_DATABASE_URL")
    if not url:
        pytest.skip("requires explicit WT_ASSISTANT_TEST_DATABASE_URL")
    app = Flask(__name__)
    app.config.update(SQLALCHEMY_DATABASE_URI=url, SECRET_KEY="test")
    db.init_app(app)
    with app.app_context():
        with db.engine.begin() as conn:
            if conn.scalar(text("SELECT count(*) FROM pg_namespace WHERE nspname IN ('engine', 'wms')")):
                pytest.fail("WT_ASSISTANT_TEST_DATABASE_URL must be an empty test database")
            conn.execute(text("CREATE SCHEMA engine"))
            conn.execute(text("CREATE SCHEMA wms"))
            GlobalSettings.__table__.create(conn)
            conn.execute(
                text("INSERT INTO engine.global_settings (key, value) VALUES ('google_api_key', :v), ('company', 'Acme')"),
                {"v": SECRET},
            )
            conn.execute(text("CREATE TABLE wms.items (sku text, qty int)"))
            conn.execute(text("INSERT INTO wms.items VALUES ('private-sku', 5)"))
            conn.execute(text("CREATE VIEW wms.settings_view AS SELECT value AS v FROM engine.global_settings"))
            conn.execute(text("CREATE SEQUENCE wms.order_seq"))
        yield app
        db.session.remove()
        with db.engine.begin() as conn:
            conn.execute(text("DROP SCHEMA engine, wms CASCADE"))


@pytest.mark.parametrize(
    "sql",
    [
        f"SELECT {KEY}::int AS n",
        f"SELECT {KEY}::regclass AS n",
        "SELECT value::int AS n FROM engine.global_settings",
        'SELECT value::int AS n FROM "engine"."global_settings"',
        "SELECT v::int AS n FROM wms.settings_view",
        f"SELECT 1 AS n WHERE {KEY} LIKE 'e%'",
        f"SELECT 1 / (CASE WHEN {KEY} LIKE 'e%' THEN 0 ELSE 1 END) AS n",
        "SELECT query_to_xml('select value::regclass from engine.global_settings', true, true, '') AS n",
        "SELECT most_common_vals::text::int AS n FROM pg_stats",
        "SELECT sku::int AS n FROM wms.items",
        "SELECT sku::regclass AS n FROM wms.items",
        "SELECT sku::date AS n FROM wms.items",
    ],
)
def test_no_row_value_is_returned(database, sql):
    form = {"load_sql": sql, "form_structure": [{"name": "n", "autoPopulateColumn": "n"}]}
    results = json.dumps([lib.check_select(sql, {}), lib.preview_form(form, {})])
    assert SECRET not in results and "private-sku" not in results


def test_private_tables_give_no_yes_or_no_answer(database):
    answers = [lib.check_select(f"SELECT 1 AS n WHERE {KEY} LIKE '{start}%'", {}) for start in ("e", "z")]
    assert answers[0] == answers[1] and "rowFound" not in answers[0]


def test_useful_answers_are_kept(database):
    assert lib.check_select("SELECT sku FROM wms.items WHERE qty = :qty", {"qty": {}}, {"qty": 5}) == {
        "columns": ["sku"],
        "parameters": ["qty"],
        "rowFound": True,
    }
    assert 'column "skuu" does not exist' in lib.check_select("SELECT skuu FROM wms.items", {})["error"]
    assert 'relation "wms.item" does not exist' in lib.check_select("SELECT sku FROM wms.item", {})["error"]
    assert "rowFound" in lib.check_select("SELECT nextval('wms.order_seq') AS n", {})
    assert "rowFound" in lib.check_select("SELECT column_name FROM information_schema.columns", {})
    form = {
        "load_sql": "SELECT sku, NULL AS note FROM wms.items",
        "form_structure": [{"name": n, "autoPopulateColumn": n} for n in ("sku", "note")],
    }
    assert lib.preview_form(form, {})["fields"] == {"sku": "filled", "note": "empty"}


def test_parameter_values_are_not_quoted(database):
    answer = lib.check_select("SELECT CAST(:ref AS regclass) AS n", {"ref": {}}, {"ref": "private_ref"})
    assert "private_ref" not in json.dumps(answer)


def test_saved_keys_are_encrypted_once(database):
    assert secret_settings.encrypt_saved() == 1
    assert secret_settings.encrypt_saved() == 0
    values = dict(db.session.query(GlobalSettings.key, GlobalSettings.value).all())
    assert values["company"] == "Acme" and SECRET not in values["google_api_key"]
    assert secret_settings.reveal("google_api_key", values["google_api_key"]) == SECRET


def test_draft_form_errors_do_not_quote_rows(database, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    from Web.page_system.rendering.helpers import param_utils
    from Web.page_system.routes.configuration import config as config_routes
    from Web.page_system.routes.forms import routes

    draft = SimpleNamespace(version="AI draft from 1")
    versions = MagicMock()
    versions.query.filter_by.return_value.first.return_value = draft
    monkeypatch.setattr(routes, "PageVersions", versions)
    monkeypatch.setattr(routes, "get_page_by_name", lambda name: SimpleNamespace(id=1, active=True, type="Form"))
    monkeypatch.setattr(routes, "user_has_access_to_page", lambda page: True)
    monkeypatch.setattr(routes, "get_live_version", lambda page: draft)
    monkeypatch.setattr(config_routes, "_require_admin_for_page_edit", lambda page: None)
    monkeypatch.setattr(param_utils, "current_user_binds", lambda: {"current_user_id": 1})

    def load(sql):
        fields = [{"name": "n", "type": "text", "autoPopulateColumn": "n"}]
        monkeypatch.setattr(routes, "parse_page_config", lambda v: {"type": "form", "load_sql": sql, "form_structure": fields})
        with database.test_request_context("/?_preview_draft=2"):
            result = routes.gui_form_load.__wrapped__("orders")
        return result if isinstance(result, tuple) else (result, 200)

    for sql in (f"SELECT {KEY}::int AS n", "SELECT sku::regclass AS n FROM wms.items"):
        response, status = load(sql)
        assert status == 400
        assert SECRET not in response.get_data(True) and "private-sku" not in response.get_data(True)
    assert "skuu" in load("SELECT skuu AS n FROM wms.items")[0].get_json()["error"]
    response, status = load("SELECT sku AS n FROM wms.items WHERE :current_user_id = 1")
    assert (status, response.get_json()["values"]) == (200, {"n": "private-sku"})
