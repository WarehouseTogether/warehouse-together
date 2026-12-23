import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from flask import Flask
from werkzeug.datastructures import MultiDict

from Web.page_system import matrices
from Web.page_system.config_validator import ConfigValidator
from Web.page_system.operations import build_initial_page_config

CATALOG = Path(__file__).resolve().parents[3] / "Web/page_system/catalog/pages"


def config(**settings):
    base = build_initial_page_config("matrix", "Grid")
    base["matrix"].update(settings)
    return base


def errors(cfg):
    return ConfigValidator.validate_config(cfg, "matrix")[1]


def test_new_matrix_pages_are_publishable():
    assert ConfigValidator.validate_config(build_initial_page_config("matrix", "New"), "matrix") == (True, [])


@pytest.mark.parametrize("name", ["planning_forecast", "planning_skills_matrix"])
def test_planning_catalog_pages_are_valid_matrices(name):
    cfg = json.loads((CATALOG / f"planning/{name}.json").read_text())
    assert cfg["type"] == "matrix"
    assert errors(cfg) == []


@pytest.mark.parametrize(
    "settings, message",
    [
        ({"sql": ""}, "matrix.sql is required"),
        ({"sql": "UPDATE wms.x SET y = 1"}, "matrix.sql"),
        ({"colour": "red"}, "matrix.colour is not a matrix setting"),
        ({"cell": None}, "matrix.cell is required"),
        ({"cell": {"type": "text"}}, "matrix.cell.type must be number or select"),
        ({"cell": {"type": "number", "min": "0"}}, "matrix.cell.min must be a number"),
        ({"cell": {"type": "number", "min": 5, "max": 1}}, "min must not be above"),
        ({"cell": {"type": "number", "step": 0}}, "step must be positive"),
        ({"cell": {"type": "number", "options": []}}, "matrix.cell.options is not a number cell setting"),
        ({"cell": {"type": "select", "options": []}, "show_totals": False}, "options must be a non-empty list"),
        ({"cell": {"type": "select", "options": [{"value": 1}]}, "show_totals": False}, "needs a value and a label"),
        ({"cell": {"type": "select", "options": [{"value": 1, "label": "One"}]}}, "show_totals needs number cells"),
        ({"show_totals": "yes"}, "show_totals must be true or false"),
        ({"save_action": None}, "matrix.save_action is required"),
        ({"save_action": {"type": "navigate", "on_success": {"navigate": {"page": "x"}}}}, "sql or operation"),
    ],
)
def test_invalid_settings_are_rejected(settings, message):
    cfg = config(**settings)
    if settings.get("cell") is None and "cell" in settings:
        cfg["matrix"].pop("cell")
    if settings.get("save_action") is None and "save_action" in settings:
        cfg["matrix"].pop("save_action")
    found = errors(cfg)
    assert any(message in error for error in found), found


def test_missing_matrix_block_is_rejected():
    assert errors({"type": "matrix", "header": {}, "parameters": {}}) == ["Matrix pages require a matrix object"]


@pytest.mark.parametrize(
    "parameter, message",
    [
        ({"type": "string", "options": [{"value": "a", "label": "A"}]}, "needs a label to show as a filter"),
        ({"type": "string", "label": "X", "options": []}, "options must be a list of {value, label}"),
        ({"type": "string", "label": "X", "options": [{"value": "a"}]}, "options must be a list of {value, label}"),
        ({"type": "string", "label": "X", "lookup_source": ""}, "lookup_source must be a lookup source code"),
        (
            {"type": "string", "label": "X", "lookup_source": "a", "options": [{"value": 1, "label": "1"}]},
            "options or lookup_source, not both",
        ),
        ({"type": "string", "label": 3}, "label must be text"),
        ({"type": "string", "label": "X", "sort_order": "1"}, "sort_order must be a number"),
    ],
)
def test_filter_parameters_are_validated(parameter, message):
    cfg = config()
    cfg["parameters"] = {"p": parameter}
    found = errors(cfg)
    assert any(message in error for error in found), found


def test_changed_cells_requires_keys_and_simple_values():
    cells = matrices.changed_cells({"cells": [{"row_key": "A", "col_key": "d1", "value": 4, "extra": 1}]})
    assert cells == [{"row_key": "A", "col_key": "d1", "value": 4}]
    for payload in (
        {},
        {"cells": []},
        {"cells": [{"col_key": "d1", "value": 1}]},
        {"cells": [{"row_key": "A", "col_key": "d1", "value": [1]}]},
        {"cells": [{"row_key": "A", "col_key": "d1", "value": True}]},
        {"cells": [{"row_key": "A", "col_key": "d1", "value": 1}] * (matrices.SAVE_LIMIT + 1)},
    ):
        with pytest.raises(ValueError):
            matrices.changed_cells(payload)


def _session():
    return SimpleNamespace(execute=Mock(), commit=Mock(), rollback=Mock())


def test_sql_save_runs_once_per_cell_and_commits_once():
    cfg = config(save_action={"type": "sql", "sql": "UPDATE t SET v = :value WHERE r = :row_key AND c = :col_key AND p = :p"})
    cfg["parameters"] = {"p": {"type": "string", "default": "x"}}
    session = _session()
    with patch.object(matrices, "db", SimpleNamespace(session=session)):
        saved = matrices.save(cfg, MultiDict({"p": "V1"}), [{"row_key": "A", "col_key": "d1", "value": 2}, {"row_key": "B", "col_key": "d1", "value": 3}], "grid")
    assert saved == 2
    assert [call.args[1] for call in session.execute.call_args_list] == [
        {"p": "V1", "row_key": "A", "col_key": "d1", "value": 2},
        {"p": "V1", "row_key": "B", "col_key": "d1", "value": 3},
    ]
    session.commit.assert_called_once()


