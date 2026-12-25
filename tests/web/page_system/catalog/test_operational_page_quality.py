"""Product-level checks for the representative operational page set."""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

from Web.page_system.rendering.helpers.form_validator import FormValidator


ROOT = Path(__file__).resolve().parents[4]
CATALOG_ROOT = ROOT / "Web" / "page_system" / "catalog"


def _load_json(relative_path: str) -> dict:
    return json.loads((CATALOG_ROOT / relative_path).read_text(encoding="utf-8"))


def _manifest_entries() -> dict[str, dict]:
    manifest = _load_json("manifest.json")
    return {page["name"]: page for folder in manifest["folders"] for page in folder.get("pages", [])}


def _handset_paths() -> set[str]:
    paths: set[str] = set()
    pattern = re.compile(r'^__default_handset_path__\s*=\s*["\']([^"\']+)["\']', re.MULTILINE)
    for path in (ROOT / "Handset_Server" / "Handset" / "Processes").rglob("*.py"):
        match = pattern.search(path.read_text(encoding="utf-8"))
        if match:
            paths.add(match.group(1))
    return paths


def test_operational_order_queue_has_business_labels_and_priority() -> None:
    entries = _manifest_entries()
    config = _load_json("pages/orders/order_headers.json")
    table = config["elements"]["table"]

    assert entries["order_headers"]["alias"] == config["header"]["title"] == "Orders"
    assert "view_orderlines_link" not in table["columns"]
    assert [button["sort_order"] for button in table["buttons"].values()] == [1, 2, 3, 4, 5, 6, 7, 8]
    assert {button["title"] for button in table["buttons"].values()} == {
        "Import",
        "Create Order",
        "Edit Order",
        "Manage Order Lines",
        "Put On Hold",
        "Take Off Hold",
        "Cancel Order",
        "Delivery Note",
    }
    assert all("_" not in column["title"] for column in table["columns"].values())
    assert "ORDER BY" in table["sql"]
    assert "ship_by_date ASC NULLS LAST" in table["sql"]


def test_purchase_order_queue_has_business_labels_and_receipt_safe_totals() -> None:
    entries = _manifest_entries()
    config = _load_json("pages/receiving/purchase_orders.json")
    table = config["elements"]["table"]

    assert entries["purchase_orders"]["alias"] == config["header"]["title"] == "Purchase Orders"
    assert all("_" not in column["title"] for column in table["columns"].values())
    assert table["columns"]["id"]["title"] == "Purchase Order"
    assert table["columns"]["expected_arrival_date"]["title"] == "Expected Arrival"
    assert "SELECT inbound_order_line_id, SUM(quantity) AS received_quantity" in table["sql"]
    assert "ORDER BY" in table["sql"]


def test_inventory_by_location_uses_active_preaggregated_allocations() -> None:
    config = _load_json("pages/inventory/inventory_by_location.json")
    sql = config["elements"]["table"]["sql"]

    assert "WITH active_allocations AS" in sql
    assert "WHERE status IN ('ALLOCATED', 'COMMITTED')" in sql
    assert "GROUP BY inventory_id" in sql
    assert "LEFT JOIN active_allocations a ON i.id = a.inventory_id" in sql
    assert "LEFT JOIN allocations a ON i.id = a.inventory_id" not in sql


def test_outbound_shipments_can_remove_only_empty_open_shipments() -> None:
    config = _load_json("pages/load-ship/outbound_shipments.json")
    button = config["elements"]["table"]["buttons"]["remove_empty_shipment"]
    sql = button["action"]["sql"]

    assert button["title"] == "Remove"
    assert button["action"]["selection"] == "single"
    assert button["action"]["confirm"]
    assert "UPPER(v_status) <> 'OPEN'" in sql
    assert "FROM wms.outbound_shipment_lines" in sql
    assert "DELETE FROM wms.outbound_shipments" in sql


def test_outbound_shipment_create_uses_validated_api_and_supports_journey_planning() -> None:
    config = _load_json("pages/load-ship/add_outbound_shipment.json")
    fields = {field.get("name"): field for field in config["form_structure"]}
    action = fields["btn_create"]["action"]["request"]

    assert fields["reference"]["required"] is True
    assert fields["journey_id"]["lookup_source"] == "journeys"
    assert fields["delivery_sequence"]["type"] == "number"
    assert action["method"] == "POST"
    assert action["url"] == "/api/outbound-shipments"
    assert action["json_mapping"]["journey_id"]["value"] == "journey_id"


