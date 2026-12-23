"""Close a carton and move all its reserved contents in one transaction."""

from sqlalchemy import text
from sqlalchemy.orm import selectinload

from Web.database import db
from Web.models import Allocations, Containers, ContainerTypes, Inventory, Locations, Products, TaskDetail, utc_now
from Web.engine.inventory import serials
from Web.engine.inventory.service import (
    COMMITTED_STATUS,
    active_allocation_totals,
    allocated_move_batch,
    commit_allocations,
    move_allocated,
    move_allocated_lines,
    stamp_allocated_units,
)
from Web.engine.journeys.service import assert_container_not_loaded_on_journey
from Web.engine.waves.demand import lock_line_commitments


class CartonCloseConflict(ValueError):
    pass


def _plan_serials(session, request, stock_by_allocation, sent_moves):
    """Check the serials scanned for each move; returns serials per allocation and warnings.

    Serials are required for OUT, IN_OUT and FULL units without one, using the
    product's mode now. IN_OUT serials must be recorded as in the warehouse,
    unless a supervisor override is in the request, or while more units are on
    hand than the product has known serials (then the close only warns).
    """
    try:
        return _check_serials(session, request, stock_by_allocation)
    except serials.SerialValidationError as error:
        # Say which move each rejected serial belongs to, by its position in the
        # moves as the client sent them (``request['moves']`` is sorted for
        # locking); ``index`` is its position in that move's serial_numbers.
        positions = {move['allocation_id']: position for position, move in enumerate(sent_moves)}
        for entry in error.serial_errors:
            if entry.get('allocation_id') in positions:
                entry.setdefault('move_index', positions[entry['allocation_id']])
        raise


def _check_serials(session, request, stock_by_allocation):
    plans, warnings, overridden, seen = {}, [], [], set()
    override = request.get('serial_override')
    modes, unknown_units = {}, {}
    for move in request['moves']:
        allocation_id = move['allocation_id']
        stock = stock_by_allocation[allocation_id]
        scanned = move.get('serial_numbers')
        if stock.product_id not in modes:
            modes[stock.product_id] = serials.capture_mode(session.get(Products, stock.product_id))
        mode = modes[stock.product_id]
        if stock.serial_number is not None:
            # Lines that already carry a serial keep it; a rescan is optional.
            if scanned:
                normalised = serials.normalise_serials(scanned, product_id=stock.product_id, session=session)
                if [serials.serial_key(s) for s in normalised] != [serials.serial_key(stock.serial_number)]:
                    raise CartonCloseConflict(
                        f'Scanned serial does not match serial {stock.serial_number} on allocation {allocation_id}'
                    )
            continue
        if mode not in serials.PACK_CAPTURE_MODES:
            if scanned:
                raise serials.serial_rejection(
                    f'Product {stock.product_id} does not record serials at packing', allocation_id=allocation_id,
                )
            continue
        try:
            normalised = serials.normalise_serials(
                scanned, product_id=stock.product_id, session=session, expected_count=move['quantity'],
            )
        except serials.SerialValidationError as error:
            for entry in error.serial_errors:
                entry['allocation_id'] = allocation_id
            raise
        for index, serial in enumerate(normalised):
            token = (stock.product_id, serials.serial_key(serial))
            if token in seen:
                raise serials.serial_rejection(
                    f'Serial {serial} appears more than once in this carton',
                    serial=scanned[index], index=index, allocation_id=allocation_id,
                )
            seen.add(token)
        plans[allocation_id] = (stock.product_id, mode, normalised, list(scanned))

    # The serial locks were taken by _lock_request_serials before any stock lock.
    # One status query per source and product, however many serials.
    by_product = {}
    for product_id, _mode, normalised, _sent in plans.values():
        by_product.setdefault(product_id, []).extend(normalised)
    statuses = {
        product_id: serials.serial_status_many(session, product_id, values)
        for product_id, values in by_product.items()
    }
    for allocation_id, (product_id, mode, normalised, sent) in plans.items():
        for index, serial in enumerate(normalised):
            status = statuses[product_id][serials.serial_key(serial)]
            if status['status'] == serials.STATUS_ON_HAND:
                raise serials.serial_rejection(
                    f'Serial {serial} is already on hand for product {product_id}',
                    serial=sent[index], index=index, allocation_id=allocation_id,
                )
            if mode != serials.SERIAL_CAPTURE_IN_OUT or status['status'] == serials.STATUS_IN_WAREHOUSE:
                continue
            if product_id not in unknown_units:
                unknown_units[product_id] = serials.has_units_without_known_serial(session, product_id)
            entry = {'product_id': product_id, 'serial_number': serial, 'status': status['status']}
            if unknown_units[product_id]:
                warnings.append({**entry, 'message': 'Some stock on hand has no recorded serial; serial accepted'})
            elif override:
                overridden.append(entry)
            else:
                raise serials.serial_rejection(
                    f'Serial {serial} is {status["status"].lower().replace("_", " ")}, not in the warehouse; '
                    'a supervisor can override',
                    serial=sent[index], index=index, allocation_id=allocation_id, status=status['status'],
                    code=serials.SERIAL_OVERRIDE_REQUIRED, error_class=serials.SerialStatusBlocked,
                )
    return {allocation_id: plan[2] for allocation_id, plan in plans.items()}, warnings, overridden


