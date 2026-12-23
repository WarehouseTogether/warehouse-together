import ast
import sys
import unittest
from pathlib import Path


WEB_ROOT = Path(__file__).resolve().parents[2] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

import Web.api.handset as handset_module


class HandsetSettingsMetadataTest(unittest.TestCase):
    def test_normalize_settings_blob_maps_order_alias_and_trims_category(self):
        normalized = handset_module._normalize_settings_blob(
            {
                "default_location_id": {
                    "type": "String",
                    "default": "A-01",
                    "value": "A-02",
                    "description": "Default location",
                    "category": " Scope ",
                    "order": "10",
                }
            }
        )

        self.assertEqual(normalized["default_location_id"]["category"], "Scope")
        self.assertEqual(normalized["default_location_id"]["sort_order"], 10)
        self.assertNotIn("order", normalized["default_location_id"])

    def test_build_setting_entry_preserves_existing_grouping_metadata(self):
        entry = handset_module._build_setting_entry(
            existing_entry={
                "value": "FEFO",
                "category": "Adjustment",
                "sort_order": 120,
            },
            setting_type="String",
            default_value="FIFO",
            description="Selection mode",
            options=["FIFO", "FEFO"],
        )

        self.assertEqual(entry["value"], "FEFO")
        self.assertEqual(entry["category"], "Adjustment")
        self.assertEqual(entry["sort_order"], 120)

    def test_settings_visitor_extracts_category_and_order_metadata(self):
        source = """
async def start(config):
    await config.get(
        "default_location_id",
        default="",
        type="String",
        description="Default location",
        category="Scope",
        order=10,
    )
    await _config_get(
        config,
        "selection_mode",
        "FEFO",
        "String",
        "Selection mode",
        options=["FIFO", "FEFO"],
        category="Adjustment",
        sort_order=120,
    )
"""
        visitor = handset_module.SettingsVisitor()
        visitor.visit(ast.parse(source))

        self.assertEqual(visitor.settings["default_location_id"]["category"], "Scope")
        self.assertEqual(visitor.settings["default_location_id"]["sort_order"], 10)
        self.assertEqual(visitor.settings["selection_mode"]["category"], "Adjustment")
        self.assertEqual(visitor.settings["selection_mode"]["sort_order"], 120)
        self.assertEqual(visitor.settings["selection_mode"]["options"], ["FIFO", "FEFO"])


if __name__ == "__main__":
    unittest.main()
