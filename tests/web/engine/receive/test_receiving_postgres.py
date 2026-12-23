"""Receipt limits and cancellation against disposable PostgreSQL schemas.

Run with RECEIVING_POSTGRES_TESTS=1. Business tables and sequences are untouched.
"""
import os
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from threading import Event
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, func, text
from sqlalchemy.orm import scoped_session, sessionmaker
from sqlalchemy.schema import CreateSchema, CreateTable, DropSchema

from Web.database import db
from Web.engine.receiving import service
from Web.models import (
    ConditionCode, Clients, InboundOrders, InboundOrderLines, InboundShipments, InboundShipmentLine,
    Inventory, Locations, LocationLocks, LocationTypes, Owners, Products, Receipts,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("RECEIVING_POSTGRES_TESTS") != "1",
    reason="requires PostgreSQL and permission to create an isolated test schema",
)


@pytest.fixture
def receiving_db(monkeypatch):
    from Web.config import SQLALCHEMY_DATABASE_URI
    from Web.engine.inspection import service as inspection

    schema = "receiving_test_" + uuid4().hex
    engine = create_engine(os.environ.get("RECEIVING_POSTGRES_TEST_URL", SQLALCHEMY_DATABASE_URI))
    bind = engine.execution_options(schema_translate_map={"wms": schema, "engine": schema})
    sessions = None
    created = False
    try:
        with bind.begin() as connection:
            connection.execute(CreateSchema(schema))
            for model in (ConditionCode, Clients, Owners, Products, Locations, LocationTypes, LocationLocks,
                          InboundOrders, InboundOrderLines, InboundShipments,
                          InboundShipmentLine, Receipts, Inventory):
                connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
        created = True
        sessions = scoped_session(sessionmaker(bind=bind))
        monkeypatch.setattr(db, "session", sessions)
        # Inspection profiles are independent of receipt capacity and document status.
        monkeypatch.setattr(inspection, "start", lambda *_args, **_kwargs: {"inspection_required": False})
        sessions.add_all([
            ConditionCode(code="GOOD", description="Good stock", allocatable=True),
            ConditionCode(code="DAMAGED", description="Damaged stock", allocatable=False),
            Clients(id="CLIENT", name="Client"),
            Owners(id="OWNER", name="Owner", client_id="CLIENT"),
            Products(id="SKU", client_id="CLIENT"),
            LocationTypes(id="RECV"), Locations(id="RECV", location_type_id="RECV"),
            InboundOrders(id="PO", owner_id="OWNER", type="PURCHASE_ORDER", status="OPEN"),
            InboundOrderLines(id="POL", inbound_order_id="PO", product_id="SKU", expected_quantity=10, status="OPEN"),
            InboundShipments(id="SHIP", client_id="CLIENT", status="OPEN", type="Delivery"),
            InboundShipmentLine(id="SL", inbound_shipment_id="SHIP", product_id="SKU", owner_id="OWNER",
                                expected_quantity=10, inbound_order_line_id="POL", status="OPEN"),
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


def receive_delivery(quantity, **kwargs):
    return service.receive("SKU", quantity, "RECV", shipment_line_id="SL", receipt_type="SHIPMENT", **kwargs)


def assert_totals(session, expected):
    assert session.query(func.coalesce(func.sum(Receipts.quantity), 0)).scalar() == expected
    assert session.query(func.coalesce(func.sum(Inventory.quantity), 0)).scalar() == expected


@pytest.mark.parametrize("receipt_type", ["SHIPMENT", "ASN"])
def test_delivery_only_input_enforces_linked_order_remaining_capacity(receiving_db, receipt_type):
    session = receiving_db
    service.receive("SKU", 4, "RECV", purchase_order_line_id="POL", receipt_type="PO")
    with pytest.raises(ValueError, match="exceed inbound order quantity"):
        service.receive("SKU", 7, "RECV", shipment_line_id="SL", receipt_type=receipt_type)
    session.rollback()
    assert_totals(session, 4)
    assert session.get(InboundShipmentLine, "SL").status == "OPEN"
    receipt = service.receive("SKU", 6, "RECV", shipment_line_id="SL", receipt_type=receipt_type)
    assert receipt.inbound_order_line_id == "POL"
    assert_totals(session, 10)


@pytest.mark.parametrize("model,record_id", [(InboundShipments, "SHIP"), (InboundOrders, "PO")])
@pytest.mark.parametrize("status", ["CANCELLED", "CLOSED", "RECEIVED"])
def test_terminal_parent_rejects_delivery_before_stock_is_created(receiving_db, model, record_id, status):
    session = receiving_db
    session.get(model, record_id).status = status
    session.commit()
    with pytest.raises(ValueError, match="cannot be received"):
        receive_delivery(1)
    session.rollback()
    assert_totals(session, 0)
    assert session.get(InboundShipmentLine, "SL").status == "OPEN"


def test_competing_direct_and_delivery_receipts_share_po_capacity_lock(receiving_db, monkeypatch):
    sessions = receiving_db
    service.receive("SKU", 4, "RECV", purchase_order_line_id="POL", commit=False)
    attempting_order_lock = Event()
    original = service._get_purchase_order_line

    def lock_order(*args, **kwargs):
        attempting_order_lock.set()
        return original(*args, **kwargs)

    monkeypatch.setattr(service, "_get_purchase_order_line", lock_order)

    def competing_receipt():
        try:
            sessions.execute(text("SET LOCAL lock_timeout = '5s'"))
            return receive_delivery(7)
        finally:
            sessions.remove()

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(competing_receipt)
        assert attempting_order_lock.wait(timeout=5)
        with pytest.raises(TimeoutError):
            future.result(timeout=0.2)
        sessions.commit()
        with pytest.raises(ValueError, match="exceed inbound order quantity"):
            future.result(timeout=5)
    assert_totals(sessions, 4)


def test_cancellation_during_receipt_wait_refreshes_preloaded_header(receiving_db, monkeypatch):
    sessions = receiving_db
    shipment = sessions.query(InboundShipments).filter_by(id="SHIP").with_for_update().one()
    shipment.status = "CANCELLED"
    sessions.flush()
    preloaded = Event()

    def competing_receipt():
        try:
            sessions.execute(text("SET LOCAL lock_timeout = '5s'"))
            # Keep this object alive so SQLAlchemy's identity map still holds the
            # OPEN state when the later locking query resumes after cancellation.
            stale_header = sessions.get(InboundShipments, "SHIP")
            assert stale_header.status == "OPEN"
            preloaded.set()
            return receive_delivery(1)
        finally:
            sessions.remove()

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(competing_receipt)
        assert preloaded.wait(timeout=5)
        with pytest.raises(TimeoutError):
            future.result(timeout=0.2)
        sessions.commit()
        with pytest.raises(ValueError, match="shipment is cancelled"):
            future.result(timeout=5)
    assert_totals(sessions, 0)
    assert sessions.get(InboundShipmentLine, "SL").status == "OPEN"
