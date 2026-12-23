"""Production commands flush and raise; the caller owns commit/rollback.

No independent component stock ledger or work-order reservation balance. A
released BOM is the immutable recipe; exact consumption lives in inventory audit.
"""

import hashlib
import json
from collections import defaultdict
from datetime import date
from uuid import uuid4

from sqlalchemy import func, text

from Web.audit import set_inventory_audit_action
from Web.database import db
from Web.engine.inventory import serials as serial_rules
from Web.engine.inventory.conditions import is_fulfillable, validate_condition
from Web.engine.inventory.locking import lock_locations, lock_lots
from Web.engine.inventory.retirement import retire_inventory_row
from Web.engine.inventory.service import _lock_container_contents, _validate_container_contents_colocated
from Web.engine.inventory.traceability import prepare_receipt_traceability
from Web.engine.location_lock import assert_location_allows_in, assert_location_allows_out
from Web.engine.ownership import resolve_product_scope, ensure_single_owner_per_product_in_location
from Web.engine.quantities import whole_quantity
from Web.models import (
    Allocations,
    BOM,
    BOMLine,
    Containers,
    Inventory,
    InventoryLots,
    InventoryTransactionLog,
    Locations,
    Products,
    Receipts,
    WorkOrder,
    WorkOrderCompletion,
    utc_now,
)
from Web.engine.allocation_statuses import ACTIVE_ALLOCATION_STATUSES


class Conflict(ValueError):
    """Current state no longer permits the requested operation."""


def _positive(value, name='quantity', maximum=9223372036854775807):
    value = whole_quantity(value, name)
    if not 0 < value <= maximum:
        raise ValueError(f'{name} must be between 1 and {maximum}')
    return value


def _text(value, name):
    result = str(value or '').strip()
    if not result or len(result) > 255:
        raise ValueError(f'{name} is required and must be at most 255 characters')
    return result


def _fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(',', ':'), default=str).encode()).hexdigest()


def _get(model, key, *, lock=False):
    query = db.session.query(model).filter(model.id == key)
    if lock:
        query = query.with_for_update().populate_existing()
    row = query.first()
    if row is None:
        raise LookupError(f'{model.__name__} {key} not found')
    return row


def _version(row, expected):
    if whole_quantity(expected, 'expected_version') != row.version:
        raise Conflict('This record changed; refresh and try again')


def _recipe_lock():
    # Recipe edits/releases are rare. This also serializes cycle validation and
    # allocation of revision numbers without introducing a fifth header table.
    db.session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('production:boms', 0))"))


def _product(product_id, base_uom=None):
    row = db.session.query(Products).filter_by(id=product_id).with_for_update(read=True).populate_existing().first()
    if row is None:
        raise LookupError(f'Product {product_id} not found')
    if not row.active:
        raise ValueError(f'Product {product_id} is inactive')
    if base_uom is not None and row.base_uom_code != base_uom:
        raise Conflict(f'Base unit changed for {product_id}; resolve the product configuration before production')
    return row


def bom_data(bom):
    return dict(
        id=bom.id,
        code=bom.code,
        revision=bom.revision,
        product_id=bom.product_id,
        output_quantity=bom.output_quantity,
        base_uom_code=bom.base_uom_code,
        instructions=bom.instructions,
        status=bom.status,
        version=bom.version,
        lines=[
            dict(product_id=line.product_id, quantity=line.quantity, base_uom_code=line.base_uom_code)
            for line in db.session.query(BOMLine).filter_by(bom_id=bom.id).order_by(BOMLine.product_id)
        ],
    )


def _add_line(bom, data):
    product = _product(_text(data.get('product_id'), 'product_id'))
    output = _product(bom.product_id, bom.base_uom_code)
    if product.client_id != output.client_id or product.id == output.id:
        raise ValueError('Components must belong to the same client and differ from the finished product')
    if db.session.get(BOMLine, (bom.id, product.id)) is not None:
        raise Conflict('This product is already on the BOM')
    db.session.add(
        BOMLine(
            bom_id=bom.id,
            product_id=product.id,
            quantity=_positive(data.get('quantity')),
            base_uom_code=product.base_uom_code,
        )
    )
    db.session.flush()


