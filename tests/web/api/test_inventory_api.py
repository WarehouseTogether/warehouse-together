import sys
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask, g
from flask_smorest import Api


WEB_ROOT = Path(__file__).resolve().parents[3] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

import Web.api.inventory as inventory_module



def authenticated_integration():
    """These routing tests exercise domain behavior as an authorized integration."""
    g.api_key_name = "test-integration"
    g.audit_actor = {}
    return True

class InventoryAdjustApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = Flask(__name__)
        app.config.update(
            TESTING=True,
            API_TITLE="Inventory API Test",
            API_VERSION="v1",
            OPENAPI_VERSION="3.0.2",
        )
        api = Api(app)
        api.register_blueprint(inventory_module.blp)
        cls.app_context = app.app_context()
        cls.app_context.push()
        cls.client = app.test_client()

    @classmethod
    def tearDownClass(cls):
        cls.app_context.pop()

    def test_adjust_endpoint_returns_loaded_rows(self):
        payload = {
            "product_id": "PROD-001",
            "location_id": "A-01-01",
            "owner_id": "OWNER-1",
            "quantity_change": 5,
            "expected_quantity": 3,
            "reason_code": "COUNT_GAIN",
            "reason_code_type": "CUSTOM_ADJUSTMENT_INCREASE",
            "reconciliation_mode": "SUSPEND",
        }
        source_row = SimpleNamespace(
            id=11,
            product_id="PROD-001",
            owner_id="OWNER-1",
            location_id="SUSP-01",
            container_id=None,
            receipt_id="REC-001",
            lot_id=501,
            lot=SimpleNamespace(lot_code="LOT-001", attributes={"supplier_batch": "SUP-1"}),
            expiry_date=date(2026, 5, 20),
            quantity=3,
            allocated_quantity=0,
            unallocated_quantity=3,
            last_moved=None,
            creation_date=None,
            product=None,
            location=None,
            container=None,
            receipt=None,
            allocations=[],
        )
        destination_row = SimpleNamespace(
            id=22,
            product_id="PROD-001",
            owner_id="OWNER-1",
            location_id="A-01-01",
            container_id=None,
            receipt_id="REC-001",
            lot_id=501,
            lot=SimpleNamespace(lot_code="LOT-001", attributes={"supplier_batch": "SUP-1"}),
            expiry_date=date(2026, 5, 20),
            quantity=5,
            allocated_quantity=0,
            unallocated_quantity=5,
            last_moved=None,
            creation_date=None,
            product=None,
            location=None,
            container=None,
            receipt=None,
            allocations=[],
        )

        with patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration), patch.object(
            inventory_module,
            "adjust_inventory",
            return_value={
                "operation_type": "RECONCILIATION_ADJUSTMENT",
                "reconciliation_mode": "SUSPEND",
                "selection_mode": "STRICT",
                "quantity_change": 5,
                "moved_quantity": 3,
                "adjusted_quantity": 2,
                "source_location_id": "SUSP-01",
                "destination_location_id": "A-01-01",
                "source_inventory_ids": [11],
                "destination_inventory_ids": [22],
                "requeued_orderline_ids": ["OL-1"],
            },
        ) as adjust_mock, patch.object(
            inventory_module,
            "_load_inventory_rows_by_ids",
            side_effect=[[source_row], [destination_row]],
        ), patch.object(inventory_module, "reallocate_orderlines") as reallocate_mock:
            response = self.client.post("/api/inventory/adjust", json=payload)

        self.assertEqual(response.status_code, 200)
        body = response.get_json()["data"]
        self.assertEqual(body["operation_type"], "RECONCILIATION_ADJUSTMENT")
        self.assertEqual(body["reconciliation_mode"], "SUSPEND")
        self.assertEqual(body["source_rows"][0]["id"], 11)
        self.assertEqual(body["destination_rows"][0]["id"], 22)
        self.assertEqual(body["destination_rows"][0]["lot_code"], "LOT-001")
        adjust_mock.assert_called_once_with(
            product_id="PROD-001",
            location_id="A-01-01",
            owner_id="OWNER-1",
            quantity_change=5,
            expected_quantity=3,
            reason_code="COUNT_GAIN",
            reason_code_type="CUSTOM_ADJUSTMENT_INCREASE",
            reconciliation_mode="SUSPEND",
            selection_mode="STRICT",
            change_source="api.inventory.adjust",
        )
        # Only the lines this adjustment took stock from, after it committed.
        reallocate_mock.assert_called_once_with(["OL-1"])

    def test_inventory_api_has_no_suspense_specific_routes(self):
        routes = {str(rule) for rule in self.client.application.url_map.iter_rules()}
        self.assertNotIn("/api/inventory/suspense/accept", routes)
        self.assertNotIn("/api/inventory/suspense/accept-all", routes)


if __name__ == "__main__":
    unittest.main()
