"""Stock/document UAT regressions in disposable schemas; never use business tables.

Run with STOCK_POSTGRES_TESTS=1; optionally set STOCK_POSTGRES_TEST_URL.
"""
import os
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from datetime import date
from threading import Event
from uuid import uuid4

import pytest
from flask import Flask
from flask_smorest import Api
from sqlalchemy import create_engine, event, func, text
from sqlalchemy.orm import scoped_session, sessionmaker
from sqlalchemy.schema import CreateSchema, CreateTable, DropSchema

from Web.database import db
from Web.engine.inventory import service as inventory
from Web.engine.receiving import service as receiving
from Web.engine.shipping import service as shipping
from Web.models import single_owner_constraint_sql
from Web.models import (
    ConditionCode, Allocations,
    AllocationQueue, Clients, Containers, GlobalSettings, InboundOrders, InboundOrderLines, InboundShipments, InboundShipmentLine,
    Inventory, InventoryLots, Locations, LocationLocks, LocationTypes, Orders, Orderlines, OrderlineQuantityAdjustments,
    OutboundShipments, OutboundShipmentLines, Owners, Products, Receipts, TaskDetail, TaskHeader, WaveOrderlines, utc_now,
)

pytestmark = pytest.mark.skipif(os.environ.get("STOCK_POSTGRES_TESTS") != "1", reason="requires isolated PostgreSQL test schema")


@pytest.fixture
def stock_db(monkeypatch):
    from Web.config import SQLALCHEMY_DATABASE_URI
    from Web.engine.inspection import service as inspection

    schema = "stock_uat_test_" + uuid4().hex
    engine = create_engine(os.environ.get("STOCK_POSTGRES_TEST_URL", SQLALCHEMY_DATABASE_URI))
    bind = engine.execution_options(schema_translate_map={"wms": schema, "engine": schema})
    # Inventory split IDs use a raw nextval query as well as mapped statements.
    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def isolate_raw_sql(_conn, _cursor, statement, parameters, _context, _many):
        return statement.replace("wms.", schema + ".").replace("engine.", schema + "."), parameters

    sessions = None
    created = False
    try:
        with bind.begin() as connection:
            connection.execute(CreateSchema(schema))
            for model in (ConditionCode, Allocations, AllocationQueue, Clients, Containers, GlobalSettings, InboundOrders, InboundOrderLines, InboundShipments, InboundShipmentLine,
                          Inventory, InventoryLots, Locations, LocationLocks, LocationTypes, Orders, Orderlines,
                          OrderlineQuantityAdjustments,
                          OutboundShipments, OutboundShipmentLines, Owners, Products, Receipts, TaskDetail, TaskHeader, WaveOrderlines):
                connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
            # As in production: one owner per product per location, enforced by the database.
            connection.execute(text(single_owner_constraint_sql(schema)))
        created = True
        sessions = scoped_session(sessionmaker(bind=bind))
        monkeypatch.setattr(db, "session", sessions)
        monkeypatch.setattr(inspection, "start", lambda *_args, **_kwargs: {"inspection_required": False})
        monkeypatch.setattr(shipping, "recompute_for_orderlines", lambda *_args: None)
        sessions.add_all([
            ConditionCode(code="GOOD", description="Good stock", allocatable=True),
            ConditionCode(code="DAMAGED", description="Damaged stock", allocatable=False),
            Clients(id="CLIENT", name="Client"), Clients(id="FOREIGN", name="Other client"),
            Owners(id="OWNER", name="Owner", client_id="CLIENT"),
            Owners(id="OWNER-B", name="Owner B", client_id="CLIENT"),
            Owners(id="FOREIGN", name="Other", client_id="FOREIGN"),
            Products(id="SKU", client_id="CLIENT", expiry_tracked=True),
            Products(id="OTHER", client_id="CLIENT"), Products(id="FOREIGN", client_id="FOREIGN"),
            LocationTypes(id="BIN", ship_from=True),
            Locations(id="SOURCE", location_type_id="BIN"), Locations(id="DEST", location_type_id="BIN"),
            Containers(id="TOTE"),
            Inventory(product_id="SKU", owner_id="OWNER", quantity=10, location_id="SOURCE", container_id="TOTE",
                      expiry_date=date(2027, 1, 1)),
            InboundOrders(id="PO", owner_id="OWNER", status="OPEN"),
            InboundOrderLines(id="POL", inbound_order_id="PO", product_id="SKU", expected_quantity=10, status="OPEN"),
            Orders(id="ORDER", client_id="CLIENT", status="OPEN"),
            Orderlines(id="OL", order_id="ORDER", product_id="SKU", owner_id="OWNER", ordered_quantity=10, fulfilment_quantity=10),
            OutboundShipments(id="SHIP", reference="SHIP", status="OPEN"),
        ])
        sessions.commit()
        yield sessions
    finally:
        if sessions is not None:
            sessions.remove()
        if created:
            with engine.begin() as connection:
                connection.execute(DropSchema(schema, cascade=True))
        engine.dispose()


