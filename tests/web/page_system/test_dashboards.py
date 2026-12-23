from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from flask import Flask

from Web.page_system import dashboards
from Web.page_system.config_validator import ConfigValidator
from Web.page_system.operations import build_initial_page_config


def access(kind, name):
    return dict(page=SimpleNamespace(name=name, alias=name, type=kind), config=build_initial_page_config(kind, name))


@pytest.mark.parametrize("kind", ["widget", "dashboard"])
def test_defaults_are_deployable(kind):
    assert ConfigValidator.validate_config(build_initial_page_config(kind, "New"), kind) == (True, [])


@pytest.mark.parametrize(
    "sql", ["DELETE FROM stock", "SELECT 1; SELECT 2", "WITH x AS (DELETE FROM stock RETURNING id) SELECT * FROM x"]
)
def test_rejects_writes_and_extra_statements(sql):
    config = build_initial_page_config("widget", "New")
    config["widget"]["sql"] = sql
    assert not ConfigValidator.validate_config(config)[0]


def test_live_widget_permissions_filters_and_reuse(monkeypatch):
    parent = access("dashboard", "dispatch")
    child = access("widget", "orders")
    child["config"]["parameters"] = {"client": {"type": "string"}, "days": {"type": "integer", "default": 3}}
    parent["config"]["parameters"] = {"client": {"type": "string"}, "other": {"type": "string"}}
    parent["config"]["dashboard"]["widgets"] = [{"page": key} for key in ("orders", "denied", "orders", "nested")]
    checked = Mock(side_effect=[(child, None), (None, ("denied", 403)), (parent, None)])
    monkeypatch.setattr(dashboards, "check_page_access", checked)
    query = Mock(return_value={"rows": [{"value": 19}]})
    monkeypatch.setattr(dashboards, "query_rows", query)
    with Flask(__name__).app_context():
        response = dashboards.render(parent, parent["config"], {"client": "A'B", "other": "ignored", "days": 90})
    query.assert_called_once_with("SELECT 0 AS value", {"client": "A'B", "days": 3})
    assert response["orders"]["rows"] == [{"value": 19}]
    assert "sql" not in response["orders"]["widget"]
    assert response["denied"] == response["nested"] and "error" in response["denied"]


def test_query_error_does_not_leak_or_break_next_widget(monkeypatch):
    parent = access("dashboard", "dispatch")
    parent["config"]["dashboard"]["widgets"] = [{"page": "a"}, {"page": "b"}]
    monkeypatch.setattr(dashboards, "check_page_access", lambda name: (access("widget", name), None))
    monkeypatch.setattr(dashboards, "query_rows", Mock(side_effect=[ValueError("private"), {"rows": []}]))
    with Flask(__name__).app_context():
        result = dashboards.render(parent, parent["config"], {})
    assert "private" not in result["a"]["error"]
    assert result["b"]["rows"] == []


def test_invalid_layout():
    for section in (
        {"widgets": ["a"]},
        {"widgets": [{"page": "x", "width": 15}]},
        {"widgets": [], "refresh": 1},
        {"widgets": [{"page": "x"}] * 25},
    ):
        assert not ConfigValidator.validate_config({"type": "dashboard", "dashboard": section})[0]


def test_only_admin_can_preview_draft_sql(monkeypatch):
    from Web.page_system import access as permissions
    from Web.page_system.routes.configuration import config as routes

    app = Flask(__name__)
    app.register_blueprint(routes.gui_pages_config_bp)
    widget = access("widget", "orders")
    widget["page"].id = 1
    monkeypatch.setattr(permissions, "check_page_access", lambda name: (widget, None))
    monkeypatch.setattr(routes, "current_user", SimpleNamespace(has_role=lambda role: False, id=9))
    query = Mock(return_value={"rows": [{"value": 0}]})
    monkeypatch.setattr(dashboards, "query_rows", query)
    with app.test_request_context(method="POST", json=widget["config"]):
        _, status = routes.gui_page_widgets.__wrapped__("orders")
        assert status == 403
        query.assert_not_called()
    with app.test_request_context(method="GET", json={"widget": {"sql": "SELECT 99"}}):
        result = routes.gui_page_widgets.__wrapped__("orders")
        assert result.cache_control.no_store
        assert result.json["widgets"]["orders"]["rows"] == [{"value": 0}]
        query.assert_called_once_with("SELECT 0 AS value", {})
