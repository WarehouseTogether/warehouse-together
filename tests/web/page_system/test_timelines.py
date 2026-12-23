import copy
import json
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from flask import Flask

from Web.page_system import timelines
from Web.page_system.config_validator import ConfigValidator
from Web.page_system.operations import build_initial_page_config
from Web.page_system.rendering.helpers import page_operations
from Web.page_system.rendering.helpers.button_actions import resolve_button_action

CATALOG = Path(__file__).resolve().parents[3] / "Web/page_system/catalog/pages"


def config(**settings):
    base = build_initial_page_config("timeline", "Schedule")
    base["timeline"].update(settings)
    return base


def errors(cfg):
    return ConfigValidator.validate_config(cfg, "timeline")[1]


def test_new_timeline_pages_are_publishable():
    assert ConfigValidator.validate_config(build_initial_page_config("timeline", "New"), "timeline") == (True, [])


def test_goods_in_catalog_page_is_a_valid_timeline():
    cfg = json.loads((CATALOG / "goods-in-diary/inbound_schedule.json").read_text())
    assert cfg["type"] == "timeline"
    assert errors(cfg) == []


def test_item_link_may_leave_the_page_to_each_item():
    assert errors(config(item_link={"open_mode": "modal", "parameters": {"p_id": {"type": "table_column", "value": "id"}}})) == []


@pytest.mark.parametrize(
    "settings, message",
    [
        ({"lanes_sql": ""}, "timeline.lanes_sql is required"),
        ({"items_sql": "DELETE FROM wms.inbound_shipments"}, "timeline.items_sql"),
        ({"items_sql": "SELECT 1; SELECT 2"}, "single statement"),
        ({"colour": "red"}, "timeline.colour is not a timeline setting"),
        ({"day_start": "18:00", "day_end": "06:00"}, "day_start must be before"),
        ({"day_end": "25:00"}, "timeline.day_end must be HH:MM"),
        ({"default_view": "diary"}, "default_view must be day or week"),
        ({"status_values": {"OPEN": {"label": "Open", "severity": "red"}}}, "invalid severity"),
        ({"summary": {"title": "Spare", "sql": "UPDATE x SET y = 1"}}, "timeline.summary.sql"),
        ({"create_link": {"open_mode": "modal"}}, "timeline.create_link.link_page is required"),
        ({"item_link": {"link_page": ""}}, "timeline.item_link.link_page is required"),
        ({"create_link": {"link_page": "x", "open_mode": "popup"}}, "open_mode must be direct, modal or side"),
        ({"move_action": {"type": "navigate", "on_success": {"navigate": {"page": "x"}}}}, "sql or operation"),
        ({"buttons": {"move_action": {"title": "Move", "link": {"link_page": "x"}}}}, "reserved for move_action"),
        ({"buttons": {"btn": {"title": "Nothing"}}}, "needs a link or an action"),
    ],
)
def test_invalid_settings_are_rejected(settings, message):
    found = errors(config(**settings))
    assert any(message in error for error in found), found


def test_missing_timeline_block_is_rejected():
    assert errors({"type": "timeline", "header": {}, "parameters": {}}) == ["Timeline pages require a timeline object"]


def test_requested_range_needs_time_zones_and_a_short_window():
    start, end = timelines.requested_range(
        {"range_start": "2026-12-21T00:00:00Z", "range_end": "2026-12-22T00:00:00+00:00"}
    )
    assert start == datetime(2026, 12, 21, tzinfo=timezone.utc) and (end - start).days == 1
    for args in (
        {"range_start": "2026-12-21T00:00:00", "range_end": "2026-12-22T00:00:00Z"},
        {"range_start": "2026-12-21T00:00:00Z", "range_end": "2026-12-21T00:00:00Z"},
        {"range_start": "2026-12-01T00:00:00Z", "range_end": "2026-12-20T00:00:00Z"},
        {},
    ):
        with pytest.raises(ValueError):
            timelines.requested_range(args)


class _Result:
    def __init__(self, keys, rows):
        self._keys, self._rows = keys, rows

    def keys(self):
        return self._keys

    def mappings(self):
        return [dict(zip(self._keys, row)) for row in self._rows]