@pytest.fixture
def api_client(stock_db, monkeypatch):
    from Web.api import auth_utils, inbound_orders
    app = Flask(__name__)
    app.config.update(TESTING=True, API_TITLE="UAT", API_VERSION="v1", OPENAPI_VERSION="3.0.2")
    api = Api(app)
    api.register_blueprint(inbound_orders.blp)
    def authenticated_integration():
        from flask import g
        g.api_key_name = "stock-test-integration"
        g.audit_actor = {}
        return True
    monkeypatch.setattr(auth_utils, "validate_session_or_api_key", authenticated_integration)
    app.teardown_request(lambda _exc: stock_db.remove())
    return app.test_client()


def add_receipt(session):
    receiving.receive("SKU", 2, "SOURCE", purchase_order_line_id="POL", expiry_date="2027-01-01")


def queue_row(session, orderline_id, product_id=None, owner_id=None, *, wave_assignment_id=None,
              allocation_type="PICK", to_location_id=None):
    """A closed queue row for allocations seeded directly (ck_allocations_queue_link)."""
    from Web.models import QueueStatus
    line = session.get(Orderlines, orderline_id) if orderline_id else None
    row = AllocationQueue(orderline_id=orderline_id, product_id=product_id or (line.product_id if line else "SKU"),
                          owner_id=owner_id or (line.owner_id if line else "OWNER"), requested_quantity=0,
                          allocation_type=allocation_type, status=QueueStatus.COMPLETED,
                          wave_assignment_id=wave_assignment_id, to_location_id=to_location_id)
    session.add(row); session.flush()
    return row.id


def reserve(session, quantity=4):
    row = session.query(Inventory).filter_by(container_id="TOTE").one()
    allocation = Allocations(inventory_id=row.id, orderline_id="OL", quantity=quantity, status="ALLOCATED",
                             allocation_queue_id=queue_row(session, "OL", row.product_id, row.owner_id))
    session.add(allocation)
    session.commit()
    return row.id


@pytest.mark.parametrize("separate_layer", [False, True])
def test_bin_move_cannot_split_allocated_container(stock_db, separate_layer):
    row_id = reserve(stock_db, 4)
    if separate_layer:
        stock_db.get(Inventory, row_id).quantity = 4
        stock_db.add(Inventory(product_id="SKU", owner_id="OWNER", quantity=6, location_id="SOURCE", container_id="TOTE"))
        stock_db.commit()
    with pytest.raises(ValueError, match="split container"):
        inventory.move_bin("SOURCE", "DEST")
    rows = stock_db.query(Inventory).all()
    assert {row.location_id for row in rows} == {"SOURCE"}
    assert sum(row.quantity for row in rows) == 10
    assert stock_db.query(Allocations).one().quantity == 4


def test_bin_move_checks_allocated_descendant(stock_db):
    row_id = reserve(stock_db, 4)
    stock_db.add(Containers(id="CHILD", parent_container_id="TOTE"))
    stock_db.flush()
    stock_db.get(Inventory, row_id).quantity = 4
    stock_db.get(Inventory, row_id).container_id = "CHILD"
    stock_db.add(Inventory(product_id="SKU", owner_id="OWNER", quantity=6, location_id="SOURCE", container_id="TOTE"))
    stock_db.commit()
    with pytest.raises(ValueError, match="split container"):
        inventory.move_bin("SOURCE", "DEST")
    assert {row.location_id for row in stock_db.query(Inventory)} == {"SOURCE"}


def test_bin_move_allows_whole_free_container(stock_db):
    result = inventory.move_bin("SOURCE", "DEST")
    assert result["moved_quantity"] == 10
    assert stock_db.query(Inventory).one().container_id == "TOTE"
    assert stock_db.query(Inventory).one().location_id == "DEST"


def test_exploding_destination_can_extract_free_stock(stock_db):
    reserve(stock_db, 4)
    stock_db.add(LocationTypes(id="EXPLODE", explode_container=True))
    stock_db.get(Locations, "DEST").location_type_id = "EXPLODE"
    stock_db.commit()
    assert inventory.move_bin("SOURCE", "DEST")["moved_quantity"] == 6
    rows = stock_db.query(Inventory).order_by(Inventory.quantity).all()
    assert [(row.quantity, row.location_id, row.container_id) for row in rows] == [(4, "SOURCE", "TOTE"), (6, "DEST", None)]


