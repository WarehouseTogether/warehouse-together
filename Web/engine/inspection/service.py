from copy import deepcopy
import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import func
from Web.database import db
from Web.models import (
    ConditionCode,
    InspectionProfiles,
    InspectionProfileSteps,
    InspectionTypes,
    ProductInspectionProfiles,
    Inspections,
    InspectionResults,
    Inventory,
    Products,
    Owners,
    Locations,
    Allocations,
)
from .definition import validate_profile, evaluate, answer_value, code
from Web.engine.allocation_statuses import ACTIVE_ALLOCATION_STATUSES
from Web.engine.inventory.conditions import RECEIPT_HOLD


class InspectionConflict(ValueError):
    pass


def now():
    return datetime.now(timezone.utc)


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def profile_data(profile):
    return {
        'id': profile.id,
        'name': profile.name,
        'description': profile.description,
        'active': profile.active,
        'steps': [
            {
                'step_code': s.step_code,
                'sequence': s.sequence,
                'step_type': s.step_type,
                'label': s.label,
                'configuration': s.configuration,
                'run_when': s.run_when,
            }
            for s in sorted(profile.steps, key=lambda x: x.sequence)
        ],
    }


def save_profile(payload, actor=None):
    data = validate_profile(payload)
    for step in data['steps']:
        cfg = step['configuration']
        if cfg.get('action') == 'SET_CONDITION':
            from Web.engine.inventory.conditions import validate_condition
            from Web.engine.reason_codes import validate_active_reason_code
            validate_condition(db.session, cfg['condition_code'])
            validate_active_reason_code(db.session, cfg['reason_code'])
        if cfg.get('action') == 'MOVE_STOCK' and db.session.get(Locations, cfg['location_id']) is None:
            raise ValueError(f"Unknown destination: {cfg['location_id']}")
    row = db.session.query(InspectionProfiles).filter_by(id=data['id']).with_for_update().first()
    if row is None:
        row = InspectionProfiles(id=data['id'], created_by=actor)
        db.session.add(row)
    row.name, row.description, row.active = data['name'].strip(), data.get('description'), data.get('active', True)
    row.updated_by, row.updated_at = actor, now()
    db.session.flush()
    db.session.query(InspectionProfileSteps).filter_by(inspection_profile_id=row.id).delete(synchronize_session=False)
    db.session.flush()
    for step in data['steps']:
        db.session.add(
            InspectionProfileSteps(
                inspection_profile_id=row.id,
                **{
                    k: step.get(k) for k in ('step_code', 'sequence', 'step_type', 'label', 'configuration', 'run_when')
                },
            )
        )
    db.session.flush()
    db.session.expire(row, ['steps'])
    return profile_data(row)


def resolve_profile(product_id, inspection_type):
    kind = db.session.get(InspectionTypes, inspection_type)
    if kind is None or not kind.active:
        raise ValueError('Inspection type is missing or inactive')
    assignment = db.session.get(ProductInspectionProfiles, (product_id, inspection_type))
    profile_id = assignment.inspection_profile_id if assignment else kind.default_inspection_profile_id
    if not profile_id:
        return None
    profile = db.session.query(InspectionProfiles).filter_by(id=profile_id).with_for_update(read=True).first()
    if not profile or not profile.active:
        raise ValueError('The assigned inspection profile is missing or inactive')
    return validate_profile(profile_data(profile))


def stock_snapshot(stock):
    return {
        'inventory_id': stock.id,
        'product_id': stock.product_id,
        'owner_id': stock.owner_id,
        'quantity': stock.quantity,
        'location_id': stock.location_id,
        'container_id': stock.container_id,
        'receipt_id': stock.receipt_id,
        'lot_id': stock.lot_id,
        'condition_code': getattr(stock, 'condition_code', 'GOOD'),
        'serial_number': getattr(stock, 'serial_number', None),
        'expiry_date': stock.expiry_date.isoformat() if stock.expiry_date else None,
    }