def test_a_failing_cell_rolls_back_the_whole_save():
    session = _session()
    session.execute.side_effect = [None, RuntimeError("P0001: bad cell")]
    with patch.object(matrices, "db", SimpleNamespace(session=session)):
        with pytest.raises(RuntimeError):
            matrices.save(config(), MultiDict(), [{"row_key": "A", "col_key": 1, "value": 1}, {"row_key": "B", "col_key": 1, "value": 1}], "grid")
    session.commit.assert_not_called()
    session.rollback.assert_called_once()


def test_operation_save_is_called_once_with_every_cell():
    cfg = config(save_action={"type": "operation", "operation": "labour.save"})
    cells = [{"row_key": "A", "col_key": "d1", "value": 2}]
    with patch.object(matrices, "db", SimpleNamespace(session=_session())), patch(
        "Web.page_system.rendering.helpers.page_operations.execute_page_operation"
    ) as operation:
        matrices.save(cfg, MultiDict(), cells, "grid")
    operation.assert_called_once_with("labour.save", {"cells": cells}, page_name="grid", button_id="save_action")


class _Result:
    def __init__(self, keys, rows):
        self._keys, self._rows = keys, rows

    def keys(self):
        return self._keys

    def mappings(self):
        return [dict(zip(self._keys, row)) for row in self._rows]


def _engine(result):
    connection = Mock()
    connection.execute.return_value = result
    connection.__enter__ = Mock(return_value=connection)
    connection.__exit__ = Mock(return_value=False)
    connection.begin.return_value.__enter__ = Mock()
    connection.begin.return_value.__exit__ = Mock(return_value=False)
    return SimpleNamespace(engine=SimpleNamespace(connect=Mock(return_value=connection))), connection


def test_load_is_read_only_checks_columns_and_limits_cells():
    from decimal import Decimal

    keys = ["row_key", "row_title", "col_key", "col_title", "value"]
    database, connection = _engine(_Result(keys, [("A", "Alpha", "d1", "D1", Decimal("2.50"))]))
    with patch.object(matrices, "db", database):
        result = matrices.load(config(), MultiDict())
    assert result == {"cells": [{"row_key": "A", "row_title": "Alpha", "col_key": "d1", "col_title": "D1", "value": 2.5}], "truncated": False}
    driver_sql = [call.args[0] for call in connection.exec_driver_sql.call_args_list]
    assert driver_sql[0] == "SET TRANSACTION READ ONLY"
    assert f"LIMIT {matrices.CELL_LIMIT + 1}" in str(connection.execute.call_args.args[0])

    database, _ = _engine(_Result(["row_key", "value"], []))
    with patch.object(matrices, "db", database), pytest.raises(ValueError, match="row_title, col_key, col_title"):
        matrices.load(config(), MultiDict())


def test_public_config_hides_only_the_read_sql():
    cfg = config()
    public = matrices.public_config(cfg)
    assert "sql" not in public["matrix"]
    assert public["matrix"]["save_action"] == cfg["matrix"]["save_action"]
    assert "sql" in cfg["matrix"]


def _routes(monkeypatch, page_type="matrix"):
    from Web.page_system import access as permissions
    from Web.page_system.routes.configuration import config as routes

    page = {"page": SimpleNamespace(type=page_type, name="grid"), "config": config()}
    monkeypatch.setattr(permissions, "check_page_access", lambda name: (page, None))
    return routes


def test_matrix_routes_load_save_and_report_errors(monkeypatch):
    routes = _routes(monkeypatch)
    app = Flask(__name__)
    monkeypatch.setattr(matrices, "load", Mock(return_value={"cells": [], "truncated": False}))
    with app.test_request_context("/?p=1"):
        response = routes.gui_page_matrix.__wrapped__("grid")
        assert response.cache_control.no_store and response.json == {"cells": [], "truncated": False}

    monkeypatch.setattr(matrices, "save", Mock(return_value=2))
    body = {"cells": [{"row_key": "A", "col_key": "d1", "value": 1}, {"row_key": "B", "col_key": "d1", "value": 1}]}
    with app.test_request_context("/", method="POST", json=body):
        response = routes.gui_page_matrix_save.__wrapped__("grid")
        assert response.json == {"status": "ok", "saved": 2, "message": "Saved 2 changes"}

    with app.test_request_context("/", method="POST", json={"cells": []}):
        response, status = routes.gui_page_matrix_save.__wrapped__("grid")
        assert status == 400 and response.json["error"] == "There are no changes to save"

    error_response = Mock(return_value=("mapped", 400))
    monkeypatch.setattr("Web.page_system.routes.forms.routes._build_submit_error_response", error_response)
    matrices.save.side_effect = RuntimeError("boom")
    with app.test_request_context("/", method="POST", json=body):
        assert routes.gui_page_matrix_save.__wrapped__("grid") == ("mapped", 400)
    assert error_response.call_args.kwargs["action_id"] == "save_action"


def test_matrix_routes_reject_other_page_types(monkeypatch):
    routes = _routes(monkeypatch, page_type="Table")
    with Flask(__name__).test_request_context("/"):
        _, status = routes.gui_page_matrix.__wrapped__("grid")
        assert status == 400


def test_empty_date_parameters_are_not_set():
    from Web.page_system.rendering.helpers.param_utils import extract_and_cast

    params = extract_and_cast(MultiDict({"day": ""}), {"day": {"type": "date", "default": ""}, "on": {"type": "date"}})
    assert params == {"day": None, "on": None}