def test_traceability_edit_locks_inventory_with_nullable_lot_join(stock_db):
    row = stock_db.query(Inventory).one()
    result = inventory.update_inventory_traceability(row.id, expiry_date="2027-06-01")
    assert result["expiry_date"] == date(2027, 6, 1)
    assert stock_db.get(Inventory, row.id).expiry_date == date(2027, 6, 1)
    with pytest.raises(ValueError, match="cannot be blank"):
        inventory.update_inventory_traceability(row.id, expiry_date=None)
    assert stock_db.get(Inventory, row.id).expiry_date == date(2027, 6, 1)


@pytest.mark.parametrize("cancel_at_registration", [True, False])
@pytest.mark.parametrize("cancel_with_timestamp", [True, False])
def test_cancelled_order_cannot_register_or_dispatch(stock_db, cancel_at_registration, cancel_with_timestamp):
    reserve(stock_db, 10)
    if not cancel_at_registration:
        assert shipping.add_lines_from_containers("SHIP", container_ids=["TOTE"])["created_lines"] == 1
    order = stock_db.get(Orders, "ORDER")
    if cancel_with_timestamp:
        order.cancelled_at = utc_now()
    else:
        order.status = "CANCELLED"
    stock_db.commit()
    with pytest.raises(ValueError, match="Cancelled order"):
        if cancel_at_registration:
            shipping.add_lines_from_containers("SHIP", container_ids=["TOTE"])
        else:
            shipping.ship_outbound_shipment("SHIP")
    stock_db.rollback()
    assert stock_db.query(Inventory).one().quantity == 10
    assert stock_db.get(OutboundShipments, "SHIP").status == "OPEN"
    assert stock_db.query(OutboundShipmentLines).filter_by(status="SHIPPED").count() == 0
    assert stock_db.query(Allocations).count() == 1


def test_active_order_registers_and_dispatches(stock_db):
    reserve(stock_db, 10)
    shipping.add_lines_from_containers("SHIP", container_ids=["TOTE"])
    assert shipping.ship_outbound_shipment("SHIP")["shipped_quantity"] == 10
    assert stock_db.query(Inventory).count() == 0
    assert stock_db.query(OutboundShipmentLines).one().status == "SHIPPED"


@pytest.mark.parametrize("route", ["inbound-orders"])
def test_nested_order_creation_is_atomic_and_returns_lines(stock_db, api_client, route):
    response = api_client.post(f"/api/{route}", json={
        "id": "NESTED", "owner_id": "OWNER", "status": "OPEN",
        "lines": [{"id": "NESTED-L", "product_id": "SKU", "expected_quantity": 3}],
    })
    assert response.status_code == 201, response.get_json()
    assert response.get_json()["data"]["lines"][0]["expected_quantity"] == 3
    assert stock_db.get(InboundOrderLines, "NESTED-L").inbound_order_id == "NESTED"
    invalid = api_client.post(f"/api/{route}", json={
        "id": "INVALID", "owner_id": "OWNER", "lines": [
            {"id": "FIRST", "product_id": "SKU", "expected_quantity": 3},
            {"id": "SECOND", "product_id": "FOREIGN", "expected_quantity": 3},
        ],
    })
    assert invalid.status_code == 422
    assert stock_db.get(InboundOrders, "INVALID") is None
    assert stock_db.get(InboundOrderLines, "FIRST") is None


@pytest.mark.parametrize("route", ["inbound-orders"])
@pytest.mark.parametrize("quantity", [-1, 0])
def test_line_api_rejects_nonpositive_quantities(stock_db, api_client, route, quantity):
    response = api_client.post(f"/api/{route}/PO/lines", json={"id": "BAD", "product_id": "SKU", "expected_quantity": quantity})
    assert response.status_code == 422
    assert stock_db.get(InboundOrderLines, "BAD") is None


@pytest.mark.parametrize("route", ["inbound-orders"])
@pytest.mark.parametrize("status", ["CLOSED", "CANCELLED", "RECEIVED"])
def test_terminal_parent_rejects_new_line_api(stock_db, api_client, route, status):
    stock_db.get(InboundOrders, "PO").status = status
    stock_db.commit()
    response = api_client.post(f"/api/{route}/PO/lines", json={"id": "BAD", "product_id": "SKU", "expected_quantity": 1})
    assert response.status_code == 422
    assert stock_db.get(InboundOrderLines, "BAD") is None