def assert_subject(stock, expected):
    expected = dict(expected)
    expected.setdefault('condition_code', 'GOOD')  # Active attempts before the GOOD backfill.
    expected.setdefault('serial_number', None)  # Active attempts before serial tracking.
    if stock is None or stock_snapshot(stock) != expected:
        raise InspectionConflict(
            'Stock changed since inspection started. Review the goods and cancel/restart this inspection.'
        )


def _hold_receipt(stock):
    from sqlalchemy.dialects.postgresql import insert
    from Web.engine.inventory.conditions import is_fulfillable

    if not is_fulfillable(db.session, stock):
        return  # Preserve existing blocked conditions, e.g. damaged stock.
    hold = db.session.get(ConditionCode, RECEIPT_HOLD)
    if hold is None:
        db.session.execute(insert(ConditionCode).values(
            code=RECEIPT_HOLD, description="Awaiting inspection disposition", allocatable=False,
        ).on_conflict_do_nothing(index_elements=["code"]))
        hold = db.session.get(ConditionCode, RECEIPT_HOLD)
    if not hold.active or hold.allocatable:
        raise ValueError("INSPECTION_HOLD must be active and non-allocatable")
    stock.condition_code = RECEIPT_HOLD


def start(inventory_id, inspection_type, request_key, actor=None, *, receiving=False):
    code(inspection_type, 'Inspection type')
    if not isinstance(request_key, str) or not 1 <= len(request_key) <= 128:
        raise ValueError('A stable request key is required (maximum 128 characters)')
    stock = db.session.query(Inventory).filter_by(id=inventory_id).with_for_update().first()
    if stock is None or (stock.quantity or 0) <= 0:
        raise ValueError('Select an existing positive stock quantity')
    product, owner = db.session.get(Products, stock.product_id), db.session.get(Owners, stock.owner_id)
    if not product or not owner or product.client_id != owner.client_id:
        raise ValueError('Stock product and owner must belong to the same client')
    replay = db.session.query(Inspections).filter_by(owner_id=stock.owner_id, request_key=request_key).first()
    if replay:
        if replay.context != inspection_type or replay.subject_snapshot.get('original', replay.subject_snapshot)['inventory_id'] != inventory_id:
            raise InspectionConflict('Request key has already been used for different goods or inspection type')
        return state(replay)
    active = (
        db.session.query(Inspections)
        .filter(
            Inspections.inventory_id == inventory_id,
            Inspections.context == inspection_type,
            Inspections.status.in_(['PENDING', 'IN_PROGRESS']),
        )
        .first()
    )
    if active:
        return state(active)
    profile = resolve_profile(stock.product_id, inspection_type)
    if profile is None:
        return {'inspection_required': False, 'message': 'No inspection is configured for this product and type.'}
    if receiving:
        _hold_receipt(stock)
    snapshot = stock_snapshot(stock)
    snapshot['base_uom_code'] = product.base_uom_code
    inspection = Inspections(
        inspection_profile_id=profile['id'],
        context=inspection_type,
        product_id=stock.product_id,
        owner_id=stock.owner_id,
        receipt_id=stock.receipt_id,
        inventory_id=stock.id,
        quantity=stock.quantity,
        subject_snapshot=snapshot,
        profile_snapshot=deepcopy(profile),
        request_key=request_key,
        created_by=actor,
    )
    db.session.add(inspection)
    db.session.flush()
    for step in profile['steps']:
        db.session.add(
            InspectionResults(
                inspection_id=inspection.id,
                step_code=step['step_code'],
                sequence=step['sequence'],
                step_type=step['step_type'],
            )
        )
    db.session.flush()
    return state(inspection)


