"""One SQL line/quantity selection shared by previews and wave creation."""

from decimal import Decimal, InvalidOperation
import re

from sqlalchemy import select, text
from Web.database import db
from Web.models import Allocations, Orders, Orderlines, TaskDetail, WaveOrderlines
from Web.engine.orders.demand import orderline_demand
from .demand import unassigned_demand
from Web.engine.allocation_statuses import ACTIVE_ALLOCATION_STATUSES

DEFAULT_SELECTION_SQL = 'SELECT orderline_id FROM wave_candidates WHERE available_quantity > 0'


def validate_selection_sql(sql):
    """Profiles contain a single read query, never a command or SQL fragment."""
    sql = (sql or '').strip() or DEFAULT_SELECTION_SQL
    # Ignore quoted values and comments while checking statement keywords.
    tokens = re.sub(r"'(?:''|[^'])*'|\"(?:\"\"|[^\"])*\"|--[^\n]*|/\*.*?\*/", ' ', sql, flags=re.S)
    if not re.match(r'^\s*(SELECT|WITH)\b', tokens, re.I):
        raise ValueError('Wave selection SQL must be a SELECT query over wave_candidates')
    if ';' in tokens or re.search(
        r'\b(INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|CREATE|TRUNCATE|COPY|CALL|DO|GRANT|REVOKE|INTO|LOCK)\b', tokens, re.I
    ):
        raise ValueError('Wave selection SQL must contain one read-only SELECT query')
    if re.search(r'\bFOR\s+(UPDATE|SHARE)\b', tokens, re.I):
        raise ValueError('Wave selection SQL cannot lock records')
    return sql


def unwaved_pick_work():
    """Unassigned reservations already picked or on pick tasks have no clear wave owner.

    Waving would have to adopt them, which commands refuse, so never offer these lines.
    """
    return (
        select(Allocations.id)
        .where(
            Allocations.orderline_id == Orderlines.id,
            Allocations.wave_assignment_id.is_(None),
            Allocations.status.in_(ACTIVE_ALLOCATION_STATUSES),
            (Allocations.status == 'COMMITTED')
            | select(TaskDetail.id).where(TaskDetail.allocation_id == Allocations.id).exists(),
        )
        .correlate(Orderlines)
        .exists()
    )


def candidate_query(*, order_ids=None, orderline_ids=None, exclude_wave_id=None):
    # Scope balances before aggregating: cancelled history dwarfs open demand.
    scope = (
        select(Orderlines.id)
        .join(Orders, Orders.id == Orderlines.order_id)
        .where(Orders.cancelled_at.is_(None), Orders.held_at.is_(None))
    )
    if order_ids is not None:
        scope = scope.where(Orders.id.in_(order_ids))
    if orderline_ids is not None:
        scope = scope.where(Orderlines.id.in_(orderline_ids))
    available = unassigned_demand(orderline_ids=scope).subquery('available_demand')
    demand = orderline_demand(orderline_ids=scope).subquery('line_demand')
    query = (
        select(
            Orders.id.label('order_id'),
            Orderlines.id.label('orderline_id'),
            Orders.customer,
            Orders.order_type,
            Orders.creation_date,
            Orders.ship_by_date,
            Orders.client_id,
            Orderlines.product_id,
            Orderlines.owner_id,
            Orderlines.ordered_quantity,
            Orderlines.fulfilment_quantity,
            demand.c.shipped_quantity,
            (Orderlines.fulfilment_quantity - demand.c.shipped_quantity - available.c.available_quantity).label(
                'assigned_remaining_quantity'
            ),
            available.c.available_quantity,
            available.c.unallocated_quantity,
        )
        .select_from(Orders)
        .join(Orderlines, Orderlines.order_id == Orders.id)
        .join(
            available,
            available.c.orderline_id == Orderlines.id,
        )
        .join(demand, demand.c.id == Orderlines.id)
        .where(Orders.cancelled_at.is_(None), ~unwaved_pick_work())
    )
    if order_ids is not None:
        query = query.where(Orders.id.in_(order_ids))
    if orderline_ids is not None:
        query = query.where(Orderlines.id.in_(orderline_ids))
    if exclude_wave_id is not None:
        query = query.where(
            ~select(WaveOrderlines.id)
            .where(
                WaveOrderlines.wave_id == exclude_wave_id,
                WaveOrderlines.orderline_id == Orderlines.id,
                WaveOrderlines.quantity > 0,
            )
            .correlate(Orderlines)
            .exists()
        )
    return query


def select_wave_lines(*, profile=None, order_ids=None, exclude_wave_id=None, sql=None):
    """Evaluate proposals and validate them against current authoritative balances."""
    query = candidate_query(order_ids=order_ids, exclude_wave_id=exclude_wave_id)
    sql = validate_selection_sql(sql if sql is not None else getattr(profile, 'filter_sql', None))
    connection = db.session.connection()
    schemas = connection.get_execution_options().get('schema_translate_map') or {}
    candidate_sql = str(
        query.compile(
            dialect=connection.dialect,
            schema_translate_map=schemas,
            render_schema_translate=True,
            compile_kwargs={'literal_binds': True},
        )
    )
    # A second CTE exposes only positive balances to configured selection SQL.
    statement = text(f'WITH wave_candidates AS ({candidate_sql}) SELECT * FROM ({sql}) AS wave_selection')
    selections, seen = [], set()
    for selected in db.session.execute(statement).mappings():
        if 'orderline_id' not in selected:
            raise ValueError('Wave selection SQL must return orderline_id')
        line_id = selected['orderline_id']
        if line_id in seen:
            raise ValueError(f'Wave selection returned order line {line_id} more than once')
        seen.add(line_id)
        selections.append(selected)
    if not selections:
        return []
    # Re-read balances only for the selected lines rather than every candidate.
    candidates = {
        row['orderline_id']: dict(row)
        for row in db.session.execute(
            candidate_query(order_ids=order_ids, orderline_ids=list(seen), exclude_wave_id=exclude_wave_id)
        ).mappings()
    }
    result = []
    for selected in selections:
        line_id = selected['orderline_id']
        candidate = candidates.get(line_id)
        if candidate is None:
            raise ValueError(f'Wave selection returned an ineligible order line: {line_id}')
        if candidate['available_quantity'] < 0:
            raise ValueError(
                f'Order line {line_id} has inconsistent quantities; existing commitments exceed its fulfilment target'
            )
        if 'order_id' in selected and selected['order_id'] != candidate['order_id']:
            raise ValueError(f'Wave selection returned a conflicting order for line {line_id}')
        try:
            quantity = Decimal(str(selected.get('quantity', candidate['available_quantity'])))
        except (InvalidOperation, TypeError, ValueError) as error:
            raise ValueError(f'Invalid wave quantity for order line {line_id}') from error
        if not quantity.is_finite() or quantity != quantity.to_integral_value() or quantity < 0:
            raise ValueError(f'Wave quantity for order line {line_id} must be a nonnegative whole number')
        if quantity > candidate['available_quantity']:
            raise ValueError(f'Wave quantity exceeds the available balance for order line {line_id}; refresh and retry')
        if quantity:
            result.append(dict(candidate, quantity=int(quantity)))
    return result