def test_manual_order_form_has_plain_guidance_and_configured_validation() -> None:
    config = _load_json("pages/orders/create_order.json")
    fields = {field.get("name"): field for field in config["form_structure"]}
    alert = fields["alert_1745164859563"]

    assert "<" not in alert["text"] and ">" not in alert["text"]
    assert all(
        fields[name]["required"] is True
        for name in (
            "txt_orderid",
            "client_id",
            "txt_customername",
            "txt_ship_by_date",
        )
    )
    assert fields["txt_orderid"]["pattern"]
    assert fields["txt_ship_by_date"]["min"] == "today"
    action = fields["button_1745164953627"]["action"]
    assert "sql" not in action
    request = action["request"]
    assert (request["method"], request["url"]) == ("POST", "/api/orders")
    assert request["json_mapping"]["client_id"] == {"type": "form_field", "value": "client_id"}
    assert request["json_mapping"]["ship_by_date"] == {"type": "form_field", "value": "txt_ship_by_date"}
    valid, errors = FormValidator(config["form_structure"], today=date(2026, 10, 4)).validate({
        "txt_orderid": "ORD-1", "client_id": "CLIENT", "txt_customername": "Customer", "txt_ship_by_date": "2026-10-03",
    })
    assert valid is False
    assert set(errors) == {"txt_ship_by_date"}

    valid, errors = FormValidator(config["form_structure"]).validate({})
    assert valid is False
    assert set(errors) == {
        "txt_orderid",
        "client_id",
        "txt_customername",
        "txt_ship_by_date",
    }


def test_representative_process_flows_fit_and_only_reference_real_destinations() -> None:
    entries = _manifest_entries()
    handset_paths = _handset_paths()
    expected = {
        "pages/receiving/inbound_process_overview.json": (
            "inbound_process_overview",
            "Inbound Process Overview",
            {"operative", "shift_manager", "stock_control", "superuser"},
        ),
        "pages/shipping/overview_flow.json": (
            "overview_flow",
            "Outbound Shipping Overview",
            {"operative", "shift_manager", "stock_control", "superuser"},
        ),
    }

    for relative_path, (page_name, title, roles) in expected.items():
        config = _load_json(relative_path)
        nodes = {node["id"]: node for node in config["nodes"]}

        assert entries[page_name]["alias"] == config["header"]["title"] == title
        assert set(entries[page_name]["roles"]) == roles
        assert config["flow_config"]["fit_view"] is True
        assert "viewport" not in config["flow_config"]
        assert all(edge["from"] in nodes and edge["to"] in nodes for edge in config["edges"])
        assert {node["link_page"] for node in nodes.values() if node.get("link_page")} <= set(entries)
        assert {
            node["description"].removeprefix("Handset: ")
            for node in nodes.values()
            if node.get("description", "").startswith("Handset: ")
        } <= handset_paths

    shipping = _load_json("pages/shipping/overview_flow.json")
    assert "elements" not in shipping
    assert "inbound" not in json.dumps(shipping).lower()


def test_no_page_shows_a_database_name_or_editor_default_as_text() -> None:
    raw_name = re.compile(r"[a-z]+(_[a-z]+)*")
    defaults = {"Form Title", "heading text"}
    problems = []
    for name, entry in _manifest_entries().items():
        config = _load_json(entry["config"])
        header = config.get("header") or {}
        for text in (entry["alias"], header.get("title") or "", header.get("header_text") or ""):
            if text in defaults or text != text.strip() or "(Form)" in text or raw_name.fullmatch(text):
                problems.append((name, text))
        columns = ((config.get("elements") or {}).get("table") or {}).get("columns") or {}
        problems += [
            (name, column["title"])
            for column in columns.values()
            if column.get("visible", True) and raw_name.fullmatch(column.get("title") or "")
        ]
        if '"placeholder": "Enter New ' in json.dumps(config):
            problems.append((name, "placeholder"))
    assert problems == []


def test_location_zone_filter_treats_the_zone_as_text() -> None:
    # Zone codes are text, so a numeric filter made the whole page fail.
    assert _load_json("pages/locations/locations.json")["elements"]["table"]["columns"]["zone_id"]["type"] == "text"
