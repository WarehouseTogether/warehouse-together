from types import SimpleNamespace
from unittest.mock import Mock

from flask import Flask, g
from flask_smorest import Api
import pytest

from Web.api import auth_utils
from Web.api import receipts as module


@pytest.fixture
def client(monkeypatch):
    app = Flask(__name__)
    app.config.update(TESTING=True, API_TITLE="Receipts", API_VERSION="v1", OPENAPI_VERSION="3.0.2")
    Api(app).register_blueprint(module.blp)

    def authenticate():
        g.audit_actor = {"user_id": 42}

    monkeypatch.setattr(auth_utils, "validate_session_or_api_key", authenticate)
    monkeypatch.setattr(auth_utils, "db", SimpleNamespace(session=SimpleNamespace(
        get=lambda model, user_id: SimpleNamespace(active=True, roles=[SimpleNamespace(name="receiver")])
    )))
    return app.test_client()


def test_receipt_requires_request_id_before_stock_changes(client, monkeypatch):
    receive = Mock()
    monkeypatch.setattr(module, "receive", receive)
    response = client.post("/api/receipts", json={"product_id": "SKU", "quantity": 2, "location": "INB"})
    assert response.status_code == 422
    receive.assert_not_called()


@pytest.mark.parametrize("asn", [False, True])
def test_receiving_defers_commit_until_response_is_recorded(client, monkeypatch, asn):
    service = Mock(return_value=[SimpleNamespace(id="receipt-1")] if asn else SimpleNamespace(id="receipt-1"))
    monkeypatch.setattr(module, "receive_asn_container" if asn else "receive", service)
    monkeypatch.setattr(module, "db", SimpleNamespace(session=object()))

    def record(session, actor, key, payload, operation):
        assert actor == "user:42"
        assert key == "submission-1"
        return operation()

    monkeypatch.setattr(module, "record_receipt_request", record)
    payload = (
        {"location": "INB", "receipt_type": "ASN", "container": "LPN"}
        if asn
        else {
            "product_id": "SKU",
            "quantity": 2,
            "location": "INB",
        }
    )
    response = client.post("/api/receipts", json=payload, headers={"Idempotency-Key": "submission-1"})
    assert response.status_code == 201
    assert response.json["data"][0]["id"] == "receipt-1"
    assert service.call_args.kwargs["commit"] is False


def test_receipt_schema_includes_the_product():
    from types import SimpleNamespace

    from Web.api.schemas import ReceiptSchema

    receipt = SimpleNamespace(id="REC-1", product_id="SKU-1", owner_id="OWNER", inbound_order_line_id="POL-1", quantity=3)
    dumped = ReceiptSchema(only=("id", "product_id", "owner_id", "purchase_order_line_id", "quantity")).dump(receipt)

    assert dumped["product_id"] == "SKU-1"
    assert dumped["purchase_order_line_id"] == "POL-1"
