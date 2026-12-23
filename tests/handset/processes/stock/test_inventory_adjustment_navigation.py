import sys
import unittest
from pathlib import Path


HANDSET_SERVER_ROOT = Path(__file__).resolve().parents[4] / "Handset_Server"
if str(HANDSET_SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(HANDSET_SERVER_ROOT))

from Handset.Processes.Stock import inventory_adjustment


class InventoryAdjustmentNavigationTest(unittest.TestCase):
    def test_product_cancel_exits_when_no_prior_interactive_stage(self):
        self.assertIsNone(
            inventory_adjustment._product_cancel_stage(
                location_prompted=False,
                container_scope_prompted=False,
            )
        )

    def test_product_cancel_returns_to_container_scope_when_it_was_prompted(self):
        self.assertEqual(
            inventory_adjustment._product_cancel_stage(
                location_prompted=False,
                container_scope_prompted=True,
            ),
            "container_scope",
        )

    def test_traceability_cancel_skips_auto_owner_and_goes_to_product(self):
        self.assertEqual(
            inventory_adjustment._traceability_cancel_stage(owner_prompted=False),
            "product",
        )

    def test_quantity_cancel_returns_to_traceability_when_it_was_prompted(self):
        self.assertEqual(
            inventory_adjustment._quantity_cancel_stage(
                entry_mode_setting=inventory_adjustment.ENTRY_MODE_COUNT,
                traceability_prompted=True,
            ),
            "traceability",
        )

    def test_reconciliation_cancel_returns_to_quantity_when_reason_was_automatic(self):
        self.assertEqual(
            inventory_adjustment._reconciliation_cancel_stage(reason_prompted=False),
            "quantity",
        )

    def test_confirm_cancel_returns_to_quantity_when_prior_steps_were_automatic(self):
        self.assertEqual(
            inventory_adjustment._confirm_cancel_stage(
                reconciliation_prompted=False,
                reason_prompted=False,
            ),
            "quantity",
        )


if __name__ == "__main__":
    unittest.main()