def create_bom(data, actor):
    _recipe_lock()
    source = _get(BOM, data['copy_from_id']) if data.get('copy_from_id') else None
    code = _text(data.get('code') or (source.code if source else None), 'code')
    product = _product(data.get('product_id') or (source.product_id if source else None))
    existing = db.session.query(BOM).filter_by(code=code).order_by(BOM.revision.desc()).first()
    if existing and existing.product_id != product.id:
        raise Conflict('A BOM code must always produce the same product')
    bom = BOM(
        code=code,
        revision=(existing.revision + 1 if existing else 1),
        product_id=product.id,
        output_quantity=_positive(data.get('output_quantity', source.output_quantity if source else 1)),
        base_uom_code=product.base_uom_code,
        instructions=data.get('instructions', source.instructions if source else ''),
        created_by=actor,
    )
    db.session.add(bom)
    db.session.flush()
    lines = data.get('lines')
    if lines is None:
        lines = bom_data(source)['lines'] if source else []
    for line in lines:
        _add_line(bom, line)
    return bom_data(bom)


def _validate_recipe(bom):
    output = _product(bom.product_id, bom.base_uom_code)
    lines = db.session.query(BOMLine).filter_by(bom_id=bom.id).all()
    if not lines:
        raise ValueError('A released BOM needs at least one component')
    for line in lines:
        product = _product(line.product_id, line.base_uom_code)
        if product.client_id != output.client_id:
            raise ValueError('All recipe products must belong to the same client')
    graph = defaultdict(set)
    for parent, child in (
        db.session.query(BOM.product_id, BOMLine.product_id)
        .join(BOMLine)
        .filter((BOM.status == 'RELEASED') | (BOM.id == bom.id))
    ):
        graph[parent].add(child)

    def walk(node, ancestors):
        if node in ancestors:
            raise ValueError('BOM contains a recursive product dependency')
        for child in graph[node]:
            walk(child, ancestors | {node})

    walk(output.id, set())
    return lines


def update_bom(bom_id, data, actor):
    _recipe_lock()
    bom = _get(BOM, bom_id, lock=True)
    _version(bom, data['expected_version'])
    target = data.get('status', bom.status)
    if bom.status != 'DRAFT':
        if set(data) - {'expected_version', 'status'} or target != 'RETIRED' or bom.status != 'RELEASED':
            raise Conflict('Released recipes are immutable; copy this BOM to a new revision')
    elif target not in {'DRAFT', 'RELEASED'}:
        raise Conflict('Draft BOMs can only be released')
    if 'output_quantity' in data:
        bom.output_quantity = _positive(data['output_quantity'], 'output_quantity')
    if 'instructions' in data:
        bom.instructions = data['instructions']
    if target == 'RELEASED' and bom.status == 'DRAFT':
        _validate_recipe(bom)
        bom.released_at, bom.released_by = utc_now(), actor
    bom.status = target
    bom.version += 1
    db.session.flush()
    return bom_data(bom)


def change_line(bom_id, data, *, product_id=None, delete=False):
    _recipe_lock()
    bom = _get(BOM, bom_id, lock=True)
    _version(bom, data['expected_version'])
    if bom.status != 'DRAFT':
        raise Conflict('Only draft BOM lines can be edited')
    if product_id is None:
        _add_line(bom, data)
    else:
        line = db.session.get(BOMLine, (bom.id, product_id))
        if line is None:
            raise LookupError('BOM line not found')
        if delete:
            db.session.delete(line)
        else:
            line.quantity = _positive(data['quantity'])
    bom.version += 1
    db.session.flush()
    return bom_data(bom)


def requirements(bom, quantity):
    quantities = {}
    for line in db.session.query(BOMLine).filter_by(bom_id=bom.id).order_by(BOMLine.product_id):
        total, remainder = divmod(quantity * line.quantity, bom.output_quantity)
        if remainder:
            raise ValueError(f'Quantity requires fractional base units of {line.product_id}; choose a whole batch')
        quantities[line.product_id] = _positive(total)
    if not quantities:
        raise ValueError('The BOM has no components')
    return quantities


def completed_quantity(order_id):
    return int(
        db.session.query(func.coalesce(func.sum(WorkOrderCompletion.quantity), 0))
        .filter_by(work_order_id=order_id)
        .scalar()
    )


