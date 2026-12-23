"""Stock conditions: eligibility and atomic, retry-safe quantity changes."""

import hashlib
import json
import re

from sqlalchemy import func, text

from Web.audit import set_inventory_audit_action
from Web.database import db
from Web.engine.quantities import whole_quantity
from Web.engine.reason_codes import validate_active_reason_code
from Web.models import Allocations, ConditionCode, Inventory, InventoryTransactionLog, TaskDetail
from Web.engine.allocation_statuses import ACTIVE_ALLOCATION_STATUSES


RECEIPT_HOLD = "INSPECTION_HOLD"


def normalize_condition(value):
    code = str(value or '').strip().upper()
    if not re.fullmatch(r'[A-Z0-9_]{1,30}', code):
        raise ValueError('Enter a valid condition code (uppercase letters, digits or underscores)')
    return code


def validate_condition(session, value, *, active=True):
    code = normalize_condition(value)
    condition = session.query(ConditionCode).filter_by(code=code).with_for_update(read=True).populate_existing().first()
    if condition is None or (active and not condition.active):
        raise ValueError(f'Condition code {code} is missing or inactive')
    return code


def is_fulfillable(session, stock):
    code = getattr(stock, 'condition_code', None)
    # GOOD's behaviour is fixed by the configuration guard.
    if code == 'GOOD':
        return True
    condition = session.query(ConditionCode).filter_by(code=code).populate_existing().first() if code else None
    return bool(condition is not None and condition.allocatable)


def assert_fulfillable(session, stock, *, operation='use stock for fulfilment'):
    if not is_fulfillable(session, stock):
        raise ValueError(f'Cannot {operation}: inventory {stock.id} has blocked condition {stock.condition_code}')


def _result(entries):
    source = next(entry for entry in entries if entry.event_type == 'UPDATE')
    destination = next((entry for entry in entries if entry.event_type == 'INSERT'), source)
    return {
        'source_inventory_id': source.inventory_id,
        'inventory_id': destination.inventory_id,
        'quantity': (destination.new_row['quantity'] if destination is not source else source.old_row['quantity']),
        'from_condition_code': source.old_row['condition_code'],
        'condition_code': destination.new_row['condition_code'],
        'remaining_quantity': source.new_row['quantity'] if destination is not source else 0,
    }


