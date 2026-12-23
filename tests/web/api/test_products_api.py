import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask, g
from flask_smorest import Api


WEB_ROOT = Path(__file__).resolve().parents[3] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))

import Web.api.products as products_module



def authenticated_integration():
    """These schema/domain tests run as an authorized integration."""
    g.api_key_name = "test-integration"
    g.audit_actor = {}
    return True

class FakeBarcodeQuery:
    def __init__(self, row):
        self.row = row
        self.filters = None

    def filter_by(self, **kwargs):
        self.filters = kwargs
        return self

    def all(self):
        return self.row if isinstance(self.row, list) else ([self.row] if self.row else [])


class FakeProductQuery:
    def __init__(self, product):
        self.product = product
        self.lookups = []

    def get(self, key):
        self.lookups.append(key)
        if self.product and key == self.product.id:
            return self.product
        return None


class FakeUOMQuery:
    def __init__(self, store):
        self.store = store

    def get(self, code):
        return self.store.get(code)


class FakeSession:
    def __init__(self, uom_store):
        self.uom_store = uom_store
        self.added = []
        self.committed = False
        self.rolled_back = False

    def add(self, obj):
        self.added.append(obj)
        if isinstance(obj, products_module.UOM):
            self.uom_store[obj.code] = obj

    def flush(self):
        return None

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True


class ProductsApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = Flask(__name__)
        app.config.update(
            TESTING=True,
            API_TITLE="Products API Test",
            API_VERSION="v1",
            OPENAPI_VERSION="3.0.2",
        )
        api = Api(app)
        api.register_blueprint(products_module.blp)
        cls.app_context = app.app_context()
        cls.app_context.push()
        cls.client = app.test_client()

    @classmethod
    def tearDownClass(cls):
        cls.app_context.pop()

    def test_collection_filter_resolves_scanned_code(self):
        product = SimpleNamespace(
            id="PROD-001",
            client_id="DEFAULT",
            description="Blue Widget",
            length=None,
            width=None,
            height=None,
            cube=None,
            weight=None,
            base_uom_code="EA",
            default_uom="EA",
            default_inbound_uom="EA",
            default_pick_uom="EA",
            lot_tracked=False,
            expiry_tracked=False,
            receipt_tracked=False,
            minimum_life_on_receipt=None,
            attribute_group_id=None,
        )
        barcode_query = FakeBarcodeQuery(SimpleNamespace(product_id="PROD-001"))
        product_query = FakeProductQuery(product)

        with patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration), patch.object(
            products_module.ProductBarcode, "query", barcode_query
        ), patch.object(products_module.Products, "query", product_query):
            response = self.client.get("/api/products?filter[code]=SCAN-123")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["data"][0]["id"], "PROD-001")
        self.assertEqual(barcode_query.filters, {"barcode": "SCAN-123", "active": True})
        self.assertEqual(product_query.lookups, ["PROD-001", "SCAN-123"])

    def test_code_returns_sku_and_all_distinct_active_barcode_matches(self):
        products = {
            key: SimpleNamespace(id=key, client_id="DEFAULT", description=key)
            for key in ("SKU", "OTHER")
        }
        barcode_query = FakeBarcodeQuery([
            SimpleNamespace(product_id="OTHER"),
            SimpleNamespace(product_id="OTHER"),
            SimpleNamespace(product_id="SKU"),
        ])
        with patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration), patch.object(
            products_module.ProductBarcode, "query", barcode_query
        ), patch.object(products_module.Products, "query", SimpleNamespace(get=products.get)):
            response = self.client.get("/api/products?filter[code]=SKU&page[size]=1&page[number]=2")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["meta"]["page"]["total"], 2)
        self.assertEqual([row["id"] for row in payload["data"]], ["SKU"])
        self.assertEqual(barcode_query.filters, {"barcode": "SKU", "active": True})

    def test_create_product_accepts_nested_uoms(self):
        uom_store = {}
        session = FakeSession(uom_store)
        payload = {
            "id": "PROD-001",
            "client_id": "DEFAULT",
            "description": "Blue Widget",
            "base_uom_code": "EA",
            "default_uom": "EA",
            "default_inbound_uom": "CASE",
            "default_pick_uom": "CASE",
            "receipt_tracked": True,
            "uoms": {
                "EA": {"conversion_factor": "1"},
                "CASE": {"name": "Case of 12", "conversion_factor": "12"},
            },
        }

        with patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration), patch.object(
            products_module.UOM, "query", FakeUOMQuery(uom_store)
        ), patch.object(products_module.db, "session", session), patch.object(
            products_module, "resolve_client", return_value=SimpleNamespace(id="DEFAULT")
        ), patch.object(products_module, "validate_traceability_settings", return_value=None):
            response = self.client.post("/api/products", json=payload)

        self.assertEqual(response.status_code, 201)
        body = response.get_json()["data"]
        self.assertEqual(body["id"], "PROD-001")
        self.assertEqual(body["default_inbound_uom"], "CASE")
        self.assertEqual(body["default_pick_uom"], "CASE")
        self.assertTrue(body["receipt_tracked"])
        self.assertTrue(session.committed)
        self.assertIn("EA", uom_store)
        self.assertIn("CASE", uom_store)

        mapping_codes = {
            obj.uom_code
            for obj in session.added
            if isinstance(obj, products_module.ProductUOM)
        }
        self.assertEqual(mapping_codes, {"EA", "CASE"})

    def test_create_product_rejects_default_uom_missing_from_nested_uoms(self):
        uom_store = {"EA": products_module.UOM(code="EA", name="Each", active=True)}
        session = FakeSession(uom_store)
        payload = {
            "id": "PROD-001",
            "client_id": "DEFAULT",
            "description": "Blue Widget",
            "base_uom_code": "EA",
            "default_uom": "EA",
            "default_inbound_uom": "CASE",
        }

        with patch("Web.api.auth_utils.validate_session_or_api_key", side_effect=authenticated_integration), patch.object(
            products_module.UOM, "query", FakeUOMQuery(uom_store)
        ), patch.object(products_module.db, "session", session), patch.object(
            products_module, "resolve_client", return_value=SimpleNamespace(id="DEFAULT")
        ), patch.object(products_module, "validate_traceability_settings", return_value=None):
            response = self.client.post("/api/products", json=payload)

        self.assertEqual(response.status_code, 422)
        self.assertEqual(
            response.get_json()["errors"]["default_inbound_uom"],
            "Product UOM 'CASE' must be present in uoms when creating a product",
        )


if __name__ == "__main__":
    unittest.main()