def order_data(order, *, availability=False):
    bom = _get(BOM, order.bom_id)
    completed = completed_quantity(order.id)
    result = dict(
        id=order.id,
        bom_id=order.bom_id,
        bom_code=bom.code,
        bom_revision=bom.revision,
        product_id=bom.product_id,
        owner_id=order.owner_id,
        location_id=order.location_id,
        quantity=order.quantity,
        completed_quantity=completed,
        remaining_quantity=order.quantity - completed,
        status=order.status,
        version=order.version,
        due_date=order.due_date.isoformat() if order.due_date else None,
        notes=order.notes,
        external_source=order.external_source,
        external_reference=order.external_reference,
        close_reason=order.close_reason,
    )
    if availability:
        required = requirements(bom, order.quantity)
        used = dict(
            db.session.query(
                InventoryTransactionLog.from_product_id,
                (-func.sum(InventoryTransactionLog.quantity_change)).label('consumed_quantity'),
            )
            .join(WorkOrderCompletion, WorkOrderCompletion.id == InventoryTransactionLog.completion_id)
            .filter(
                WorkOrderCompletion.work_order_id == order.id,
                InventoryTransactionLog.change_type == 'PRODUCTION_CONSUME',
            )
            .group_by(InventoryTransactionLog.from_product_id)
            .all()
        )
        rows = (
            db.session.query(Inventory)
            .filter(
                Inventory.location_id == order.location_id,
                Inventory.owner_id == order.owner_id,
                Inventory.product_id.in_(list(required)),
                Inventory.quantity > 0,
            )
            .all()
        )
        available = defaultdict(int)
        for row in rows:
            if is_fulfillable(db.session, row) and (row.expiry_date is None or row.expiry_date >= utc_now().date()):
                reserved = _allocated(row.id)
                available[row.product_id] += max(0, row.quantity - reserved)
        result['components'] = [
            dict(
                product_id=p,
                required_quantity=q,
                consumed_quantity=int(used.get(p, 0)),
                remaining_quantity=q - int(used.get(p, 0)),
                available_quantity=available[p],
                shortage_quantity=max(0, q - int(used.get(p, 0)) - available[p]),
            )
            for p, q in required.items()
        ]
    return result


def _validate_order(order, *, releasing=False):
    bom = db.session.query(BOM).filter_by(id=order.bom_id).with_for_update(read=True).populate_existing().first()
    if bom is None:
        raise LookupError('BOM not found')
    if bom.status != 'RELEASED' and (releasing or bom.status != 'RETIRED'):
        raise Conflict('Choose a released BOM')
    product = _product(bom.product_id, bom.base_uom_code)
    resolve_product_scope(product, owner_id=order.owner_id)
    _get(Locations, order.location_id)
    for line in db.session.query(BOMLine).filter_by(bom_id=bom.id):
        component = _product(line.product_id, line.base_uom_code)
        if component.client_id != product.client_id:
            raise ValueError('Component owner/client mismatch')
    requirements(bom, order.quantity)
    return bom


def create_order(data, actor):
    order_id = _text(data['id'], 'id')
    db.session.execute(
        text('SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))'), {'key': 'work-order:' + order_id}
    )
    normalized = dict(
        id=order_id,
        bom_id=_positive(data['bom_id'], 'bom_id'),
        owner_id=_text(data['owner_id'], 'owner_id'),
        location_id=_text(data['location_id'], 'location_id'),
        quantity=_positive(data['quantity']),
        notes=data.get('notes') or '',
        due_date=data.get('due_date'),
        external_source=(data.get('external_source') or '').strip() or None,
        external_reference=(data.get('external_reference') or '').strip() or None,
        release=data.get('release', False),
    )
    digest = _fingerprint(normalized)
    existing = db.session.get(WorkOrder, order_id)
    if existing:
        if existing.creation_hash != digest:
            raise Conflict('Work-order ID was already used with different creation data')
        return order_data(existing)
    if bool(normalized['external_source']) != bool(normalized['external_reference']):
        raise ValueError('External source and reference must be supplied together')
    release = normalized.pop('release')
    order = WorkOrder(**normalized, creation_hash=digest, created_by=actor)
    _validate_order(order, releasing=True)
    if release:
        order.status, order.released_at, order.released_by = 'RELEASED', utc_now(), actor
    db.session.add(order)
    db.session.flush()
    return order_data(order)


