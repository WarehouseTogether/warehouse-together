from __future__ import annotations

import tempfile
import json
import unittest
from pathlib import Path

from process_catalog.core import discover_processes
from Web.permissions import BUILTIN_ROLE_NAMES


DAILY_PROCESSES = {
    "Move/Move_Loose_Stock.py", "Move/bin_to_bin_move.py", "Move/move_lp.py",
    "Move/single_step_replen.py", "Picking/Container_Picking.py", "Picking/bulk_picking.py",
    "Picking/full_pallet_picking.py", "Picking/trolley_scan_and_link_containers.py", "Receive/BlindReceive.py",
    "Receive/close_purchase_order.py", "Receive/inbound_arrival.py", "Receive/receive_asn.py",
    "Receive/receive_delivery.py", "Receive/receive_purchase_order.py",
    "Shipping/add_containers_to_shipment.py", "Shipping/create_outbound_shipment.py",
    "Shipping/directed_loading.py", "Shipping/ship_outbound_shipment.py",
    "Stock/stock_enquiry.py", "Utilities/Change_Equipment.py", "Utilities/activity_time.py",
    "Utilities/assign_parent_container.py", "Utilities/drop_equipment.py", "Utilities/print_label.py",
}
STOCK_CONTROL_PROCESSES = {
    "Stock/inventory_adjustment.py", "Stock/location_count.py", "Inspection/inspect_stock.py",
    "Picking/unpick_stock.py",
}


class HandsetProcessCatalogTests(unittest.TestCase):
    def test_shipped_process_defaults_separate_daily_work_from_stock_control(self) -> None:
        processes = {process.script_location: process for process in discover_processes()}
        # A new process needs an explicit review before it inherits daily access.
        self.assertEqual(set(processes), DAILY_PROCESSES | STOCK_CONTROL_PROCESSES)
        for script, process in processes.items():
            expected = BUILTIN_ROLE_NAMES - {"operative"} if script in STOCK_CONTROL_PROCESSES else BUILTIN_ROLE_NAMES
            self.assertEqual(set(process.roles), expected, script)

    def test_engine_installs_do_not_reintroduce_broad_count_or_adjustment_access(self) -> None:
        manifest_path = Path(__file__).resolve().parents[3] / "deployment/engine_setup/manifest.json"
        manifest = json.loads(manifest_path.read_text())
        for install in manifest["handset_process_installs"]:
            script = install["script_location"]
            if script in STOCK_CONTROL_PROCESSES:
                expected = BUILTIN_ROLE_NAMES - {"operative"}
            elif install["menu_path"].startswith("9. Admin/"):
                expected = {"admin", "shift_manager", "superuser"}
            else:
                expected = BUILTIN_ROLE_NAMES
            self.assertEqual(set(install["roles"]), expected, install["display_name"])

    def test_discovers_process_metadata_and_settings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = root / "manifest.json"
            manifest.write_text(
                """
                {
                  "catalog_schema": 1,
                  "catalog_version": "test",
                  "default_roles": ["admin"],
                  "exclude": ["Archive/**", "**/test_*.py"],
                  "source": "handset_process_files"
                }
                """,
                encoding="utf-8",
            )
            process_dir = root / "Processes"
            process_dir.mkdir()
            receive = process_dir / "Receive"
            receive.mkdir()
            (receive / "receive_purchase_order.py").write_text(
                '''
__name__ = "Receive Purchase Order"
__description__ = "Receive stock"
__default_handset_path__ = "Receive/1. Receive Purchase Order"

async def start(client, user, config, **kwargs):
    warehouse = config.get("warehouse", "MAIN", "String", "Default warehouse")
    return {"status": "ok", "outputs": {"warehouse": warehouse}}
''',
                encoding="utf-8",
            )

            processes = discover_processes(processes_dir=process_dir, manifest_path=manifest)

        self.assertEqual(len(processes), 1)
        process = processes[0]
        self.assertEqual(process.name, "Receive Purchase Order")
        self.assertEqual(process.category, "Receive")
        self.assertEqual(process.process_key, "receive.receive_purchase_order")
        self.assertEqual(process.roles, ["admin"])
        self.assertEqual(process.sort_order, 1)
        self.assertEqual(process.settings["warehouse"]["value"], "MAIN")

    def test_skips_tests_archive_and_files_without_start(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = root / "manifest.json"
            manifest.write_text(
                """
                {
                  "catalog_schema": 1,
                  "catalog_version": "test",
                  "default_roles": ["admin"],
                  "exclude": ["Archive/**", "**/test_*.py"],
                  "source": "handset_process_files"
                }
                """,
                encoding="utf-8",
            )
            process_dir = root / "Processes"
            (process_dir / "Archive").mkdir(parents=True)
            (process_dir / "Archive" / "old.py").write_text("async def start(): pass", encoding="utf-8")
            (process_dir / "test_skip.py").write_text("async def start(): pass", encoding="utf-8")
            (process_dir / "helper.py").write_text("def helper(): pass", encoding="utf-8")

            processes = discover_processes(processes_dir=process_dir, manifest_path=manifest)

        self.assertEqual(processes, [])


if __name__ == "__main__":
    unittest.main()