def state(inspection):
    if isinstance(inspection, int):
        inspection = db.session.get(Inspections, inspection)
    if inspection is None:
        raise LookupError('Inspection not found')
    results = (
        db.session.query(InspectionResults)
        .filter_by(inspection_id=inspection.id)
        .order_by(InspectionResults.sequence)
        .all()
    )
    complete_results = {r.step_code: r.result for r in results if r.status == 'COMPLETED'}
    progress = evaluate(inspection.profile_snapshot['steps'], complete_results)
    return {
        'inspection_required': True,
        'id': inspection.id,
        'context': inspection.context,
        'status': inspection.status,
        'revision': inspection.revision,
        'outcome': inspection.outcome,
        'subject': inspection.subject_snapshot,
        'profile': inspection.profile_snapshot,
        'current_step': progress['current_step'] if inspection.status in ('PENDING', 'IN_PROGRESS') else None,
        'can_finish': progress['complete'] and inspection.status in ('PENDING', 'IN_PROGRESS'),
        'results': [
            {
                'step_code': r.step_code,
                'status': 'SKIPPED' if r.step_code in progress['skipped'] else r.status,
                'result': r.result,
                'completed_at': r.completed_at.isoformat() if r.completed_at else None,
                'completed_by': r.completed_by,
                'channel': r.channel,
                'last_error': r.last_error,
            }
            for r in results
        ],
    }


def _apply_condition(inspection, stock, step_code, cfg, value):
    from Web.engine.inventory.conditions import change_condition, validate_condition
    validate_condition(db.session, cfg['condition_code'])
    original = inspection.subject_snapshot.get('original') or deepcopy(inspection.subject_snapshot)
    if stock.condition_code != cfg['condition_code']:
        changed = change_condition(
            stock.id, condition_code=cfg['condition_code'], quantity=inspection.quantity,
            expected_condition_code=stock.condition_code, reason_code=cfg['reason_code'],
            request_id=f'inspection:{inspection.id}:{step_code}', auto_commit=False,
            finishing_inspection_id=inspection.id,
        )
        inspection.inventory_id = changed['inventory_id']
        stock = db.session.get(Inventory, changed['inventory_id'])
        value.update(changed)
    inspection.subject_snapshot = {
        **stock_snapshot(stock), 'base_uom_code': original.get('base_uom_code'), 'original': original,
    }
    value['condition_code'] = cfg['condition_code']


