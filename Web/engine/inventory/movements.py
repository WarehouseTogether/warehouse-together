"""One transaction contract for individual and batch container movements."""

from sqlalchemy.exc import SQLAlchemyError

from Web.database import db
from Web.engine.inventory.service import (
    CONTAINER_MOVE_ALLOCATION_POLICIES,
    DEFAULT_CONTAINER_MOVE_ALLOCATION_POLICY,
    move_container,
)
from Web.engine.journeys.service import assert_container_not_loaded_on_journey


def move_containers(
    container_ids, to_location_id, *, allocation_policy=DEFAULT_CONTAINER_MOVE_ALLOCATION_POLICY,
    mode='atomic', auto_commit=True, change_source='api.containers.movements',
):
    """Atomic batches roll back entirely; best-effort batches commit each root separately.

    A parent and its descendants must not be submitted twice in the same batch.
    The engine locks and revalidates each hierarchy; overlap detection happens
    before that item's transaction is committed, including exploding destinations.
    """
    if not auto_commit and mode != 'atomic':
        raise ValueError('Idempotency-Key requires an atomic container movement')
    if mode not in {'atomic', 'best_effort'}:
        raise ValueError('mode must be atomic or best_effort')
    if allocation_policy not in CONTAINER_MOVE_ALLOCATION_POLICIES:
        raise ValueError('Invalid allocation policy')
    if not container_ids or len(container_ids) > 500 or len(set(container_ids)) != len(container_ids):
        raise ValueError('Supply 1–500 distinct container IDs')
    results, errors, moved_ids = [], [], set()
    try:
        for container_id in container_ids:
            try:
                assert_container_not_loaded_on_journey(container_id)
                details = move_container(
                    container_id, to_location_id, allocation_policy=allocation_policy,
                    change_source=change_source, auto_commit=False,
                )
                hierarchy = set(details.get('moved_container_ids') or [container_id])
                if hierarchy & moved_ids:
                    raise ValueError('A container hierarchy may occur only once in a movement batch')
                if mode == 'best_effort':
                    db.session.commit()
                moved_ids.update(hierarchy)
                results.append({'container_id': container_id, 'status': 'success', 'details': details})
            except (ValueError, SQLAlchemyError) as exc:
                if mode == 'atomic':
                    raise
                db.session.rollback()
                errors.append({
                    'container_id': container_id, 'status': 'error',
                    'message': str(exc) if isinstance(exc, ValueError) else 'Database error; retry this container',
                })
        if mode == 'atomic' and auto_commit:
            db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return {
        'mode': mode, 'allocation_policy': allocation_policy,
        'moved': len(results), 'results': results, 'errors': errors,
    }