def test_query_checks_columns_limits_rows_and_serialises_times():
    when = datetime(2026, 12, 21, 9, tzinfo=timezone.utc)
    connection = Mock()
    connection.execute.return_value = _Result(["id", "title"], [(1, "A"), (2, "B"), (3, "C")])
    rows, truncated = timelines._query(connection, "SELECT 1", {}, 2, ("id", "title"), "lanes_sql")
    assert rows == [{"id": 1, "title": "A"}, {"id": 2, "title": "B"}] and truncated
    assert "LIMIT 3" in str(connection.execute.call_args[0][0])

    connection.execute.return_value = _Result(["id", "start_at"], [("x", when)])
    with pytest.raises(ValueError, match="items_sql must return column lane_id, end_at, title"):
        timelines._query(connection, "SELECT 1", {}, 5, timelines.COLUMNS["items_sql"], "items_sql")

    connection.execute.return_value = _Result(["start_at", "value"], [(when, 3)])
    rows, _ = timelines._query(connection, "SELECT 1", {}, 5, ("start_at", "value"), "summary.sql")
    assert rows == [{"start_at": "2026-12-21T09:00:00+00:00", "value": 3}]


def test_public_config_hides_read_sql_only():
    cfg = config(
        summary={"title": "Spare", "sql": "SELECT now() AS start_at, 1 AS value"},
        move_action={"type": "operation", "operation": "receiving.reschedule_inbound_shipment"},
    )
    public = timelines.public_config(copy.deepcopy(cfg))
    assert "lanes_sql" not in public["timeline"] and "items_sql" not in public["timeline"]
    assert public["timeline"]["summary"] == {"title": "Spare"}
    assert public["timeline"]["move_action"] == cfg["timeline"]["move_action"]
    assert "lanes_sql" in cfg["timeline"]


def test_move_action_and_buttons_resolve_like_table_actions():
    cfg = config(
        move_action={"type": "sql", "sql": "UPDATE wms.x SET lane = :lane_id WHERE id = :id"},
        buttons={"btn_hold": {"title": "Hold", "action": {"type": "sql", "sql": "SELECT 1"}}},
    )
    move = resolve_button_action(cfg, "timeline", "move_action")
    assert move.page_kind == "table" and move.button is None
    assert move.action["type"] == "sql" and move.action["selection"] == "single"
    assert resolve_button_action(cfg, "timeline", "btn_hold").button["title"] == "Hold"
    assert resolve_button_action(cfg, "timeline", "missing") is None
    assert resolve_button_action(config(), "timeline", "move_action") is None


def test_timeline_route_reports_bad_ranges_and_wrong_page_types(monkeypatch):
    from Web.page_system import access as permissions
    from Web.page_system.routes.configuration import config as routes

    app = Flask(__name__)
    page = {"page": SimpleNamespace(type="timeline", name="schedule"), "config": config()}
    monkeypatch.setattr(permissions, "check_page_access", lambda name: (page, None))
    load = Mock(return_value={"lanes": [], "items": [], "summary": None, "truncated": False})
    monkeypatch.setattr(timelines, "load", load)
    with app.test_request_context("/?range_start=2026-12-21T00:00:00Z&range_end=2026-12-22T00:00:00Z"):
        response = routes.gui_page_timeline.__wrapped__("schedule")
        assert response.cache_control.no_store and response.json["items"] == []
    load.side_effect = ValueError("range_start must be an ISO-8601 date-time with a time zone")
    with app.test_request_context("/"):
        response, status = routes.gui_page_timeline.__wrapped__("schedule")
        assert status == 400 and "range_start" in response.json["error"]
    page["page"].type = "Table"
    with app.test_request_context("/"):
        _, status = routes.gui_page_timeline.__wrapped__("schedule")
        assert status == 400


def test_reschedule_operation_uses_booking_rules():
    shipment = SimpleNamespace(id="S1", status="OPEN", receiving_slot_id=None, planned_start_at=None, planned_end_at=None)
    query = Mock()
    query.filter.return_value.with_for_update.return_value.populate_existing.return_value.first.return_value = shipment
    session = SimpleNamespace(query=Mock(return_value=query), commit=Mock())
    params = {"id": "S1", "lane_id": "DOOR1", "start_at": "2026-12-21T08:00:00Z", "end_at": "2026-12-21T09:30:00Z"}
    with patch.object(page_operations, "db", SimpleNamespace(session=session)), patch(
        "Web.engine.receiving.scheduling.validate_booking"
    ) as validate:
        result = page_operations.execute_page_operation(
            "receiving.reschedule_inbound_shipment", params, page_name="inbound_schedule", button_id="move_action"
        )
    assert result == {"id": "S1", "receiving_slot_id": "DOOR1"}
    assert validate.call_args.kwargs["receiving_slot_id"] == "DOOR1"
    assert shipment.planned_end_at == datetime(2026, 12, 21, 9, 30, tzinfo=timezone.utc)
    session.commit.assert_called_once()

    with pytest.raises(ValueError, match="start_at must include a time zone"):
        page_operations.execute_page_operation(
            "receiving.reschedule_inbound_shipment",
            {**params, "start_at": "2026-12-21T08:00:00"},
            page_name="inbound_schedule",
            button_id="move_action",
        )