def update_order(order_id, data, actor):
    order = _get(WorkOrder, order_id, lock=True)
    _version(order, data['expected_version'])
    if order.status in {'CANCELLED', 'COMPLETED', 'CLOSED_SHORT'}:
        raise Conflict('This work order is closed')
    target = data.get('status', order.status)
    for name in ('bom_id', 'owner_id', 'location_id', 'quantity'):
        if name in data:
            if order.status != 'DRAFT':
                raise Conflict('Recipe, owner, location and quantity are fixed after release')
            setattr(
                order, name, _positive(data[name], name) if name in {'quantity', 'bom_id'} else _text(data[name], name)
            )
    for name in ('notes', 'due_date'):
        if name in data:
            setattr(order, name, data[name])
    if target != order.status:
        if target == 'RELEASED' and order.status == 'DRAFT':
            _validate_order(order, releasing=True)
            order.released_at, order.released_by = utc_now(), actor
        elif target == 'CANCELLED' and completed_quantity(order.id) == 0:
            order.close_reason = _text(data.get('reason'), 'reason')
            order.closed_at, order.closed_by = utc_now(), actor
        elif target == 'CLOSED_SHORT' and order.status == 'IN_PROGRESS':
            order.close_reason = _text(data.get('reason'), 'reason')
            order.closed_at, order.closed_by = utc_now(), actor
        else:
            raise Conflict('Invalid work-order transition')
    if order.status == 'DRAFT' and target not in {'CANCELLED'}:
        _validate_order(order, releasing=True)
    order.status = target
    order.version += 1
    db.session.flush()
    return order_data(order)


def _allocated(inventory_id):
    return int(
        db.session.query(func.coalesce(func.sum(Allocations.quantity), 0))
        .filter(Allocations.inventory_id == inventory_id, Allocations.status.in_(ACTIVE_ALLOCATION_STATUSES))
        .scalar()
    )


def completion_data(completion, *, history=False):
    result = dict(completion.response or {})
    if history:
        result['transactions'] = [
            dict(
                id=row.id,
                inventory_id=row.inventory_id,
                change_type=row.change_type,
                quantity_change=row.quantity_change,
                old_row=row.old_row,
                new_row=row.new_row,
            )
            for row in db.session.query(InventoryTransactionLog)
            .filter_by(completion_id=completion.id)
            .order_by(InventoryTransactionLog.id)
        ]
    return result


def _component_serials(session, value, required):
    """Serials of the components consumed, by product: one per unit for IN_OUT and FULL components.

    Uses the components' modes now. Which component serial went into which
    finished serial is not recorded in this version.
    """
    value = value or {}
    if not isinstance(value, dict):
        raise ValueError('component_serials must map component product IDs to lists of serials')
    unknown = sorted(set(value) - set(required))
    if unknown:
        raise ValueError(f'Serials were given for products that are not components: {", ".join(unknown)}')
    result = {}
    for product_id, quantity in required.items():
        mode = serial_rules.capture_mode(_product(product_id))
        scanned = value.get(product_id)
        if mode not in serial_rules.ADJUSTMENT_CAPTURE_MODES:
            if scanned:
                raise serial_rules.serial_rejection(
                    f'Component {product_id} does not record serials on consumption', product_id=product_id,
                )
            continue
        try:
            result[product_id] = serial_rules.normalise_serials(
                scanned, product_id=product_id, session=session, expected_count=quantity,
            )
        except serial_rules.SerialValidationError as error:
            for entry in error.serial_errors:
                entry['product_id'] = product_id
            raise ValueError(f'Component {product_id} records serials on consumption: {error}') from error
    return result


def _lock_completion_serials(session, order, data):
    """Serial bucket locks for the finished and component serials named, in one sorted call.

    Serials that don't normalise are skipped here; validation rejects them
    with its own message once the recipe is known.
    """
    bom = session.get(BOM, order.bom_id)
    named = []
    if bom is not None and isinstance(data.get('serial_numbers'), list):
        named += [(bom.product_id, value) for value in data['serial_numbers']]
    if isinstance(data.get('component_serials'), dict):
        named += [
            (product_id, value)
            for product_id, values in data['component_serials'].items() if isinstance(values, list)
            for value in values
        ]
    pairs = []
    for product_id, value in named:
        try:
            pairs.append((product_id, serial_rules.normalise_serial(value)))
        except serial_rules.SerialError:
            continue
    serial_rules.lock_serial_pairs(session, pairs)


