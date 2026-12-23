import importlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
MANIFEST_PATH = ROOT / "deployment" / "engine_setup" / "manifest.json"
MIGRATION_NAME = "Web.alembic.versions.20260818_120001_seed_returns_receiving_location"


def _manifest():
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def _setting_values(install):
    return {key: definition.get("value", definition.get("default")) for key, definition in install["settings"].items()}


def test_inbound_order_receiving_process_has_po_and_return_installs():
    installs = [
        install
        for install in _manifest()["handset_process_installs"]
        if install["process_key"] == "inbound.receive_purchase_order"
    ]

    assert len(installs) == 2
    installs_by_name = {install["display_name"]: install for install in installs}

    po_install = installs_by_name["PO Receive"]
    po_settings = _setting_values(po_install)
    assert po_settings["required_inbound_order_type"] == "PURCHASE_ORDER"
    assert po_settings["document_label"] == "Purchase Order"
    assert po_settings["document_short_label"] == "PO"
    assert po_settings["default_receiving_location"] == "INB"

    return_install = installs_by_name["Receive Return"]
    return_settings = _setting_values(return_install)
    assert return_install["menu_path"] == "1. Inbound/3. Returns/1. Receive Return"
    assert set(return_install["roles"]) == {"operative", "shift_manager", "stock_control", "superuser", "admin"}
    assert return_settings["required_inbound_order_type"] == "CUSTOMER_RETURN"
    assert return_settings["document_label"] == "Return"
    assert return_settings["document_short_label"] == "RMA"
    assert return_settings["default_receiving_location"] == "RETURNS-IN"
    assert return_settings["capture_lpn"] is True
    assert "allow_over_receipt" not in return_settings
    assert return_settings["show_outstanding_quantity"] is True
    assert return_settings["show_print_new_container_label"] is True


def test_return_order_sequence_is_registered():
    sequences = {sequence["code"]: sequence for sequence in _manifest()["sequence_registry"]}

    return_sequence = sequences["ReturnOrderID"]
    assert return_sequence["db_schema"] == "engine"
    assert return_sequence["db_sequence_name"] == "seq_returnorderid"
    assert return_sequence["prefix"] == "RMA"
    assert return_sequence["pad_width"] == 6


def test_returns_location_migration_is_idempotent_and_has_non_destructive_downgrade(monkeypatch):
    migration = importlib.import_module(MIGRATION_NAME)
    statements = []
    monkeypatch.setattr(migration.op, "execute", statements.append)

    migration.upgrade()
    zone_sql, location_type_sql, location_sql = (" ".join(statement.split()) for statement in statements)
    statements.clear()
    assert migration.down_revision == "20260817_120001"
    assert "INSERT INTO wms.zones" in zone_sql
    assert "'RECV', 'Receiving'" in zone_sql
    assert "ON CONFLICT (id) DO NOTHING" in zone_sql
    assert "INSERT INTO wms.location_types" in location_type_sql
    assert "'RETURNS_QC', 'Returns Inspection', false, false, false, false, true, false" in location_type_sql
    assert "ON CONFLICT (id) DO NOTHING" in location_type_sql
    assert "INSERT INTO wms.locations" in location_sql
    assert "'RETURNS-IN', 'RECV', 'RETURNS_QC'" in location_sql
    assert "ON CONFLICT (id) DO NOTHING" in location_sql

    migration.downgrade()
    assert statements == []
