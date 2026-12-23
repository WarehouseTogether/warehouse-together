"""Canonical outbound demand, shared by engine queries and SQL-backed pages.

fulfilment_quantity is the agreed lifetime target, not a countdown. Completed
shipments cover that target; only active reservations cover the unshipped part.
"""
from sqlalchemy import func, select, text

from Web.engine.allocation_statuses import ACTIVE_ALLOCATION_STATUSES
from Web.models import Allocations, Orderlines, OutboundShipmentLines


def orderline_demand(*, order_ids=None, orderline_ids=None):
    """Build a scoped, one-row-per-line SELECT without child-row fan-out."""
    lines = select(
        Orderlines.id, Orderlines.order_id, Orderlines.product_id, Orderlines.owner_id,
        Orderlines.ordered_quantity, Orderlines.fulfilment_quantity,
    )
    if order_ids is not None:
        lines = lines.where(Orderlines.order_id.in_(order_ids))
    if orderline_ids is not None:
        lines = lines.where(Orderlines.id.in_(orderline_ids))
    # SQL pages filter the view from the outside. Allow PostgreSQL to push those
    # filters into the line lookup rather than materializing every order line.
    lines = lines.cte("demand_lines").prefix_with("NOT MATERIALIZED", dialect="postgresql")
    line_ids = select(lines.c.id)
    allocations = select(
        Allocations.orderline_id,
        func.sum(Allocations.quantity).label("quantity"),
    ).where(Allocations.orderline_id.in_(line_ids), Allocations.status.in_(ACTIVE_ALLOCATION_STATUSES)).group_by(
        Allocations.orderline_id,
    ).cte("demand_allocations")
    shipments = select(
        OutboundShipmentLines.orderline_id,
        func.sum(OutboundShipmentLines.quantity).label("quantity"),
    ).where(OutboundShipmentLines.orderline_id.in_(line_ids), OutboundShipmentLines.status == "SHIPPED").group_by(
        OutboundShipmentLines.orderline_id,
    ).cte("demand_shipments")
    allocated = func.coalesce(allocations.c.quantity, 0)
    shipped = func.coalesce(shipments.c.quantity, 0)
    to_ship = func.greatest(lines.c.fulfilment_quantity - shipped, 0)
    unallocated = func.greatest(to_ship - allocated, 0)
    return select(
        *lines.c,
        allocated.label("allocated_quantity"),
        shipped.label("shipped_quantity"),
        to_ship.label("remaining_to_ship"),
        unallocated.label("unallocated_quantity"),
        (lines.c.fulfilment_quantity - unallocated).label("covered_quantity"),
    ).select_from(lines).outerjoin(allocations, allocations.c.orderline_id == lines.c.id).outerjoin(
        shipments, shipments.c.orderline_id == lines.c.id,
    )


def install_demand_view(connection):
    """Expose the same calculation to configurable SQL pages and fresh installs."""
    schemas = connection.get_execution_options().get("schema_translate_map") or {}
    schema = schemas.get("wms", "wms")
    quoted_schema = connection.dialect.identifier_preparer.quote(schema)
    sql = str(orderline_demand().compile(
        dialect=connection.dialect, schema_translate_map=schemas,
        render_schema_translate=True, compile_kwargs={"literal_binds": True},
    ))
    connection.execute(text(f"CREATE OR REPLACE VIEW {quoted_schema}.orderline_demand AS {sql}"))
