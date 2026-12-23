# ruff: noqa: F401, F811 -- imported pytest fixtures
"""Pick endpoints with scanned serials (FULL), against the disposable ``swap_db`` schema.

Run with STOCK_POSTGRES_TESTS=1.
"""

import os

import pytest

from Web import models as m
from tests.web.engine.tasks.test_pick_inventory_swap_postgres import (
    _post_complete, allocation, client, header, pick, stock, swap_db,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("STOCK_POSTGRES_TESTS") != "1", reason="requires isolated PostgreSQL test schema",
)


def full_serial_line(session, row_id, serial):
    session.add(m.Inventory(id=row_id, product_id="SKU", owner_id="OWNER", quantity=1, location_id="SOURCE",
                            serial_number=serial))
    session.flush()
    return row_id


@pytest.fixture
def full_sku(swap_db):
    swap_db.get(m.Products, "SKU").serial_capture = "FULL"
    swap_db.commit()
    return swap_db


def test_api_pick_requires_and_accepts_scanned_serials(full_sku, client):
    full_serial_line(full_sku, 100, "S1")
    full_serial_line(full_sku, 101, "S2")
    detail_id, alloc_id = pick(full_sku, 100, 1)

    unscanned = _post_complete(client, detail_id, 1)
    assert unscanned.status_code == 422 and "scan the serial" in unscanned.json["message"]

    response = _post_complete(client, detail_id, 1, picked_serials=["s2"])
    assert response.status_code == 200, response.json
    data = response.json["data"]
    assert data["inventory_swap"]["swapped"] is True
    assert [(u["serial_number"], u["action"]) for u in data["serial_units"]] == [("S2", "swap")]
    assert data["task_detail"]["status"] == "COMPLETE"
    assert full_sku.get(m.Inventory, allocation(full_sku, alloc_id).inventory_id).serial_number == "S2"


def test_api_short_pick_and_batch_pass_serials(full_sku, client):
    stock(full_sku, 100, 3)
    detail_id, _ = pick(full_sku, 100, 3)
    short = _post_complete(client, detail_id, 1, reason_code="DAMAGE", picked_serial="N1")
    assert short.status_code == 200, short.json
    assert full_sku.query(m.Inventory).filter_by(serial_number="N1", location_id="DEST").count() == 1

    full_serial_line(full_sku, 200, "B1")
    full_serial_line(full_sku, 201, "B2")
    task = header(full_sku)
    first = pick(full_sku, 200, 1, task=task)
    second = pick(full_sku, 201, 1, orderline="OL2", task=task)
    body = {"task_detail_ids": [first[0], second[0]], "user_id": 19, "actual_qty": 2, "to_location_id": "DEST"}
    headers = {"X-Handset-Token": "picker-token"}
    assert client.post("/api/task-details/complete-batch", headers=headers, json=body).status_code == 422
    response = client.post("/api/task-details/complete-batch", headers=headers,
                           json={**body, "picked_serials": ["B2", "B1"]})
    assert response.status_code == 200, response.json
    assert {u["action"] for u in response.json["data"]["serial_units"]} == {"confirm"}


def test_api_pick_rejection_indexes_into_the_scanned_serials(full_sku, client):
    full_serial_line(full_sku, 100, "S1")
    full_serial_line(full_sku, 300, "FAR")
    full_sku.get(m.Inventory, 300).location_id = "DEST"
    full_sku.commit()
    stock(full_sku, 200, 2)
    detail_id, _ = pick(full_sku, 200, 2)
    response = _post_complete(client, detail_id, 2, picked_serials=["N1", " far"])
    assert response.status_code == 422, response.json
    (entry,) = response.json["errors"]["serial_numbers"]
    assert (entry["index"], entry["serial"]) == (1, " far")
    assert entry["message"] == response.json["message"]
