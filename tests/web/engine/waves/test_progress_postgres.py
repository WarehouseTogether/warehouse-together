"""Opt-in rollback tests for wave screen progress aggregation."""
import os
from datetime import datetime, timezone

import pytest
from sqlalchemy import event

from tests.web.engine.lifecycle.test_postgres_signals import fixture
from tests.web.engine.test_stock_regressions_postgres import queue_row, stock_db

pytestmark = pytest.mark.skipif(os.environ.get("LIFECYCLE_POSTGRES_TESTS") != "1", reason="requires disposable PostgreSQL")


def test_progress_batches_preserve_per_line_caps_and_empty_orders(fixture):
    from Web.models import Orders, Orderlines, Inventory, Allocations, TaskHeader, TaskDetail
    from Web.engine.waves.service import serialize_order_progress, serialize_orders_progress
    session, orders, lines, wave = fixture
    inventory = session.query(Inventory).first()
    # Multiple allocations and details must not multiply line counts or units.
    allocations = [Allocations(inventory_id=inventory.id, orderline_id=lines[0].id, allocation_queue_id=queue_row(session, lines[0].id), quantity=q, status="COMMITTED") for q in (3, 7)]
    allocations.append(Allocations(inventory_id=inventory.id, orderline_id=lines[1].id, allocation_queue_id=queue_row(session, lines[1].id), quantity=2, status="RELEASED"))
    header = TaskHeader(task_type="PICK", status="IN_PROGRESS")
    session.add_all([*allocations, header])
    session.flush()
    session.add_all([TaskDetail(task_header_id=header.id, allocation_id=a.id, orderline_id=a.orderline_id, sequence=i, status="SHORT", actual_quantity=4) for i, a in enumerate(allocations)])
    session.add(Orderlines(id=lines[1].id + "-zero", order_id=orders[1].id, product_id=lines[1].product_id, owner_id=lines[1].owner_id, ordered_quantity=0, fulfilment_quantity=0))
    session.flush()
    expected = [serialize_order_progress(o) for o in orders]
    statements = []
    def record(*_args):
        statements.append(1)
    engine = session.get_bind()
    event.listen(engine, "before_cursor_execute", record)
    try:
        actual = serialize_orders_progress(Orders.query.filter(Orders.id.in_([o.id for o in orders])))
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert actual == expected
    assert len(statements) == 1
    assert actual[0]["units_allocated_pct"] == 100
    assert actual[0]["picked_pct"] == 100
    assert actual[2]["line_count"] == 0
    assert not actual[2]["fully_allocated"]
    assert serialize_orders_progress(Orders.query.filter(Orders.id == "missing-test-order")) == []