def submit(inspection_id, payload, actor=None, channel='SYSTEM'):
    inspection = db.session.query(Inspections).filter_by(id=inspection_id).with_for_update().first()
    if not inspection:
        raise LookupError('Inspection not found')
    step_code = payload.get('step_code')
    result = db.session.query(InspectionResults).filter_by(inspection_id=inspection_id, step_code=step_code).first()
    key = payload.get('request_key')
    if not isinstance(key, str) or not 1 <= len(key) <= 128:
        raise ValueError('A request key is required')
    digest = fingerprint({k: payload.get(k) for k in ('step_code', 'answer', 'confirm_location')})
    if result and result.result.get('request_key') == key:
        if result.result.get('payload_hash') != digest:
            raise InspectionConflict('Request key was reused with a changed answer')
        return state(inspection)
    if (
        step_code == '__finish__'
        and inspection.status == 'COMPLETED'
        and inspection.subject_snapshot.get('finish_request_key') == key
    ):
        return state(inspection)
    if inspection.status not in ('PENDING', 'IN_PROGRESS'):
        raise InspectionConflict('This inspection is closed')
    if payload.get('revision') != inspection.revision:
        raise InspectionConflict('Inspection has changed; reload and resume the current step')
    progress = state(inspection)
    stock = db.session.query(Inventory).filter_by(id=inspection.inventory_id).with_for_update().first()
    expected = dict(inspection.subject_snapshot)
    expected.pop('base_uom_code', None)
    expected.pop('original', None)
    assert_subject(stock, expected)
    if step_code == '__finish__':
        if not progress['can_finish']:
            raise ValueError('Complete all applicable steps and record one outcome before finishing')
        for step in reversed(progress['results']):
            pending = (step['result'] or {}).get('pending_condition')
            if pending:
                _apply_condition(inspection, stock, step['step_code'], pending, {})
                break
        for row in db.session.query(InspectionResults).filter_by(inspection_id=inspection_id, status='PENDING'):
            row.status = 'SKIPPED'
        inspection.subject_snapshot = {**inspection.subject_snapshot, 'finish_request_key': key}
        inspection.status, inspection.completed_at = 'COMPLETED', now()
    else:
        step = progress['current_step']
        if not step or step['step_code'] != step_code or not result:
            raise InspectionConflict('This is not the current step')
        cfg = step['configuration']
        value = {'request_key': key, 'payload_hash': digest}
        if step['step_type'] == 'QUESTION':
            value['answer'] = answer_value(cfg, payload.get('answer'))
        elif step['step_type'] == 'ACTION':
            if cfg['action'] == 'SET_OUTCOME':
                if inspection.outcome:
                    raise ValueError('More than one outcome applies; cancel and correct the profile')
                inspection.outcome = cfg['outcome']
                value['outcome'] = cfg['outcome']
            elif cfg['action'] == 'SET_CONDITION':
                if stock.condition_code == RECEIPT_HOLD:
                    # Keep inspected goods unavailable until the entire profile finishes.
                    value['pending_condition'] = cfg
                else:
                    _apply_condition(inspection, stock, step_code, cfg, value)
            elif cfg['action'] == 'MOVE_STOCK':
                if payload.get('confirm_location') != cfg['location_id']:
                    raise ValueError('Confirm the configured destination by scanning or entering its location code')
                # Move exactly the inspected row, leaving other contents of a mixed LPN in place.
                # The physical action unpacks selected goods as loose stock at the destination.
                from Web.engine.inventory.service import move_loose

                allocated = (
                    db.session.query(func.coalesce(func.sum(Allocations.quantity), 0))
                    .filter(Allocations.inventory_id == stock.id, Allocations.status.in_(ACTIVE_ALLOCATION_STATUSES))
                    .scalar()
                )
                if allocated:
                    raise ValueError('Allocated stock cannot be moved by inspection')
                moved = move_loose(
                    from_location_id=stock.location_id,
                    product_id=stock.product_id,
                    to_location_id=cfg['location_id'],
                    quantity_to_move=inspection.quantity,
                    owner_id=stock.owner_id,
                    from_container=stock.container_id,
                    to_container=None,
                    inventory_id=stock.id,
                    expected_quantity=inspection.quantity,
                    auto_commit=False,
                    change_source=f'inspection.{inspection.id}.{step_code}',
                )
                if len(moved['moved_inventory_ids']) != 1:
                    raise ValueError('Inspection movement did not produce a single stock row')
                inspection.inventory_id = moved['moved_inventory_ids'][0]
                db.session.flush()
                db.session.expire(stock)
                moved_stock = db.session.get(Inventory, inspection.inventory_id)
                original = inspection.subject_snapshot.get('original') or deepcopy(inspection.subject_snapshot)
                inspection.subject_snapshot = {
                    **stock_snapshot(moved_stock),
                    'base_uom_code': original.get('base_uom_code'),
                    'original': original,
                }
                value.update(moved)
                value['location_id'] = cfg['location_id']
        else:
            value['acknowledged'] = True
        result.result, result.status = value, 'COMPLETED'
        result.completed_by, result.completed_at, result.channel = actor, now(), channel
        result.last_error = None
        inspection.status = 'IN_PROGRESS'
        inspection.started_at = inspection.started_at or now()
    inspection.revision += 1
    db.session.flush()
    return state(inspection)


def cancel(inspection_id, revision, reason):
    row = db.session.query(Inspections).filter_by(id=inspection_id).with_for_update().first()
    if not row:
        raise LookupError('Inspection not found')
    if row.revision != revision or row.status not in ('PENDING', 'IN_PROGRESS'):
        raise InspectionConflict('Inspection changed or is already closed')
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError('A cancellation reason is required')
    row.subject_snapshot = {**row.subject_snapshot, 'cancellation_reason': reason.strip()}
    row.status, row.revision = 'CANCELLED', row.revision + 1
    db.session.flush()
    return state(row)


def seed_types():
    """Install missing baseline types without replacing site defaults."""
    from sqlalchemy.dialects.postgresql import insert

    for key, name in [('INBOUND', 'Inbound'), ('RETURN', 'Returns'), ('QC', 'Quality control'), ('AD_HOC', 'Ad hoc')]:
        db.session.execute(
            insert(InspectionTypes).values(id=key, name=name).on_conflict_do_nothing(index_elements=['id'])
        )
