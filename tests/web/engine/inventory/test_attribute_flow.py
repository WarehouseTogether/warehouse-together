import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy.dialects import postgresql


WEB_ROOT = Path(__file__).resolve().parents[4] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

from Web.api.inventory import _effective_attributes_filter
from Web.api.schemas import InventoryRowSchema
from Web.engine.inventory.service import _inventory_merge_attributes_key
from Web.engine.shipping.service import _effective_inventory_attributes


class InventoryAttributeFlowTest(unittest.TestCase):
    def test_inventory_row_schema_prefers_lot_attributes(self):
        row = SimpleNamespace(
            lot=SimpleNamespace(
                lot_code="LOT-001",
                attributes={"supplier_batch": "SUP-1"},
            ),
            attributes={"legacy_batch": "LEG-1"},
        )

        payload = InventoryRowSchema().dump(row)

        self.assertEqual(payload["lot_code"], "LOT-001")
        self.assertEqual(payload["attributes"], {"supplier_batch": "SUP-1"})

    def test_inventory_row_schema_returns_none_without_lot_attributes(self):
        row = SimpleNamespace(
            lot=None,
        )

        payload = InventoryRowSchema().dump(row)

        self.assertIsNone(payload["attributes"])

    def test_merge_key_is_empty_without_legacy_inventory_attributes(self):
        row = SimpleNamespace(
            owner_id="OWNER-1",
            lot_id=501,
        )

        key = _inventory_merge_attributes_key(row)

        self.assertEqual(key, ())

    def test_shipment_snapshot_attributes_prefer_lot_attributes(self):
        row = SimpleNamespace(
            lot=SimpleNamespace(attributes={"supplier_batch": "SUP-1"}),
        )

        snapshot = _effective_inventory_attributes(row)

        self.assertEqual(snapshot, {"supplier_batch": "SUP-1"})

    def test_shipment_snapshot_attributes_are_empty_without_lot(self):
        row = SimpleNamespace(lot=None)

        snapshot = _effective_inventory_attributes(row)

        self.assertEqual(snapshot, {})

    def test_inventory_attributes_filter_prefers_lot_attributes_for_lotted_rows(self):
        expression = _effective_attributes_filter({"supplier_batch": "SUP-1"})

        compiled = str(expression.compile(dialect=postgresql.dialect()))

        self.assertIn("wms.inventory_lots.attributes", compiled)
        self.assertNotIn("wms.inventory.attributes", compiled)


if __name__ == "__main__":
    unittest.main()