@pytest.mark.parametrize("route", ["inbound-orders"])
def test_closed_header_creation_stamps_closure_date(stock_db, api_client, route):
    response = api_client.post(f"/api/{route}", json={"id": "CLOSED", "owner_id": "OWNER", "status": "CLOSED"})
    assert response.status_code == 201, response.get_json()
    assert stock_db.get(InboundOrders, "CLOSED").closure_date is not None


@pytest.mark.parametrize("route", ["inbound-orders"])
def test_received_identity_is_frozen_but_expected_quantity_can_be_reduced(stock_db, api_client, route):
    add_receipt(stock_db)
    assert api_client.patch(f"/api/{route}/PO", json={"owner_id": "OWNER-B"}).status_code == 422
    assert stock_db.get(InboundOrders, "PO").owner_id == "OWNER"
    assert api_client.patch(f"/api/{route}/PO/lines/POL", json={"product_id": "OTHER"}).status_code == 422
    assert stock_db.get(InboundOrderLines, "POL").product_id == "SKU"
    response = api_client.patch(f"/api/{route}/PO/lines/POL", json={"expected_quantity": 1})
    assert response.status_code == 200, response.get_json()
    assert stock_db.get(InboundOrderLines, "POL").expected_quantity == 1
    receipt = stock_db.query(Receipts).one()
    assert (receipt.product_id, receipt.owner_id, receipt.quantity) == ("SKU", "OWNER", 2)


def test_owner_change_waits_for_concurrent_receipt_then_rejects(stock_db, api_client):
    receiving.receive("SKU", 2, "SOURCE", purchase_order_line_id="POL", expiry_date="2027-01-01", commit=False)
    started = Event()

    def change_owner():
        stock_db.execute(text("SET LOCAL lock_timeout = '5s'"))
        started.set()
        try:
            return api_client.patch("/api/inbound-orders/PO", json={"owner_id": "OWNER-B"}).status_code
        finally:
            stock_db.remove()

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(change_owner)
        assert started.wait(timeout=5)
        with pytest.raises(TimeoutError):
            future.result(timeout=0.2)
        stock_db.commit()
        assert future.result(timeout=5) == 422
    assert stock_db.get(InboundOrders, "PO").owner_id == "OWNER"
    assert stock_db.query(Receipts).one().owner_id == "OWNER"


@pytest.mark.parametrize("dispatch", [False, True])
def test_shipping_refreshes_cancelled_order_after_lock_wait(stock_db, dispatch):
    reserve(stock_db, 10)
    if dispatch:
        shipping.add_lines_from_containers("SHIP", container_ids=["TOTE"])
    order = stock_db.get(Orders, "ORDER")
    order.cancelled_at = utc_now()
    stock_db.flush()
    started = Event()

    def ship():
        try:
            stock_db.execute(text("SET LOCAL lock_timeout = '5s'"))
            stale_order = stock_db.get(Orders, "ORDER")
            assert stale_order.cancelled_at is None
            started.set()
            if dispatch:
                return shipping.ship_outbound_shipment("SHIP")
            return shipping.add_lines_from_containers("SHIP", container_ids=["TOTE"])
        finally:
            stock_db.remove()

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(ship)
        assert started.wait(timeout=5)
        with pytest.raises(TimeoutError):
            future.result(timeout=0.2)
        stock_db.commit()
        with pytest.raises(ValueError, match="Cancelled order"):
            future.result(timeout=5)
    assert stock_db.query(Inventory).one().quantity == 10
    assert stock_db.get(OutboundShipments, "SHIP").status == "OPEN"


@pytest.mark.parametrize("route", ["inbound-orders"])
def test_nested_creation_duplicate_existing_line_rolls_back_header(stock_db, api_client, route):
    response = api_client.post(f"/api/{route}", json={
        "id": "DUPLICATE", "owner_id": "OWNER", "lines": [
            {"id": "FRESH", "product_id": "SKU", "expected_quantity": 3},
            {"id": "POL", "product_id": "SKU", "expected_quantity": 3},
        ],
    })
    assert response.status_code == 422
    assert stock_db.get(InboundOrders, "DUPLICATE") is None
    assert stock_db.get(InboundOrderLines, "FRESH") is None


def test_free_loose_stock_moves_while_fully_allocated_tote_stays(stock_db):
    reserve(stock_db, 10)
    stock_db.add(Inventory(product_id="SKU", owner_id="OWNER", quantity=3, location_id="SOURCE"))
    stock_db.commit()
    assert inventory.move_bin("SOURCE", "DEST")["moved_quantity"] == 3
    assert stock_db.query(Inventory).filter_by(container_id="TOTE").one().location_id == "SOURCE"
    assert stock_db.query(Inventory).filter_by(container_id=None).one().location_id == "DEST"
