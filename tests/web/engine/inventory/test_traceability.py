import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch


WEB_ROOT = Path(__file__).resolve().parents[4] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

from Web.engine.inventory import traceability


def _rule(attribute_id, *, required=False, data_type="text", config=None, active=True):
    attribute = SimpleNamespace(
        id=attribute_id,
        data_type=data_type,
        config=config or {},
        active=active,
    )
    return SimpleNamespace(
        attribute_id=attribute_id,
        required_on_receipt=required,
        attribute=attribute,
    )


class TraceabilityRulesTest(unittest.TestCase):
    def test_validate_product_config_rejects_minimum_life_without_expiry(self):
        product = SimpleNamespace(
            attribute_group_id=None,
            lot_tracked=False,
            expiry_tracked=False,
            minimum_life_on_receipt=7,
        )

        with patch.object(traceability, "_load_group_attribute_rules", return_value=[]):
            with self.assertRaisesRegex(ValueError, "minimum_life_on_receipt"):
                traceability.validate_product_traceability_configuration(MagicMock(), product)

    def test_validate_product_config_rejects_attribute_group_without_lot_tracking(self):
        product = SimpleNamespace(
            attribute_group_id=1,
            lot_tracked=False,
            expiry_tracked=False,
            minimum_life_on_receipt=None,
        )

        with patch.object(traceability, "_load_group_attribute_rules", return_value=[_rule("supplier_batch")]):
            with self.assertRaisesRegex(ValueError, "attribute group"):
                traceability.validate_product_traceability_configuration(MagicMock(), product)

    def test_normalize_custom_lot_attributes_enforces_required_fields_and_types(self):
        rules = [
            _rule("supplier_batch", required=True),
            _rule("manufacture_date", required=True, data_type="date"),
        ]

        with self.assertRaisesRegex(ValueError, "Missing required lot attributes"):
            traceability.normalize_custom_lot_attributes(
                rules,
                {"supplier_batch": "SUP-1"},
                require_required=True,
            )

        normalized = traceability.normalize_custom_lot_attributes(
            rules,
            {
                "supplier_batch": " SUP-1 ",
                "manufacture_date": "2026-04-05",
            },
            require_required=True,
        )

        self.assertEqual(
            normalized,
            {
                "supplier_batch": "SUP-1",
                "manufacture_date": "2026-04-05",
            },
        )

    def test_prepare_receipt_traceability_creates_new_lot(self):
        session = MagicMock()
        query = MagicMock()
        query.with_for_update.return_value = query
        query.filter.return_value = query
        query.populate_existing.return_value = query
        query.first.return_value = None
        session.query.return_value = query

        product = SimpleNamespace(
            id="PROD-1",
            attribute_group_id=1,
            lot_tracked=True,
            expiry_tracked=False,
            minimum_life_on_receipt=None,
        )
        rules = [_rule("supplier_batch")]

        with patch.object(traceability, "validate_product_traceability_configuration", return_value=rules):
            result = traceability.prepare_receipt_traceability(
                session,
                product,
                owner_id="OWNER-1",
                lot={
                    "lot_code": " LOT-1 ",
                    "attributes": {"supplier_batch": "SUP-1"},
                },
            )

        self.assertEqual(result["lot"].owner_id, "OWNER-1")
        self.assertEqual(result["lot"].product_id, "PROD-1")
        self.assertEqual(result["lot"].lot_code, "LOT-1")
        self.assertEqual(result["lot"].attributes, {"supplier_batch": "SUP-1"})
        session.add.assert_called_once()
        session.flush.assert_called_once()

    def test_update_inventory_traceability_updates_all_inventory_rows_for_lot_expiry(self):
        session = MagicMock()
        shared_rows = [
            SimpleNamespace(expiry_date=None),
            SimpleNamespace(expiry_date=None),
        ]
        query = MagicMock()
        query.with_for_update.return_value = query
        query.filter.return_value = query
        query.order_by.return_value = query
        query.populate_existing.return_value = query
        query.all.return_value = shared_rows
        session.query.return_value = query

        product = SimpleNamespace(
            attribute_group_id=None,
            lot_tracked=True,
            expiry_tracked=True,
            minimum_life_on_receipt=None,
        )
        inventory_row = SimpleNamespace(
            id=100,
            lot_id=501,
            product=product,
            lot=SimpleNamespace(attributes={}),
            expiry_date=None,
        )

        with patch.object(traceability, "lock_lots", return_value={501: inventory_row.lot}), patch.object(traceability, "validate_product_traceability_configuration", return_value=[]):
            traceability.update_inventory_traceability(
                session,
                inventory_row,
                expiry_date="2026-05-20",
            )

        self.assertEqual(shared_rows[0].expiry_date.isoformat(), "2026-05-20")
        self.assertEqual(shared_rows[1].expiry_date.isoformat(), "2026-05-20")


if __name__ == "__main__":
    unittest.main()
