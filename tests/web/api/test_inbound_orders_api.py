import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import PropertyMock, patch

from flask import Flask, g
from flask_smorest import Api


WEB_ROOT = Path(__file__).resolve().parents[3] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

import Web.api.inbound_orders as inbound_orders_module
from Web.models import InboundOrders, Products



def authenticated_integration():
    """These routing tests exercise domain behavior as an authorized integration."""
    g.api_key_name = "test-integration"
    g.audit_actor = {}
    return True

class FakeSession:
    def __init__(self):
        self.added = []
        self.committed = False

    def add(self, obj):
        self.added.append(obj)

    def commit(self):
        self.committed = True


class FakeQueryResult:
    def __init__(self, row):
        self.row = row

    def first(self):
        return self.row

    def with_for_update(self):
        return self

    def populate_existing(self):
        return self


class FakeFilterableQuery:
    def __init__(self, row):
        self.row = row
        self.filter_kwargs = None

    def filter_by(self, **kwargs):
        self.filter_kwargs = kwargs
        return FakeQueryResult(self.row)


class FakeProductQuery:
    def __init__(self, product):
        self.product = product

    def get(self, key):
        if self.product and key == self.product.id:
            return self.product
        return None


class InboundOrdersApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = Flask(__name__)
        app.config.update(
            TESTING=True,
            API_TITLE="Inbound Orders API Test",
            API_VERSION="v1",
            OPENAPI_VERSION="3.0.2",
        )
        api = Api(app)
        api.register_blueprint(inbound_orders_module.blp)
        cls.app_context = app.app_context()
        cls.app_context.push()
        cls.client = app.test_client()

    @classmethod
    def tearDownClass(cls):
        cls.app_context.pop()

    def test_create_inbound_order_accepts_type(self):
        session = FakeSession()
        payload = {
            "id": "TO-001",
            "owner_id": "OWNER-1",
            "type": "transfer_order",
            "status": "OPEN",
        }

        with patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration), patch.object(
            inbound_orders_module.db, "session", session
        ), patch.object(
            inbound_orders_module,
            "_resolve_inbound_order_scope",
            return_value=(
                SimpleNamespace(id="CLIENT-1"),
                SimpleNamespace(id="OWNER-1", client_id="CLIENT-1"),
            ),
        ):
            response = self.client.post("/api/inbound-orders", json=payload)

        self.assertEqual(response.status_code, 201)
        body = response.get_json()["data"]
        self.assertEqual(body["id"], "TO-001")
        self.assertEqual(body["type"], "TRANSFER_ORDER")
        self.assertTrue(session.committed)
        self.assertEqual(session.added[0].type, "TRANSFER_ORDER")

    def test_add_line_uses_inbound_order_owner_scope(self):
        session = FakeSession()
        inbound_order = SimpleNamespace(id="TO-001", owner_id="OWNER-1", type="TRANSFER_ORDER")
        product = SimpleNamespace(id="PROD-1", client_id="CLIENT-1")
        payload = {
            "id": "IOL-001",
            "product_id": "PROD-1",
            "expected_quantity": 5,
            "owner_id": "OWNER-1",
        }

        with patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration), patch.object(
            InboundOrders,
            "query",
            new_callable=PropertyMock,
            return_value=FakeFilterableQuery(inbound_order),
        ), patch.object(
            Products,
            "query",
            new_callable=PropertyMock,
            return_value=FakeProductQuery(product),
        ), patch.object(
            inbound_orders_module,
            "_resolve_inbound_order_scope_from_record",
            return_value=(
                SimpleNamespace(id="CLIENT-1"),
                SimpleNamespace(id="OWNER-1", client_id="CLIENT-1"),
            ),
        ), patch.object(
            inbound_orders_module.db, "session", session
        ):
            response = self.client.post("/api/inbound-orders/TO-001/lines", json=payload)

        self.assertEqual(response.status_code, 201)
        body = response.get_json()["data"]
        self.assertEqual(body["id"], "IOL-001")
        self.assertEqual(body["inbound_order_id"], "TO-001")
        self.assertTrue(session.committed)
        self.assertEqual(session.added[0].inbound_order_id, "TO-001")


if __name__ == "__main__":
    unittest.main()
