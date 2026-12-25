"""Every demo visitor must be able to receive a delivery, whatever earlier visitors did."""

import pytest
from sqlalchemy.schema import CreateTable

from Web import demo
from Web.models import Clients, InboundOrderLines, InboundOrders, Owners, Products, Receipts, Suppliers
from tests.web.engine.test_stock_regressions_postgres import pytestmark, stock_db  # noqa: F401


@pytest.fixture
def warehouse(stock_db):  # noqa: F811
    with stock_db.get_bind().begin() as connection:
        connection.execute(CreateTable(Suppliers.__table__, include_foreign_key_constraints=[]))
    client = demo.DELIVERY_OWNER
    stock_db.add_all(
        [
            Clients(id=client, name="Client"),
            Owners(id=demo.DELIVERY_OWNER, name="Owner", client_id=client),
            Suppliers(client_id=client, id=demo.DELIVERY_SUPPLIER, name="Supplier", active=True),
            Products(id=demo.DELIVERY_PRODUCT, client_id=client),
            InboundOrders(id=demo.GUIDE_ORDER, owner_id=demo.DELIVERY_OWNER, status="OPEN"),
            InboundOrderLines(id="GUIDE-1", inbound_order_id=demo.GUIDE_ORDER, product_id=demo.DELIVERY_PRODUCT,
                              expected_quantity=demo.GUIDE_ORDER_QUANTITY, status="OPEN"),
        ]
    )  # fmt: skip
    stock_db.commit()
    return stock_db


def receive(session, order_id, quantity):
    line = session.query(InboundOrderLines).filter_by(inbound_order_id=order_id).one()
    session.add(Receipts(id=f"R-{order_id}", inbound_order_line_id=line.id, product_id=line.product_id,
                         owner_id=demo.DELIVERY_OWNER, quantity=quantity, receipt_type="PO"))  # fmt: skip
    session.commit()


def test_each_visitor_has_their_own_delivery(warehouse):
    first, second = demo.visitor_delivery(7), demo.visitor_delivery(8)
    assert first != second
    receive(warehouse, first, demo.DELIVERY_QUANTITY)
    assert demo.visitor_delivery(8) == second
    line = warehouse.query(InboundOrderLines).filter_by(inbound_order_id=second).one()
    assert (line.product_id, line.expected_quantity) == (demo.DELIVERY_PRODUCT, demo.DELIVERY_QUANTITY)


def test_taking_the_tour_again_gives_something_to_receive(warehouse):
    first = demo.visitor_delivery(7)
    assert demo.visitor_delivery(7) == first
    receive(warehouse, first, 1)
    second = demo.visitor_delivery(7)
    assert second == f"{first}-2"
    warehouse.get(InboundOrders, second).status = "CLOSED"
    warehouse.commit()
    assert demo.visitor_delivery(7) == f"{first}-3"


def test_the_guide_order_is_ready_again_after_being_closed_or_used_up(warehouse):
    order = warehouse.get(InboundOrders, demo.GUIDE_ORDER)
    line = warehouse.get(InboundOrderLines, "GUIDE-1")
    demo.refill_guide_order()
    assert line.expected_quantity == demo.GUIDE_ORDER_QUANTITY
    receive(warehouse, demo.GUIDE_ORDER, demo.GUIDE_ORDER_QUANTITY)
    order.status = "CLOSED"
    warehouse.commit()
    demo.refill_guide_order()
    assert (order.status, order.closure_date) == ("OPEN", None)
    assert line.expected_quantity == 2 * demo.GUIDE_ORDER_QUANTITY


def test_a_missing_guide_order_does_not_stop_visitors(warehouse):
    warehouse.query(InboundOrderLines).delete()
    warehouse.query(InboundOrders).delete()
    warehouse.commit()
    demo.refill_guide_order()