def change_condition(
    inventory_id, *, condition_code, quantity, expected_condition_code, reason_code, request_id, auto_commit=True,
    finishing_inspection_id=None,
):
    """Change one line or its unallocated portion; committed retries use audit snapshots.

    No reservation is transferred by this operation. Whole-line blocks retain
    reservations so existing work is stopped by the shared eligibility check.
    """
    session = db.session
    quantity = whole_quantity(quantity, 'quantity')
    if quantity <= 0:
        raise ValueError('quantity must be positive')
    target = normalize_condition(condition_code)
    expected = normalize_condition(expected_condition_code)
    if target == expected:
        raise ValueError('Choose a different condition')
    if not re.fullmatch(r'[A-Za-z0-9._:-]{1,128}', str(request_id or '')):
        raise ValueError('A request_id of 1–128 letters, digits, dots, colons, underscores or hyphens is required')
    reason = str(reason_code or '').strip().upper()
    key = 'condition:' + hashlib.sha256(f'{inventory_id}:{request_id}'.encode()).hexdigest()
    fingerprint = (
        'engine.inventory.condition:'
        + hashlib.sha256(
            json.dumps(
                [int(inventory_id), target, quantity, expected, reason],
                separators=(',', ':'),
            ).encode()
        ).hexdigest()
    )
    prior_request = session.info.get('inventory_request_id')
    try:
        # Serialize the logical request even if its original inventory row has
        # subsequently been merged or shipped and removed.
        session.execute(text('SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))'), {'key': key})

        def history():
            return (
                session.query(InventoryTransactionLog)
                .filter_by(
                    request_id=key,
                    change_type='CONDITION_CHANGE',
                )
                .order_by(InventoryTransactionLog.id)
                .all()
            )

        prior = history()
        if prior:
            if any(entry.change_source != fingerprint for entry in prior):
                raise ValueError('This request_id was already used with different condition-change data')
            result = _result(prior)
        else:
            validate_active_reason_code(session, reason)
            validate_condition(session, target)
            from Web.engine.inventory.locking import lock_locations, lock_lots
            from Web.engine.inventory.service import _lock_container_contents

            identity = (
                session.query(Inventory.location_id, Inventory.container_id, Inventory.quantity)
                .filter_by(id=inventory_id)
                .first()
            )
            if identity is None:
                raise ValueError('Inventory row not found')
            from Web.engine.allocation.opportunities import register_allocation_opportunity
            register_allocation_opportunity(
                session, f'Stock condition changed to {target} in {identity.location_id}',
                location_ids=[identity.location_id],
            )
            # Splits add a stock layer: serialize with container content writers
            # and counts (location before inventory), preserving normal lock order.
            splitting = quantity < int(identity.quantity or 0)
            if splitting:
                _lock_container_contents(session, [identity.container_id], nowait=not auto_commit)
            lock_locations(session, [identity.location_id], nowait=not auto_commit)
            row = session.query(Inventory).filter_by(id=inventory_id).with_for_update().populate_existing().first()
            if row is not None and (
                row.location_id != identity.location_id
                or row.container_id != identity.container_id
                or (quantity < row.quantity and not splitting)
            ):
                raise ValueError('Stock moved or changed; refresh and try again')
            if row is None:
                raise ValueError('Inventory row not found')
            if row.condition_code != expected:
                raise ValueError('Stock condition changed; refresh and try again')
            if expected == RECEIPT_HOLD:
                from Web.models import Inspections
                active = session.query(Inspections.id).filter(
                    Inspections.inventory_id == inventory_id, Inspections.status.in_(["PENDING", "IN_PROGRESS"]),
                )
                if finishing_inspection_id is not None:
                    active = active.filter(Inspections.id != finishing_inspection_id)
                if active.first():
                    raise ValueError("Finish the inspection before changing the stock condition")
            if quantity > int(row.quantity or 0):
                raise ValueError('quantity exceeds the inventory line quantity')
            set_inventory_audit_action(
                session, change_type='CONDITION_CHANGE', change_source=fingerprint, reason_code=reason
            )
            session.info['inventory_request_id'] = key
            if quantity == row.quantity:
                row.condition_code = target
            else:
                # Lot edits update all stock layers. Serialize a new layer with
                # those editors without waiting in reverse inventory/lot order.
                lock_lots(session, [row.lot_id], nowait=True)
                allocated = (
                    session.query(func.coalesce(func.sum(Allocations.quantity), 0))
                    .filter(
                        Allocations.inventory_id == row.id,
                        Allocations.status.in_(ACTIVE_ALLOCATION_STATUSES),
                    )
                    .scalar()
                    or 0
                )
                open_work = (
                    session.query(TaskDetail.id)
                    .join(
                        Allocations,
                        TaskDetail.allocation_id == Allocations.id,
                    )
                    .filter(
                        Allocations.inventory_id == row.id, TaskDetail.status.notin_(['COMPLETE', 'CANCELLED', 'SHORT'])
                    )
                    .first()
                )
                if quantity > row.quantity - int(allocated) or open_work:
                    raise ValueError(
                        'Partial condition change overlaps reserved stock or open work; block the whole line first'
                    )
                values = {
                    column.key: getattr(row, column.key) for column in Inventory.__table__.columns if column.key != 'id'
                }
                values.update(quantity=quantity, condition_code=target)
                session.add(Inventory(**values))
                row.quantity -= quantity
            session.flush()
            entries = history()
            if not entries:
                raise ValueError('Inventory audit is not installed; condition change was not saved')
            result = _result(entries)
        if auto_commit:
            session.commit()
        return result
    except Exception:
        session.rollback()
        raise
    finally:
        if prior_request is None:
            session.info.pop('inventory_request_id', None)
        else:
            session.info['inventory_request_id'] = prior_request