def _lock_request_serials(session, request):
    """Take the serial locks for every scanned serial before any stock or allocation lock."""
    ids = [move['allocation_id'] for move in request['moves'] if move.get('serial_numbers')]
    if not ids:
        return
    product_by_allocation = dict(
        session.query(Allocations.id, Inventory.product_id)
        .join(Inventory, Inventory.id == Allocations.inventory_id)
        .filter(Allocations.id.in_(ids))
        .all()
    )
    pairs = []
    for move in request['moves']:
        product_id = product_by_allocation.get(move['allocation_id'])
        for scanned in move.get('serial_numbers') or []:
            try:
                pairs.append((product_id, serials.normalise_serial(scanned)))
            except ValueError:
                continue  # Rejected with its message when the serials are checked.
    serials.lock_serial_pairs(session, [pair for pair in pairs if pair[0] is not None])


def close_carton(carton_id, type_id, close, *, actor=None):
    """The carton ID is the replay key; its immutable request survives response loss.

    No carton or stock movement becomes visible until every movement succeeds.
    Print delivery happens separately and must never repeat this stock operation.
    Moves may carry ``serial_numbers``, one per unit; each serial goes onto its
    own quantity-1 line in the carton. A ``serial_override`` in the request
    records a supervisor's approval of IN_OUT serials not known to be in the
    warehouse; ``actor`` records who approved it outside the replayed request.
    """
    session = db.session
    try:
        session.execute(
            text('SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))'), {'key': 'packing-close:' + carton_id}
        )
        request = {**close, 'type_id': type_id}
        request['moves'] = sorted(close['moves'], key=lambda move: move['allocation_id'])
        ids = [move['allocation_id'] for move in request['moves']]
        if len(ids) != len(set(ids)):
            raise ValueError('Each allocation must occur only once in a carton')
        existing = session.get(Containers, carton_id)
        if existing is not None:
            if existing.packing_close and existing.packing_close.get('request') == request:
                session.commit()
                return existing
            raise CartonCloseConflict('Carton ID already exists with different contents; do not reuse it')
        source_id = close['source_container_id']
        if source_id == carton_id:
            raise ValueError('The carton must differ from the source tote')
        if not session.get(Containers, source_id):
            raise ValueError('Source tote not found')
        if type_id and not session.get(ContainerTypes, type_id):
            raise ValueError('Container type not found')
        destination = session.get(Locations, close['destination_id'])
        if destination is None or destination.location_type.explode_container:
            raise ValueError('Choose a destination that retains carton contents')
        assert_container_not_loaded_on_journey(source_id)
        _lock_request_serials(session, request)
        lock_line_commitments(session, [line_id for (line_id,) in session.query(
            Allocations.orderline_id,
        ).filter(Allocations.id.in_(ids)).all()])
        # Lock all allocations before moving any of them. Source checks prevent
        # a second workstation from packing stock already closed into a carton.
        allocations = (
            session.query(Allocations)
            .filter(Allocations.id.in_(ids))
            .order_by(Allocations.id)
            .with_for_update()
            .populate_existing()
            .options(selectinload(Allocations.orderline))
            .all()
        )
        if len(allocations) != len(ids):
            raise ValueError('An allocation no longer exists; scan the tote again')
        order_ids = sorted({a.orderline.order_id for a in allocations if a.orderline is not None})
        # One locking read for the whole tote's stock lines, in id order.
        locked_stock = {
            row.id: row
            for row in session.query(Inventory)
            .filter(Inventory.id.in_(sorted({a.inventory_id for a in allocations if a.inventory_id is not None})))
            .order_by(Inventory.id)
            .with_for_update()
            .populate_existing()
            .all()
        }
        stock_by_allocation = {}
        for allocation in allocations:
            if allocation.wave_assignment_id is not None and allocation.status != COMMITTED_STATUS:
                raise CartonCloseConflict('Wave stock must be picked before closing this carton')
            stock = locked_stock.get(allocation.inventory_id) or (
                session.query(Inventory)
                .filter_by(id=allocation.inventory_id)
                .with_for_update()
                .populate_existing()
                .one()
            )
            if stock.container_id != source_id:
                raise CartonCloseConflict('Stock has left this tote; recover its existing carton before packing again')
            stock_by_allocation[allocation.id] = stock
        if (
            session.query(TaskDetail.id)
            .filter(
                TaskDetail.allocation_id.in_(ids),
                TaskDetail.status.notin_(['COMPLETE', 'CANCELLED', 'SHORT']),
            )
            .first()
        ):
            raise CartonCloseConflict('Complete the outstanding pick work before closing this carton')
        serial_plans, serial_warnings, serial_overridden = _plan_serials(
            session, request, stock_by_allocation, close['moves'],
        )
        carton = Containers(id=carton_id, type_id=type_id, packed_from_container_id=source_id)
        session.add(carton)
        session.flush()
        # Every serial stamped below passed the on-hand check under its serial lock.
        # The work is set-based, so a carton costs the same few statements
        # however many units or serials it holds:
        # - scanned serials: one new quantity-1 line per serial, inserted together;
        # - lines an allocation reserves whole (every FULL serial line): moved in
        #   place by one UPDATE, the allocations following their lines;
        # - anything else (part of a line): one move_allocated each.
        allocation_by_id = {int(allocation.id): allocation for allocation in allocations}
        line_totals = active_allocation_totals(session, [stock.id for stock in stock_by_allocation.values()])

        def reserves_whole_line(move):
            allocation = allocation_by_id[int(move['allocation_id'])]
            stock = stock_by_allocation[allocation.id]
            quantity = int(move['quantity'])
            return quantity == int(allocation.quantity) == int(stock.quantity) == line_totals.get(int(stock.id))

        moves = request['moves']
        per_move = [None] * len(moves)
        with allocated_move_batch(
            session, serials_checked=True, locked_allocations=allocations, locked_stock=stock_by_allocation.values(),
        ):
            whole = []
            for index, move in enumerate(moves):
                scanned = serial_plans.get(move['allocation_id'])
                if scanned:
                    per_move[index] = stamp_allocated_units(
                        move['allocation_id'], scanned, close['destination_id'], carton_id,
                        change_source='packing.close',
                    )
                elif reserves_whole_line(move):
                    whole.append(index)
                else:
                    per_move[index] = [move_allocated(
                        move['allocation_id'],
                        move['quantity'],
                        close['destination_id'],
                        carton_id,
                        change_source='packing.close',
                        auto_commit=False,
                    )]
            moved = move_allocated_lines(
                [moves[index]['allocation_id'] for index in whole], close['destination_id'], carton_id,
                change_source='packing.close',
            )
            for index, result in zip(whole, moved):
                per_move[index] = [result]
        results = [result for move_results in per_move for result in move_results]
        # Packed units belong to the order: adjustments and counts never take them.
        commit_allocations(session, [result['allocation_id'] for result in results])
        carton.packing_close = {
            'request': request,
            'closed_at': utc_now().isoformat(),
            'moves': results,
            'order_ids': order_ids,
        }
        if serial_warnings:
            carton.packing_close['serial_warnings'] = serial_warnings
        if serial_overridden:
            carton.packing_close['serial_override'] = {
                'serials': serial_overridden,
                'approved_by': actor,
                'reason': (request.get('serial_override') or {}).get('reason'),
            }
        session.commit()
        return carton
    except Exception:
        session.rollback()
        raise
