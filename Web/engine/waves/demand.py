"""Quantity ownership shared by waving, allocation and fulfillment.

Reservations include picked stock until shipping replaces them with durable shipment
lines. Never count both task history and reservations as stock coverage.
"""
from sqlalchemy import case, func, select, text

from Web.models import Allocations, Orderlines, Orders, OutboundShipmentLines, WaveOrderlines

# Picked or packed (COMMITTED) stock still covers its line until it ships.
from Web.engine.allocation_statuses import ACTIVE_ALLOCATION_STATUSES as ACTIVE_STATUSES  # noqa: E402


def assignment_demand(*, assignment_ids=None, wave_ids=None, orderline_ids=None):
    assignments = select(WaveOrderlines)
    if assignment_ids is not None:
        assignments = assignments.where(WaveOrderlines.id.in_(assignment_ids))
    if wave_ids is not None:
        assignments = assignments.where(WaveOrderlines.wave_id.in_(wave_ids))
    if orderline_ids is not None:
        assignments = assignments.where(WaveOrderlines.orderline_id.in_(orderline_ids))
    assignments = assignments.cte('demand_assignments')
    ids = select(assignments.c.id)
    reservations = select(
        Allocations.wave_assignment_id,
        func.sum(Allocations.quantity).label('quantity'),
        func.sum(case((Allocations.status == 'COMMITTED', Allocations.quantity), else_=0)).label('picked'),
    ).where(
        Allocations.wave_assignment_id.in_(ids), Allocations.status.in_(ACTIVE_STATUSES),
    ).group_by(Allocations.wave_assignment_id).cte('assignment_reservations')
    shipments = select(
        OutboundShipmentLines.wave_assignment_id,
        func.sum(OutboundShipmentLines.quantity).label('quantity'),
    ).where(
        OutboundShipmentLines.wave_assignment_id.in_(ids), OutboundShipmentLines.status == 'SHIPPED',
    ).group_by(OutboundShipmentLines.wave_assignment_id).cte('assignment_shipments')
    supply = assignments.c.quantity
    allocated = func.coalesce(reservations.c.quantity, 0)
    shipped = func.coalesce(shipments.c.quantity, 0)
    # Keep negative values visible: mutations must reject broken commitments.
    return select(
        assignments.c.id.label('wave_assignment_id'), assignments.c.wave_id, assignments.c.orderline_id,
        assignments.c.quantity,
        assignments.c.version, assignments.c.settled_at,
        supply.label('supply_quantity'), allocated.label('allocated_quantity'),
        shipped.label('shipped_quantity'), func.coalesce(reservations.c.picked, 0).label('picked_quantity'),
        (supply - shipped).label('remaining_quantity'),
        (supply - shipped - allocated).label('unallocated_quantity'),
    ).select_from(assignments).outerjoin(
        reservations, reservations.c.wave_assignment_id == assignments.c.id,
    ).outerjoin(shipments, shipments.c.wave_assignment_id == assignments.c.id)


def unassigned_demand(*, orderline_ids=None):
    """Unwaved balance and its missing reservations, including preallocation."""
    lines = select(Orderlines.id, Orderlines.fulfilment_quantity)
    if orderline_ids is not None:
        lines = lines.where(Orderlines.id.in_(orderline_ids))
    lines = lines.cte('unassigned_lines')
    ids = select(lines.c.id)
    owned = assignment_demand(orderline_ids=ids).cte('owned_assignment_demand')
    commitments = select(
        owned.c.orderline_id, func.sum(owned.c.remaining_quantity).label('quantity'),
    ).group_by(owned.c.orderline_id).cte('line_commitments')
    shipments = select(
        OutboundShipmentLines.orderline_id, func.sum(OutboundShipmentLines.quantity).label('quantity'),
    ).where(
        OutboundShipmentLines.orderline_id.in_(ids), OutboundShipmentLines.status == 'SHIPPED',
    ).group_by(OutboundShipmentLines.orderline_id).cte('unassigned_shipments')
    reservations = select(
        Allocations.orderline_id, func.sum(Allocations.quantity).label('quantity'),
    ).where(
        Allocations.orderline_id.in_(ids), Allocations.wave_assignment_id.is_(None),
        Allocations.status.in_(ACTIVE_STATUSES),
    ).group_by(Allocations.orderline_id).cte('unassigned_reservations')
    assigned = func.coalesce(commitments.c.quantity, 0)
    shipped = func.coalesce(shipments.c.quantity, 0)
    available = lines.c.fulfilment_quantity - shipped - assigned
    return select(
        lines.c.id.label('orderline_id'), lines.c.fulfilment_quantity,
        shipped.label('shipped_quantity'), assigned.label('assigned_remaining_quantity'),
        available.label('available_quantity'),
        (available - func.coalesce(reservations.c.quantity, 0)).label('unallocated_quantity'),
    ).select_from(lines).outerjoin(
        commitments, commitments.c.orderline_id == lines.c.id,
    ).outerjoin(shipments, shipments.c.orderline_id == lines.c.id).outerjoin(
        reservations, reservations.c.orderline_id == lines.c.id,
    )


def install_assignment_demand_views(connection):
    """Use the same calculations in configurable SQL pages and engine code."""
    schemas = connection.get_execution_options().get('schema_translate_map') or {}
    schema = connection.dialect.identifier_preparer.quote(schemas.get('wms', 'wms'))
    for name, query in [('wave_assignment_demand', assignment_demand()), ('unassigned_orderline_demand', unassigned_demand())]:
        sql = str(query.compile(
            dialect=connection.dialect, schema_translate_map=schemas,
            render_schema_translate=True, compile_kwargs={'literal_binds': True},
        ))
        connection.execute(text(f'CREATE OR REPLACE VIEW {schema}.{name} AS {sql}'))


def validate_line_commitments(session, orderline_ids):
    """Reject conflicting quantity ownership for the selected, locked lines.

    Callers hold the parent order and order-line locks while checking and
    changing commitments. Limit this check to their lines so unrelated bad
    records do not stop valid warehouse work.
    """
    line_ids = list(set(orderline_ids))
    if not line_ids:
        return
    session.flush()
    owned = assignment_demand(orderline_ids=line_ids).subquery()
    for row in session.query(owned).all():
        if (row.supply_quantity < 0 or row.remaining_quantity < 0
                or row.unallocated_quantity < 0 or row.picked_quantity > row.remaining_quantity):
            raise ValueError(
                f"Quantity commitments are inconsistent for order line {row.orderline_id}, "
                f"wave assignment {row.wave_assignment_id}: reserved or shipped stock exceeds its quantity"
            )
    unassigned = unassigned_demand(orderline_ids=line_ids).subquery()
    for row in session.query(unassigned).all():
        if row.available_quantity < 0 or row.unallocated_quantity < 0:
            raise ValueError(
                f"Quantity commitments are inconsistent for order line {row.orderline_id}: "
                "shipped, assigned or reserved stock exceeds its fulfilment target"
            )


def lock_line_commitments(session, orderline_ids):
    """Serialize stock/target changes before locking assignments or task details."""
    line_ids = sorted({line_id for line_id in orderline_ids if line_id is not None})
    if not line_ids:
        return
    session.query(Orders).join(Orderlines, Orderlines.order_id == Orders.id).filter(
        Orderlines.id.in_(line_ids),
    ).order_by(Orders.id).with_for_update(of=Orders).populate_existing().all()
    session.query(Orderlines).filter(Orderlines.id.in_(line_ids)).order_by(
        Orderlines.id,
    ).with_for_update().populate_existing().all()
    validate_line_commitments(session, line_ids)