def complete_order(order_id, data, actor):
    """Post one partial/full completion. The API owns the surrounding transaction."""
    session = db.session
    order = _get(WorkOrder, order_id, lock=True)
    request_id = _text(data['request_id'], 'request_id')
    if len(request_id) > 128:
        raise ValueError('request_id must be at most 128 characters')
    quantity = _positive(data['quantity'], maximum=2147483647)
    # expected_version is concurrency metadata; preserve it in the fingerprint
    # so callers must retry the original request rather than changing intent.
    normalized = dict(data, quantity=quantity, request_id=request_id)
    digest = _fingerprint(normalized)
    prior = session.query(WorkOrderCompletion).filter_by(work_order_id=order.id, request_id=request_id).first()
    if prior:
        if prior.payload_hash != digest:
            raise Conflict('This request_id was already used with different completion data')
        return completion_data(prior)
    _version(order, data['expected_version'])
    if order.status not in {'RELEASED', 'IN_PROGRESS'}:
        raise Conflict('Release the work order before recording production; closed orders cannot produce stock')
    # Serial locks come first: before the product share locks _validate_order
    # takes, and before any stock, container or location lock.
    _lock_completion_serials(session, order, data)
    bom = _validate_order(order)
    done = completed_quantity(order.id)
    if quantity > order.quantity - done:
        raise Conflict('Quantity exceeds the outstanding work-order quantity')
    required = requirements(bom, quantity)
    output = _product(bom.product_id, bom.base_uom_code)
    component_serials = _component_serials(session, data.get('component_serials'), required)
    from Web.engine.receiving.service import _validate_receipt_serials

    # The output's mode is read under its share lock, so FULL output lines and a
    # concurrent switch out of FULL can't interleave.
    output_serials, output_serial_warnings, output_mode = _validate_receipt_serials(
        output, quantity, data.get('serial_numbers'),
    )
    output_container = (data.get('output_container_id') or '').strip() or None
    if output_container:
        _get(Containers, output_container)
    query = session.query(Inventory).filter(
        Inventory.location_id == order.location_id,
        Inventory.owner_id == order.owner_id,
        Inventory.product_id.in_(list(required)),
        Inventory.quantity > 0,
    )
    identities = query.with_entities(Inventory.id, Inventory.container_id, Inventory.lot_id).all()
    hierarchy = _lock_container_contents(session, [r.container_id for r in identities] + [output_container])
    lock_locations(session, [order.location_id])
    assert_location_allows_out(session, order.location_id, operation='consume components')
    assert_location_allows_in(session, order.location_id, operation='produce finished stock')
    known_containers = {c for ids in hierarchy.values() for c in ids}
    lots = {r.lot_id for r in identities if r.lot_id}
    lot_data = data.get('lot') or None
    if lot_data and lot_data.get('lot_code'):
        existing_output_lot = (
            session.query(InventoryLots)
            .filter_by(owner_id=order.owner_id, product_id=output.id, lot_code=lot_data['lot_code'])
            .first()
        )
        if existing_output_lot:
            lots.add(existing_output_lot.id)
    lock_lots(session, lots, nowait=True)
    rows = (
        query.order_by(Inventory.expiry_date.asc().nullslast(), Inventory.creation_date.asc().nullslast(), Inventory.id)
        .with_for_update()
        .populate_existing()
        .all()
    )
    selected, available = [], defaultdict(int)
    wanted = {
        (product_id, serial_rules.serial_key(serial)): serial
        for product_id, serials in component_serials.items()
        for serial in serials
    }
    named_lines = {}  # (product, serial key) -> the eligible serial line consumed by naming it
    unserialised = defaultdict(list)  # Stock of serial-named components a serial can be stamped onto.
    for row in rows:
        if row.container_id and row.container_id not in known_containers or row.lot_id and row.lot_id not in lots:
            raise Conflict('Staged stock changed while starting production; refresh and retry')
        if not is_fulfillable(session, row) or row.expiry_date and row.expiry_date < utc_now().date():
            continue
        if row.container_id and serial_rules.packed_carton_holding(session, row.container_id):
            continue
        product = _product(row.product_id)
        if product.lot_tracked and row.lot_id is None or product.expiry_tracked and row.expiry_date is None:
            continue
        if product.receipt_tracked and row.receipt_id is None:
            continue
        if row.lot_id:
            lot = _get(InventoryLots, row.lot_id)
            if lot.owner_id != order.owner_id or lot.product_id != row.product_id:
                raise Conflict('Component lot identity does not match the stock')
        if row.receipt_id:
            receipt = _get(Receipts, row.receipt_id)
            if receipt.owner_id != order.owner_id or receipt.product_id != row.product_id:
                raise Conflict('Component receipt identity does not match the stock')
        free = max(0, row.quantity - _allocated(row.id))
        # Bare quantities never consume serial lines; removing one names its serial.
        if row.serial_number is not None:
            token = (row.product_id, serial_rules.serial_key(row.serial_number))
            if token in wanted and free == 1:
                named_lines[token] = row
            continue
        if row.product_id in component_serials:
            if free:
                unserialised[row.product_id].append(row)
            continue
        take = min(free, required[row.product_id] - available[row.product_id])
        if take:
            selected.append((row, take))
            available[row.product_id] += take
    stamps = defaultdict(list)  # product -> serials to stamp onto unserialised units, then consume
    for (product_id, key), serial in wanted.items():
        if (product_id, key) in named_lines:
            available[product_id] += 1
            continue
        elsewhere = serial_rules.find_serial_line(session, product_id, serial)
        if elsewhere is not None:
            error = Conflict(
                f'Serial {serial} of {product_id} is on hand at {elsewhere.location_id} and cannot be consumed here; '
                'it must be unallocated stock at the kitting location'
            )
            serial_rules.attach_serial_error(error, serial=serial, product_id=product_id)
            raise error
        stamps[product_id].append(serial)
    for product_id, serials in stamps.items():
        free_units = sum(int(row.quantity) - _allocated(row.id) for row in unserialised[product_id])
        available[product_id] += min(len(serials), free_units)
    shortages = [f'{p}: need {q}, available {available[p]}' for p, q in required.items() if available[p] < q]
    if shortages:
        raise Conflict('Insufficient eligible components at the kitting location: ' + '; '.join(shortages))
    ensure_single_owner_per_product_in_location(
        location_id=order.location_id, product_id=output.id, owner_id=order.owner_id, session=session
    )
    if output_container:
        container = _get(Containers, output_container)
        if container.packing_close or container.planned_outbound_shipment_id:
            raise Conflict('Choose an open production container, not a packed or shipment-assigned container')
        if (
            session.query(Inventory.id)
            .filter(
                Inventory.container_id.in_(known_containers),
                Inventory.quantity != 0,
                Inventory.location_id != order.location_id,
            )
            .first()
        ):
            raise Conflict('Output container hierarchy must be empty or at the kitting location')
    expiry = data.get('expiry_date')
    if isinstance(expiry, str):
        expiry = date.fromisoformat(expiry)
    earliest = min((row.expiry_date for row, _ in selected if row.expiry_date), default=None)
    if earliest:
        if not output.expiry_tracked:
            raise ValueError('Enable expiry tracking on the kit before using expiring components')
        expiry = expiry or earliest
        if expiry > earliest:
            raise ValueError('Kit expiry cannot exceed the earliest consumed component expiry')
    if expiry and expiry < utc_now().date():
        raise ValueError('Finished stock cannot be expired')
    # Input stock is already locked: take any previously undiscovered output lot
    # without waiting to avoid inverse lock order with lot editors.
    if lot_data and output.lot_tracked:
        session.execute(
            text('SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))'),
            {'key': f'production-lot:{order.owner_id}:{output.id}:{lot_data.get("lot_code")}'},
        )
        current = (
            session.query(InventoryLots.id)
            .filter_by(owner_id=order.owner_id, product_id=output.id, lot_code=lot_data.get('lot_code'))
            .first()
        )
        if current and current.id not in lots:
            lock_lots(session, [current.id], nowait=True)
    trace = prepare_receipt_traceability(session, output, owner_id=order.owner_id, lot=lot_data, expiry_date=expiry)
    validate_condition(session, 'GOOD')
    receipt = Receipts(
        id=str(uuid4()),
        product_id=output.id,
        owner_id=order.owner_id,
        quantity=quantity,
        receipt_type='PRODUCTION',
        received_date=utc_now(),
        received_attributes={
            'lot_code': trace['lot'].lot_code if trace['lot'] else None,
            'expiry_date': expiry.isoformat() if expiry else None,
            'attributes': dict(trace['lot'].attributes or {}) if trace['lot'] else {},
            'condition_code': 'GOOD',
            'work_order_id': order.id,
            # Reserved receipt keys, as for any receipt of a serial-recording product.
            **(
                {
                    'serial_numbers': output_serials,
                    'serial_keys': [serial_rules.serial_key(serial) for serial in output_serials],
                    **({'serial_warnings': output_serial_warnings} if output_serial_warnings else {}),
                }
                if output_serials
                else {}
            ),
        },
    )
    session.add(receipt)
    session.flush()
    completion = WorkOrderCompletion(
        work_order_id=order.id,
        quantity=quantity,
        output_receipt_id=receipt.id,
        request_id=request_id,
        payload_hash=digest,
        completed_by=actor,
    )
    session.add(completion)
    session.flush()
    previous = dict(session.info.get('audit_action') or {})
    session.info['inventory_completion_id'] = completion.id
    try:
        set_inventory_audit_action(
            session, change_type='PRODUCTION_CONSUME', change_source='engine.production.complete'
        )
        for row, take in selected:
            row.quantity -= take
        session.flush()
        # Record the decrease before physical retirement clears the location.
        for row, _ in selected:
            if row.quantity == 0:
                retire_inventory_row(session, row)
        session.flush()
        # Serial components: stamp units without a serial (then consume them, as
        # a write-off does), and remove named serial lines, so the audit log
        # records each serial leaving.
        for product_id, serials in stamps.items():
            for serial in serials:
                source = next(
                    (row for row in unserialised[product_id] if int(row.quantity) - _allocated(row.id) > 0), None,
                )
                if source is None:
                    raise Conflict(f'No unallocated {product_id} without a serial is left to take serial {serial}')
                named_lines[(product_id, serial_rules.serial_key(serial))] = serial_rules.stamp_serial(
                    session, source, serial,
                )
        for token in sorted(named_lines):
            serial_rules.remove_serial_line(session, named_lines[token])
        set_inventory_audit_action(session, change_type='PRODUCTION_OUTPUT', change_source='engine.production.complete')
        # FULL finished goods follow the receiving rules: one line per serial.
        line_serials = output_serials if output_mode == serial_rules.SERIAL_CAPTURE_FULL else [None]
        outputs = [
            Inventory(
                product_id=output.id,
                owner_id=order.owner_id,
                quantity=quantity if serial is None else 1,
                location_id=order.location_id,
                container_id=output_container,
                receipt_id=receipt.id,
                lot_id=trace['lot'].id if trace['lot'] else None,
                expiry_date=expiry,
                condition_code='GOOD',
                serial_number=serial,
                creation_date=utc_now(),
                last_moved=utc_now(),
            )
            for serial in line_serials
        ]
        session.add_all(outputs)
        stock = outputs[0]
        session.flush()
        _validate_container_contents_colocated(session, hierarchy)
        audit_totals = {
            (kind, product): int(delta)
            for kind, product, delta in session.query(
                InventoryTransactionLog.change_type,
                func.coalesce(InventoryTransactionLog.to_product_id, InventoryTransactionLog.from_product_id).label(
                    'product'
                ),
                func.sum(InventoryTransactionLog.quantity_change),
            )
            .filter_by(completion_id=completion.id)
            .group_by(InventoryTransactionLog.change_type, 'product')
            .all()
        }
        expected_audit = {('PRODUCTION_CONSUME', p): -q for p, q in required.items()}
        expected_audit[('PRODUCTION_OUTPUT', output.id)] = quantity
        if audit_totals != expected_audit:
            raise Conflict('Production inventory audit is missing or inconsistent; no completion was saved')
        done += quantity
        order.status = 'COMPLETED' if done == order.quantity else 'IN_PROGRESS'
        order.version += 1
        if order.status == 'COMPLETED':
            order.closed_at, order.closed_by = utc_now(), actor
        completion.response = dict(
            id=completion.id,
            work_order_id=order.id,
            quantity=quantity,
            output_receipt_id=receipt.id,
            inventory_id=stock.id,
            completed_quantity=done,
            remaining_quantity=order.quantity - done,
            status=order.status,
            version=order.version,
            completed_at=completion.completed_at.isoformat(),
            completed_by=actor,
            consumed=[
                dict(product_id=p, quantity=q, **({'serial_numbers': component_serials[p]} if p in component_serials else {}))
                for p, q in required.items()
            ],
        )
        if output_serials:
            completion.response.update(
                serial_numbers=output_serials, inventory_ids=[int(row.id) for row in outputs],
            )
        session.flush()
        return completion_data(completion)
    finally:
        session.info.pop('inventory_completion_id', None)
        session.info['audit_action'] = previous
