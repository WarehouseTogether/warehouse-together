import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from flask import Flask, g
from flask_smorest import Api


WEB_ROOT = Path(__file__).resolve().parents[3] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

import Web.api.inbound_shipments as inbound_shipments_module



def authenticated_integration():
    """These routing tests exercise domain behavior as an authorized integration."""
    g.api_key_name = "test-integration"
    g.audit_actor = {}
    return True

class _ChainQuery:
    def __init__(self, result=None):
        self._result = result

    def filter(self, *args, **kwargs):
        return self

    def filter_by(self, **kwargs):
        return self

    def with_for_update(self):
        return self

    def populate_existing(self):
        return self

    def first(self):
        return self._result


class InboundShipmentsApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = Flask(__name__)
        app.config.update(
            TESTING=True,
            API_TITLE="Inbound Shipments API Test",
            API_VERSION="v1",
            OPENAPI_VERSION="3.0.2",
        )
        api = Api(app)
        api.register_blueprint(inbound_shipments_module.blp)
        cls.app_context = app.app_context()
        cls.app_context.push()
        cls.client = app.test_client()

    @classmethod
    def tearDownClass(cls):
        cls.app_context.pop()

    def test_schema_coerces_blank_strings_to_none(self):
        schema = inbound_shipments_module.InboundShipmentScheduleUpdateSchema()
        loaded = schema.load(
            {
                "planned_start_at": "",
                "planned_end_at": "",
                "receiving_slot_id": "",
                "indicative_quantity": "",
                "type": "",
                "reference": "",
            }
        )
        self.assertIsNone(loaded["planned_start_at"])
        self.assertIsNone(loaded["planned_end_at"])
        self.assertIsNone(loaded["receiving_slot_id"])
        self.assertIsNone(loaded["indicative_quantity"])
        self.assertIsNone(loaded["type"])
        self.assertIsNone(loaded["reference"])

    def test_patch_updates_type_and_allows_overlap_without_slot(self):
        start = datetime(2026, 8, 15, 10, 0, tzinfo=timezone.utc)
        shipment = SimpleNamespace(
            id="SHIP-1",
            reference="REF-1",
            client_id="CLIENT-1",
            type="Delivery",
            status="OPEN",
            planned_start_at=start,
            planned_end_at=start + timedelta(hours=1),
            receiving_slot_id=None,
            indicative_quantity=2,
        )
        session = MagicMock()

        with patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration), patch.object(
            inbound_shipments_module.InboundShipments,
            "query",
            _ChainQuery(shipment),
        ), patch.object(inbound_shipments_module.db, "session", session):
            response = self.client.patch(
                "/api/inbound-shipments/SHIP-1",
                json={
                    "type": "Return",
                    "planned_start_at": start.isoformat(),
                    "planned_end_at": (start + timedelta(hours=2)).isoformat(),
                    "receiving_slot_id": "",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(shipment.type, "Return")
        self.assertIsNone(shipment.receiving_slot_id)
        session.commit.assert_called_once()

    def test_patch_rejects_overlapping_slot_booking(self):
        start = datetime(2026, 8, 15, 10, 0, tzinfo=timezone.utc)
        end = start + timedelta(hours=1)
        shipment = SimpleNamespace(
            id="SHIP-1",
            reference="REF-1",
            client_id="CLIENT-1",
            type="Delivery",
            status="OPEN",
            planned_start_at=start,
            planned_end_at=end,
            receiving_slot_id="DOOR-1",
            indicative_quantity=None,
        )
        conflict = SimpleNamespace(id="SHIP-2", reference="REF-2")
        shipment_query = MagicMock()
        shipment_query.filter_by.return_value.with_for_update.return_value.populate_existing.return_value.first.return_value = shipment
        shipment_query.filter.return_value = shipment_query
        shipment_query.first.return_value = conflict

        with patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration), patch.object(
            inbound_shipments_module.InboundShipments,
            "query",
            shipment_query,
        ), patch.object(inbound_shipments_module.db, "session", MagicMock()), patch.object(
            inbound_shipments_module, "validate_booking", side_effect=inbound_shipments_module.ReceivingSlotConflict("Receiving slot is already booked by REF-2")
        ):
            response = self.client.patch(
                "/api/inbound-shipments/SHIP-1",
                json={
                    "planned_start_at": start.isoformat(),
                    "planned_end_at": end.isoformat(),
                    "receiving_slot_id": "DOOR-1",
                },
            )

        self.assertEqual(response.status_code, 409)
        self.assertIn("already booked by REF-2", response.get_json()["message"])


if __name__ == "__main__":
    unittest.main()
