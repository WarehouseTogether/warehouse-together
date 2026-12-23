"""Who does open tasks and in what order: assignment, priority and the shortage policy."""
from Web.database import db
from Web.models import TaskHeader, TaskDetail, AllocationQueue, QueueStatus, User

OPEN_TASK_STATUSES = ('PLANNED', 'RELEASED', 'ASSIGNED', 'IN_PROGRESS', 'IN PROGRESS')


def update_priorities(task_ids, priority, *, expected_priority=None, only_raise=False):
    """Atomically change selected open tasks; caller owns commit/rollback."""
    if not task_ids or len(task_ids) > 1000:
        raise ValueError('Provide between 1 and 1000 task IDs')
    if isinstance(priority, bool) or not isinstance(priority, int) or not 0 <= priority <= 32767:
        raise ValueError('priority must be an integer between 0 and 32767')
    ids = sorted(set(task_ids))
    tasks = TaskHeader.query.filter(TaskHeader.id.in_(ids)).order_by(TaskHeader.id).with_for_update().populate_existing().all()
    if len(tasks) != len(ids):
        raise ValueError('One or more tasks were not found')
    for task in tasks:
        if task.status not in OPEN_TASK_STATUSES:
            raise ValueError(f'Task {task.id} is no longer open')
        if expected_priority is not None and task.priority != expected_priority:
            raise ValueError(f'Task {task.id} priority changed; reload and retry')
    changed = []
    for task in tasks:
        if only_raise and (task.priority or 0) >= priority:
            continue
        changed.append({'task_header_id': task.id, 'task_type': task.task_type, 'reference': task.reference,
                        'old_priority': task.priority, 'new_priority': priority})
        task.priority = priority
    return {'tasks_updated': len(changed), 'updated_tasks': changed, 'target_priority': priority}


def assign_tasks(task_ids, user_id=None):
    """Give open tasks to one person, or back to everyone. Caller owns commit.

    A task someone has started is taken off them: what they already picked stays
    where they put it and the next person carries on from there.
    """
    if not task_ids or len(task_ids) > 1000:
        raise ValueError('Provide between 1 and 1000 task IDs')
    user = None
    if user_id is not None:
        user = db.session.get(User, user_id)
        if user is None or not user.active:
            raise ValueError('Choose an active person')
    ids = sorted(set(task_ids))
    tasks = TaskHeader.query.filter(TaskHeader.id.in_(ids)).order_by(TaskHeader.id).with_for_update().populate_existing().all()
    if len(tasks) != len(ids):
        raise ValueError('One or more tasks were not found')
    for task in tasks:
        if task.status not in OPEN_TASK_STATUSES:
            raise ValueError(f'Task {task.id} is no longer open')
        if task.status == 'PLANNED':
            raise ValueError(f'Task {task.id} is not released yet, or its order is on hold')
        # The trolley and its totes are with the person already picking.
        if task.equipment_id and user_id is not None and task.user_id not in (None, user_id):
            raise ValueError(f'Task {task.id} is on trolley {task.equipment_id}. Return it to the queue first')
    for task in tasks:
        if task.user_id == user_id and task.status not in ('ASSIGNED',):
            continue
        for detail in task.details:
            if str(detail.status).replace(' ', '_') == 'IN_PROGRESS':
                detail.status = 'RELEASED'
        task.status = 'RELEASED'
        task.user_id = user_id
        task.equipment_id = None
        task.assigned_at = None
    name = (user.username or user.email) if user else None
    count = f"{len(tasks)} task{'' if len(tasks) == 1 else 's'}"
    return {'tasks_updated': len(tasks), 'user_id': user_id,
            'message': f'{count} given to {name}' if user else f'{count} back in the queue'}


def reprioritize_failed_allocations(*, target_priority=70, task_types=None, max_tasks=1000):
    """Scheduling policy: raise open work for products whose allocation failed."""
    if not 1 <= max_tasks <= 1000:
        raise ValueError('max_tasks must be between 1 and 1000')
    failed = db.session.query(AllocationQueue.product_id).filter(AllocationQueue.status == QueueStatus.FAILED).distinct()
    task_ids = [row[0] for row in db.session.query(TaskHeader.id).filter(
        TaskHeader.task_type.in_(task_types or ['REPLENISHMENT']),
        TaskHeader.status.in_(OPEN_TASK_STATUSES), TaskHeader.priority < target_priority,
        TaskHeader.id.in_(db.session.query(TaskDetail.task_header_id).filter(TaskDetail.product_id.in_(failed))),
    ).order_by(TaskHeader.id).limit(max_tasks).all()]
    result = update_priorities(task_ids, target_priority, only_raise=True) if task_ids else {'tasks_updated': 0, 'updated_tasks': [], 'target_priority': target_priority}
    result['failed_products'] = [row[0] for row in failed.all()]
    result['message'] = f"Reprioritized {result['tasks_updated']} open tasks"
    return result
