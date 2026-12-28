from flask import request
from flask.views import MethodView
from flask_smorest import Blueprint, abort
from .auth_utils import require_session_or_api_key, require_operational_access
from .fields import WholeQuantity
from marshmallow import Schema, fields, validate, validates_schema, ValidationError
from werkzeug.exceptions import HTTPException
from Web.database import db
from Web.error_text import public_error_text
from Web.engine.allocation.immediate import reallocate_orderlines
from sqlalchemy.exc import SQLAlchemyError
from Web.engine.allocation.allocate_orders import allocate_orders
from Web.models import AllocationQueue, QueueStatus, TaskHeader, TaskDetail, Allocations, Inventory
import logging
from datetime import datetime

from Web.engine.inventory.service import (
    move_allocated as engine_move_allocated,
    merge_inventory_records as engine_merge_inventory_records,
    deallocate_allocation as engine_deallocate_allocation,
    deallocate_container_allocations as engine_deallocate_container_allocations,
    ACTIVE_ALLOCATION_STATUSES,
)

from Web.engine.inventory.unpick import (
    UNPICK_DEMAND_ACTIONS,
    UNPICK_HOLD,
    list_committed_stock as engine_list_committed_stock,
    unpick_allocation as engine_unpick_allocation,
)

logger = logging.getLogger(__name__)

UNPICK_PROCESS_SCRIPTS = ('Picking/unpick_stock.py',)

blp = Blueprint(
    'allocations', 'allocations', url_prefix='/api/allocations',
    description='Allocations API for processing order allocation queue.'
)

class AllocateOrdersSchema(Schema):
    batch_size = WholeQuantity(load_default=100, validate=validate.Range(min=1, max=500))
    allocation_type = fields.Str(load_default=None, allow_none=True)
    allocation_template_id = WholeQuantity(load_default=None, allow_none=True)


class AllocationExecutionSchema(AllocateOrdersSchema):
    max_batches = WholeQuantity(load_default=1, validate=validate.Range(min=1, max=20))
    # Ignored: FAILED rows wait for a stock change, not a timer. Kept for old clients.
    retry_failed = fields.Bool(load_default=False)
    order_ids = fields.List(fields.Str(validate=validate.Length(min=1)), validate=validate.Length(min=1, max=500))
    # The scheduled processor is also the sweep: with these, the run first
    # re-tries FAILED groups with a recorded change or not tried for this long.
    sweep_max_age_minutes = WholeQuantity(load_default=None, allow_none=True, validate=validate.Range(min=1, max=10080))
    sweep_max_groups = WholeQuantity(load_default=200, validate=validate.Range(min=1, max=5000))


class AllocationRequestSchema(Schema):
    order_ids = fields.List(fields.Str(validate=validate.Length(min=1)), validate=validate.Length(min=1, max=500))
    orderline_ids = fields.List(fields.Str(validate=validate.Length(min=1)), validate=validate.Length(min=1, max=500))
    assignment_ids = fields.List(WholeQuantity(validate=validate.Range(min=1)), validate=validate.Length(min=1, max=500))

    @validates_schema
    def validate_selection(self, data, **kwargs):
        if sum(key in data for key in ('order_ids', 'orderline_ids', 'assignment_ids')) != 1:
            raise ValidationError('Provide exactly one of order_ids, orderline_ids or assignment_ids')
    priority = WholeQuantity(load_default=50, validate=validate.Range(min=0, max=32767))
    retry_failed = fields.Bool(load_default=False)
    allocation_template_id = WholeQuantity(load_default=None, allow_none=True)


class AllocationReadParameters(Schema):
    order_id = fields.Str(data_key='filter[order_id]')
    orderline_id = fields.Str(data_key='filter[orderline_id]')
    wave_assignment_id = WholeQuantity(data_key='filter[wave_assignment_id]', validate=validate.Range(min=1))
    status = fields.Str(data_key='filter[status]')
    product_id = fields.Str(data_key='filter[product_id]')
    after_id = WholeQuantity(load_default=0, validate=validate.Range(min=0))
    limit = WholeQuantity(load_default=100, validate=validate.Range(min=1, max=500))


def _execute(data):
    from Web.engine.allocation.requests import execute_queue
    data = dict(data)
    sweep_age = data.pop('sweep_max_age_minutes', None)
    sweep_groups = data.pop('sweep_max_groups', 200)
    try:
        sweep = None
        if sweep_age:
            from Web.engine.allocation.opportunities import drain_allocation_opportunities, sweep_failed_requests
            drain_allocation_opportunities()
            sweep = sweep_failed_requests(max_age_minutes=sweep_age, max_groups=sweep_groups)
            from datetime import timedelta
            from Web.models import utc_now
            from Web.engine.allocation.requests import recover_abandoned_requests
            sweep["recovered"] = recover_abandoned_requests(db.session, utc_now() - timedelta(minutes=30))
            db.session.commit()
            from Web.engine.waves.automation import advance_due_waves
            sweep["waves_advanced"] = advance_due_waves()
        result = execute_queue(**data, processor=allocate_orders)
        if sweep is not None:
            result['sweep'] = sweep
        return result
    except ValueError as error:
        db.session.rollback()
        abort(422, message=str(error))
    except Exception:
        db.session.rollback()
        raise


@blp.route('/executions', methods=['POST'])
class AllocationExecutionResource(MethodView):
    @require_operational_access('inventory_controller', 'supervisor')
    @blp.arguments(AllocationExecutionSchema)
    @blp.response(200)
    def post(self, data):
        """Execute bounded queue batches with explicit failed-row retry semantics.

        Each batch commits independently. Inspect error counts and queue records
        for partial results; has_more indicates that another execution is needed.
        """
        result = _execute(data)
        errors = result['summary_report']['total_errors_encountered']
        result['message'] = 'Allocation execution completed with errors' if errors else 'Allocation execution completed'
        return result, 500 if errors else 200


@blp.route('/requests', methods=['POST'])
class AllocationRequestResource(MethodView):
    @require_operational_access('inventory_controller', 'supervisor')
    @blp.arguments(AllocationRequestSchema)
    @blp.response(202)
    def post(self, data):
        """Queue orders, order lines or wave assignments for allocation, which reserves stock in the background."""
        from Web.engine.allocation.requests import queue_orders
        from Web.engine.lifecycle import recompute_for_orders
        try:
            def create_request():
                result = queue_orders(**data)
                recompute_for_orders(result['order_ids'])
                return {'data': result}
            if request.headers.get('Idempotency-Key'):
                from Web.engine.integration.requests import record_request, request_actor
                result, status, replayed = record_request(db.session, request_actor(),
                    'allocation.request', request.headers['Idempotency-Key'], data, create_request, status_code=202)
                return result, status, {'Idempotency-Replayed': str(replayed).lower()}
            result = create_request()
            db.session.commit()
            return result
        except ValueError as error:
            from Web.engine.integration.requests import RequestConflict
            db.session.rollback()
            abort(409 if isinstance(error, RequestConflict) else 422, message=str(error))
        except Exception:
            db.session.rollback()
            raise


def _allocation_query(model, args):
    from Web.models import Orderlines
    query = model.query.filter(model.id > args['after_id'])
    if args.get('order_id'):
        query = query.filter(model.orderline_id.in_(db.session.query(Orderlines.id).filter(Orderlines.order_id == args['order_id'])))
    if args.get('orderline_id'):
        query = query.filter(model.orderline_id == args['orderline_id'])
    if args.get('wave_assignment_id'):
        query = query.filter(model.wave_assignment_id == args['wave_assignment_id'])
    if args.get('status'):
        statuses = [value.strip().upper() for value in args['status'].split(',')]
        if model is AllocationQueue:
            if any(value not in QueueStatus.__members__ for value in statuses):
                abort(422, message='Unknown allocation queue status')
            statuses = [QueueStatus[value] for value in statuses]
        query = query.filter(model.status.in_(statuses))
    if args.get('product_id'):
        if model is AllocationQueue:
            query = query.filter(model.product_id == args['product_id'])
        else:
            query = query.filter(model.inventory.has(Inventory.product_id == args['product_id']))
    return query.order_by(model.id)


def _row_dict(row, names):
    result = {}
    for name in names:
        value = getattr(row, name, None)
        result[name] = value.name if isinstance(value, QueueStatus) else value.isoformat() if isinstance(value, datetime) else value
    return result


QUEUE_FIELDS = ('id', 'orderline_id', 'wave_assignment_id', 'product_id', 'owner_id', 'requested_quantity', 'allocation_type',
                'allocation_template_id', 'priority', 'status', 'created_at', 'attempt_count', 'last_attempt_at', 'log')
ALLOCATION_FIELDS = ('id', 'inventory_id', 'orderline_id', 'wave_assignment_id', 'quantity', 'status', 'allocation_type',
                     'allocation_queue_id', 'allocation_date', 'last_updated', 'move_type')


@blp.route('/queue')
class AllocationQueueResource(MethodView):
    @require_session_or_api_key
    @blp.arguments(AllocationReadParameters, location='query')
    @blp.response(200)
    def get(self, args):
        rows = _allocation_query(AllocationQueue, args).limit(args['limit'] + 1).all()
        has_more = len(rows) > args['limit']
        rows = rows[:args['limit']]
        return {'data': [_row_dict(row, QUEUE_FIELDS) for row in rows],
                'meta': {'has_more': has_more, 'next_after_id': rows[-1].id if has_more else None}}


@blp.route('/queue/<int:queue_id>')
class AllocationQueueDetailResource(MethodView):
    @require_session_or_api_key
    @blp.response(200)
    def get(self, queue_id):
        row = db.session.get(AllocationQueue, queue_id)
        if row is None:
            abort(404, message='Allocation queue entry not found')
        return {'data': _row_dict(row, QUEUE_FIELDS)}


@blp.route('')
class AllocationListResource(MethodView):
    @require_session_or_api_key
    @blp.arguments(AllocationReadParameters, location='query')
    @blp.response(200)
    def get(self, args):
        rows = _allocation_query(Allocations, args).limit(args['limit'] + 1).all()
        has_more = len(rows) > args['limit']
        rows = rows[:args['limit']]
        return {'data': [_row_dict(row, ALLOCATION_FIELDS) for row in rows],
                'meta': {'has_more': has_more, 'next_after_id': rows[-1].id if has_more else None}}


class RetrySweepSchema(Schema):
    max_age_minutes = WholeQuantity(load_default=60, validate=validate.Range(min=1, max=10080))
    max_groups = WholeQuantity(load_default=200, validate=validate.Range(min=1, max=5000))


@blp.route('/retry-sweep', methods=['POST'])
class AllocationRetrySweepResource(MethodView):
    @require_operational_access('inventory_controller', 'supervisor')
    @blp.arguments(RetrySweepSchema)
    @blp.response(200)
    def post(self, data):
        """Safety net for FAILED requests: probe groups with a recorded change or not tried lately.

        FAILED rows are normally reopened straight after the change that could
        help them (a putaway, move, release, lock lift or rule edit). This
        catches anything those hooks miss. Each product, owner and template
        group is probed with its highest-priority row first, so the cost
        follows the number of groups, not rows.
        """
        from Web.engine.allocation.opportunities import drain_allocation_opportunities, sweep_failed_requests
        try:
            drained = drain_allocation_opportunities()
            report = sweep_failed_requests(**data)
            db.session.commit()
            return {'message': 'Allocation retry sweep completed', 'pending_opportunities': drained, 'sweep': report}
        except Exception:
            db.session.rollback()
            raise


class QueueRowActionSchema(Schema):
    queue_ids = fields.List(WholeQuantity(validate=validate.Range(min=1)), required=True,
                            validate=validate.Length(min=1, max=500))
    reason = fields.Str(load_default=None, allow_none=True, validate=validate.Length(max=300))


def _queue_rows_for_action(queue_ids, statuses):
    return (
        AllocationQueue.query.filter(AllocationQueue.id.in_(queue_ids), AllocationQueue.status.in_(statuses))
        .order_by(AllocationQueue.id).with_for_update(skip_locked=True).all()
    )


def _actor_user_id():
    try:
        from flask_security import current_user
        return int(current_user.id) if getattr(current_user, 'is_authenticated', False) else None
    except Exception:
        return None


def _actor_name():
    try:
        from flask_security import current_user
        return getattr(current_user, 'username', None) or getattr(current_user, 'email', None) or 'a user'
    except Exception:
        return 'a user'


@blp.route('/queue-rows/retry', methods=['POST'])
class AllocationQueueRetryResource(MethodView):
    @require_operational_access('inventory_controller', 'supervisor')
    @blp.arguments(QueueRowActionSchema)
    @blp.response(200)
    def post(self, data):
        """Reopen ERROR, FAILED or HELD requests and allocate them now (Retry / Release).

        A row whose line (and wave assignment) already has another open
        request is closed instead, as that request covers the same demand.
        """
        from Web.engine.allocation.opportunities import _has_other_active_row, _allocate_reopened
        from Web.engine.allocation.requests import reopen_queue_row
        from Web.engine.allocation.allocate_orders import _append_log
        reason = data.get('reason') or f'Retried by {_actor_name()}'
        reopened, closed = [], []
        try:
            for row in _queue_rows_for_action(data['queue_ids'], [QueueStatus.ERROR, QueueStatus.FAILED, QueueStatus.HELD]):
                if _has_other_active_row(db.session, row):
                    row.status = QueueStatus.COMPLETED
                    _append_log(row, f'{reason}: closed, another open request covers this demand')
                    closed.append(row)
                else:
                    action = data.get('reason') or (
                        f'Released from hold by {_actor_name()}' if row.status == QueueStatus.HELD else reason
                    )
                    reopen_queue_row(row, action)
                    reopened.append(row)
            db.session.commit()
            _allocate_reopened(db.session, reopened)
            db.session.commit()
            db.session.expire_all()
            statuses = {row.id: row.status.name for row in AllocationQueue.query.filter(
                AllocationQueue.id.in_([row.id for row in reopened + closed])).all()}
            return {'reopened': [row.id for row in reopened], 'closed': [row.id for row in closed], 'statuses': statuses}
        except Exception:
            db.session.rollback()
            raise


@blp.route('/queue-rows/dismiss', methods=['POST'])
class AllocationQueueDismissResource(MethodView):
    @require_operational_access('inventory_controller', 'supervisor')
    @blp.arguments(QueueRowActionSchema)
    @blp.response(200)
    def post(self, data):
        """Close ERROR, FAILED or HELD requests that no longer need stock."""
        from Web.engine.allocation.allocate_orders import _append_log
        reason = data.get('reason') or f'Dismissed by {_actor_name()}'
        try:
            rows = _queue_rows_for_action(data['queue_ids'], [QueueStatus.ERROR, QueueStatus.FAILED, QueueStatus.HELD])
            for row in rows:
                row.status = QueueStatus.COMPLETED
                _append_log(row, reason)
            db.session.commit()
            return {'dismissed': [row.id for row in rows]}
        except Exception:
            db.session.rollback()
            raise


class RelocateAllocationSchema(Schema):
    to_location_id = fields.Str(required=True, description="Destination location for the allocated stock.")
    to_container_id = fields.Str(required=False, allow_none=True, description="Optional destination container/LPN.")
    quantity = WholeQuantity(required=False, allow_none=True, description="Quantity of the allocation to relocate (default: full allocation quantity).")
    force = fields.Bool(required=False, load_default=False, description="Allow relocating even if tasks are in progress.")
    update_open_tasks = fields.Bool(required=False, load_default=False, description="Update task details only when no open work remains (default: False).")
    reason = fields.Str(required=False, allow_none=True, description="Optional reason/audit note.")


class DeallocateAllocationSchema(Schema):
    status = fields.Str(
        required=False,
        load_default="RELEASED",
        validate=validate.OneOf(["RELEASED", "CANCELLED"]),
        description=(
            "RELEASED: free the stock and hold the line's request until someone releases it "
            "(Allocation Problems page, or POST /api/allocations/queue-rows/retry). "
            "CANCELLED: free the stock and lower the line's fulfilment target by the cancelled quantity."
        ),
    )
    force = fields.Bool(
        required=False,
        load_default=False,
        description="Allow deallocation even when linked to open task details.",
    )
    reason = fields.Str(required=False, allow_none=True, description="Optional reason/audit note.")


class DeallocateContainerSchema(Schema):
    container_id = fields.Str(required=True, description="Container ID (LPN) whose active allocations should be deallocated.")
    status = fields.Str(
        required=False,
        load_default="RELEASED",
        validate=validate.OneOf(["RELEASED", "CANCELLED"]),
        description=(
            "RELEASED: free the stock and hold the line's request until someone releases it "
            "(Allocation Problems page, or POST /api/allocations/queue-rows/retry). "
            "CANCELLED: free the stock and lower the line's fulfilment target by the cancelled quantity."
        ),
    )
    force = fields.Bool(
        required=False,
        load_default=False,
        description="Allow deallocation even when open task details exist.",
    )
    reason = fields.Str(required=False, allow_none=True, description="Optional reason/audit note.")


class SplitAllocationSchema(Schema):
    first_quantity = WholeQuantity(
        required=True,
        description=(
            "Quantity to keep on the original allocation. "
            "The remainder is created as a second allocation."
        ),
    )


@blp.route('/<int:allocation_id>/split', methods=['POST'])
class SplitAllocationResource(MethodView):

    @require_operational_access("inventory_controller", "supervisor")
    @blp.arguments(SplitAllocationSchema)
    @blp.response(200, description="Allocation split successfully.")
    @blp.alt_response(404, description="Allocation not found.")
    @blp.alt_response(409, description="Allocation is not active.")
    @blp.alt_response(422, description="Invalid split request.")
    def post(self, data, allocation_id: int):
        """Split an active allocation into two allocation rows."""
        from Web.engine.allocation.split_allocation import split_allocation as engine_split_allocation

        try:
            first_quantity = int(data["first_quantity"])

            allocation = (
                db.session.query(Allocations)
                .filter(Allocations.id == allocation_id)
                .first()
            )
            if not allocation:
                abort(404, message="Allocation not found")

            if allocation.status not in ACTIVE_ALLOCATION_STATUSES:
                abort(409, message=f"Allocation is not active (status={allocation.status})")

            first_alloc, second_alloc = engine_split_allocation(
                allocation_id=allocation_id,
                first_quantity=first_quantity,
            )
            db.session.commit()

            return {
                "message": "Allocation split successfully",
                "original_allocation": {
                    "id": int(first_alloc.id),
                    "quantity": int(first_alloc.quantity),
                    "status": first_alloc.status,
                    "inventory_id": int(first_alloc.inventory_id),
                    "orderline_id": first_alloc.orderline_id,
                },
                "new_allocation": {
                    "id": int(second_alloc.id),
                    "quantity": int(second_alloc.quantity),
                    "status": second_alloc.status,
                    "inventory_id": int(second_alloc.inventory_id),
                    "orderline_id": second_alloc.orderline_id,
                },
            }, 200
        except HTTPException as e:
            raise e
        except ValueError as e:
            db.session.rollback()
            abort(422, message="Validation failed", errors={"first_quantity": str(e)})
        except SQLAlchemyError as e:
            db.session.rollback()
            abort(500, message="Database error: " + public_error_text(e))
        except Exception as e:
            db.session.rollback()
            abort(400, message=public_error_text(e))


class CommittedStockParameters(Schema):
    container_id = fields.Str(validate=validate.Length(min=1))
    location_id = fields.Str(validate=validate.Length(min=1))

    @validates_schema
    def validate_scope(self, data, **kwargs):
        if ('container_id' in data) == ('location_id' in data):
            raise ValidationError('Provide exactly one of container_id or location_id')


@blp.route('/committed')
class CommittedStockResource(MethodView):
    @require_session_or_api_key
    @blp.arguments(CommittedStockParameters, location='query')
    @blp.response(200)
    def get(self, args):
        """Picked or packed stock in a container (nested ones included), or loose in a location."""
        return {'data': engine_list_committed_stock(**args)}


class UnpickSchema(Schema):
    quantity = WholeQuantity(required=True, validate=validate.Range(min=1))
    to_location_id = fields.Str(required=True, validate=validate.Length(min=1))
    demand_action = fields.Str(
        load_default=UNPICK_HOLD,
        validate=validate.OneOf(UNPICK_DEMAND_ACTIONS),
        metadata={"description": (
            "The order line's demand for these units: HOLD it for a supervisor, REALLOCATE it now, "
            "or CANCEL it (lowers the fulfilment quantity)."
        )},
    )
    reason = fields.Str(load_default=None, allow_none=True, validate=validate.Length(max=150))


@blp.route('/<int:allocation_id>/unpick', methods=['POST'])
class UnpickAllocationResource(MethodView):

    @require_operational_access('inventory_controller', 'supervisor', process_scripts=UNPICK_PROCESS_SCRIPTS)
    @blp.arguments(UnpickSchema)
    @blp.response(200, description="Stock returned to the location and freed from its order.")
    @blp.alt_response(409, description="The stock is not picked, is on a shipment, or is being changed.")
    def post(self, data, allocation_id: int):
        """Return picked or packed units to a location as free stock."""
        from flask import g
        from Web.engine.integration.requests import stock_command
        from Web.engine.inventory.locking import is_lock_contention

        actor = getattr(g, 'audit_actor', {}) or {}
        try:
            result, replayed = stock_command(
                'allocation.unpick', {'allocation_id': allocation_id, **data},
                lambda **options: engine_unpick_allocation(
                    allocation_id, data['quantity'], data['to_location_id'],
                    demand_action=data['demand_action'], reason=data['reason'],
                    changed_by_user_id=actor.get('user_id'), change_source='api.allocations.unpick', **options,
                ),
            )
        except ValueError as error:
            db.session.rollback()
            message = str(error)
            abort(404 if message == 'Allocation not found' else 409, message=message)
        except SQLAlchemyError as error:
            db.session.rollback()
            if not is_lock_contention(error):
                raise
            abort(409, message='This stock is being changed by another operation; try again')
        # Committed: allocate the order line again straight away.
        if not replayed:
            reallocate_orderlines(result.get('requeued_orderline_ids'))
        return {'message': 'Stock unpicked', 'data': result}


@blp.route('/<int:allocation_id>/deallocate', methods=['POST'])
class DeallocateAllocationResource(MethodView):

    @require_operational_access("inventory_controller", "supervisor")
    @blp.arguments(DeallocateAllocationSchema)
    @blp.response(200, description="Allocation deallocated successfully.")
    @blp.alt_response(409, description="Conflict: allocation or tasks in progress.")
    @blp.alt_response(400, description="Invalid input.")
    def post(self, data, allocation_id: int):
        """Deallocate a single active allocation."""
        try:
            status = (data.get("status") or "RELEASED").upper()
            force = bool(data.get("force", False))
            reason = data.get("reason")

            result = engine_deallocate_allocation(
                allocation_id=int(allocation_id),
                status=status,
                force=force,
                reason=reason,
                changed_by_user_id=_actor_user_id(),
            )
            # Committed: allocate the order line again straight away.
            reallocate_orderlines(result.get("requeued_orderline_ids"))

            if reason:
                headers = (
                    db.session.query(TaskHeader)
                    .join(TaskDetail, TaskDetail.task_header_id == TaskHeader.id)
                    .filter(TaskDetail.allocation_id == allocation_id)
                    .all()
                )
                for h in headers:
                    existing = h.notes or ""
                    h.notes = f"{existing}\n[{datetime.utcnow().isoformat()}] Allocation {allocation_id} deallocated: {reason}".strip()
                db.session.commit()

            return {
                "message": "Allocation deallocated successfully",
                "result": result,
            }, 200
        except HTTPException as e:
            raise e
        except ValueError as e:
            db.session.rollback()
            msg = str(e)
            if "not found" in msg.lower():
                abort(404, message=msg)
            if "invalid deallocation status" in msg.lower():
                abort(400, message=msg)
            abort(409, message=msg)
        except SQLAlchemyError as e:
            db.session.rollback()
            abort(500, message="Database error: " + public_error_text(e))
        except Exception as e:
            db.session.rollback()
            abort(400, message=public_error_text(e))


@blp.route('/deallocate-container', methods=['POST'])
class DeallocateContainerResource(MethodView):

    @require_operational_access("inventory_controller", "supervisor")
    @blp.arguments(DeallocateContainerSchema)
    @blp.response(200, description="Container allocations deallocated successfully.")
    @blp.alt_response(409, description="Conflict: open task details exist.")
    @blp.alt_response(400, description="Invalid input.")
    def post(self, data):
        """Deallocate all active allocations linked to inventory rows in a container."""
        try:
            container_id = data["container_id"]
            status = (data.get("status") or "RELEASED").upper()
            force = bool(data.get("force", False))
            reason = data.get("reason")

            result = engine_deallocate_container_allocations(
                container_id=container_id,
                status=status,
                force=force,
                reason=reason,
                changed_by_user_id=_actor_user_id(),
            )
            reallocate_orderlines(result.get("requeued_orderline_ids"))

            if reason and result.get("deallocated_count", 0) > 0:
                allocation_ids = (
                    db.session.query(Allocations.id)
                    .join(Inventory, Allocations.inventory_id == Inventory.id)
                    .filter(Inventory.container_id == container_id)
                    .all()
                )
                allocation_id_values = [int(r[0]) for r in allocation_ids]
                if allocation_id_values:
                    headers = (
                        db.session.query(TaskHeader)
                        .join(TaskDetail, TaskDetail.task_header_id == TaskHeader.id)
                        .filter(TaskDetail.allocation_id.in_(allocation_id_values))
                        .all()
                    )
                    for h in headers:
                        existing = h.notes or ""
                        h.notes = (
                            f"{existing}\n[{datetime.utcnow().isoformat()}] "
                            f"Container {container_id} allocations deallocated: {reason}"
                        ).strip()
                    db.session.commit()

            return {
                "message": "Container allocations deallocated successfully",
                "result": result,
            }, 200
        except HTTPException as e:
            raise e
        except ValueError as e:
            db.session.rollback()
            msg = str(e)
            if "invalid deallocation status" in msg.lower():
                abort(400, message=msg)
            abort(409, message=msg)
        except SQLAlchemyError as e:
            db.session.rollback()
            abort(500, message="Database error: " + public_error_text(e))
        except Exception as e:
            db.session.rollback()
            abort(400, message=public_error_text(e))


@blp.route('/<int:allocation_id>/relocate', methods=['POST'])
class RelocateAllocationResource(MethodView):

    @require_operational_access("inventory_controller", "supervisor")
    @blp.arguments(RelocateAllocationSchema)
    @blp.response(200, description="Allocation relocated successfully.")
    @blp.alt_response(409, description="Conflict: allocation/tasks in progress.")
    @blp.alt_response(400, description="Invalid input.")
    def post(self, data, allocation_id: int):
        """
        Relocate reserved (allocated) stock to a new location/container.

        This is intentionally guarded:
        - By default, blocks moving allocations with in-progress work.
        - When allowed, moves the allocated quantity physically and re-points the Allocation to the moved inventory row.
        - Optionally updates not-started TaskDetails so handhelds/operators are directed to the new source.
        """
        try:
            force = bool(data.get("force", False))
            update_open_tasks = bool(data.get("update_open_tasks", False))
            to_location_id = data["to_location_id"]
            to_container_id = data.get("to_container_id")
            reason = data.get("reason")

            # Lock allocation row for consistent checks
            alloc = (
                db.session.query(Allocations)
                .with_for_update()
                .filter(Allocations.id == allocation_id)
                .first()
            )
            if not alloc:
                abort(404, message="Allocation not found")

            if alloc.status not in ACTIVE_ALLOCATION_STATUSES:
                abort(409, message=f"Allocation is not active (status={alloc.status})")

            # Guard: don't relocate if there is in-progress work against this allocation unless forced
            in_progress = (
                db.session.query(TaskDetail.id)
                .join(TaskHeader, TaskDetail.task_header_id == TaskHeader.id)
                .filter(
                    TaskDetail.allocation_id == allocation_id,
                    (
                        TaskHeader.status.in_(["IN_PROGRESS", "IN PROGRESS"])
                        | TaskDetail.status.in_(["IN_PROGRESS", "IN PROGRESS", "PARTIAL"])
                    ),
                )
                .first()
                is not None
            )
            if in_progress and not force:
                abort(409, message="Allocation has in-progress tasks; use force=true to relocate")

            qty = data.get("quantity")
            if qty is None:
                qty = int(alloc.quantity)
            source_location_id = alloc.inventory.location_id

            move_result = engine_move_allocated(
                allocation_id=int(allocation_id),
                quantity_to_move=int(qty),
                to_location_id=to_location_id,
                to_container=to_container_id,
                change_source='api.allocations.relocate',
                reason_code=reason,
                auto_commit=False,
            )

            # Optionally re-point task details, but only when no open work remains.
            if update_open_tasks:
                dest_row = (
                    db.session.query(Inventory)
                    .filter(Inventory.id == move_result["moved_inventory_id"])
                    .first()
                )
                if dest_row:
                    open_details = (
                        db.session.query(TaskDetail.id)
                        .filter(
                            TaskDetail.allocation_id == allocation_id,
                            TaskDetail.status.notin_(["COMPLETE", "CANCELLED", "SHORT"]),
                        )
                        .first()
                        is not None
                    )
                    if open_details and not force:
                        abort(409, message="Open task details exist for this allocation; cannot repoint unless force=true")

                    # Only update completed/cancelled/short details (safe no-op for future dispatch).
                    details_to_update = (
                        db.session.query(TaskDetail)
                        .filter(
                            TaskDetail.allocation_id == allocation_id,
                            TaskDetail.status.in_(["COMPLETE", "CANCELLED", "SHORT"]),
                        )
                        .all()
                    )
                    for d in details_to_update:
                        d.from_location_id = dest_row.location_id
                        d.from_container_id = dest_row.container_id
                    updated = len(details_to_update)
                else:
                    updated = 0
            else:
                updated = 0

            # Lightweight audit trail: append to any related task header notes if present (optional).
            if reason:
                # Attach the note to any headers that reference this allocation (without forcing a schema change).
                headers = (
                    db.session.query(TaskHeader)
                    .join(TaskDetail, TaskDetail.task_header_id == TaskHeader.id)
                    .filter(TaskDetail.allocation_id == allocation_id)
                    .all()
                )
                for h in headers:
                    existing = h.notes or ""
                    h.notes = f"{existing}\n[{datetime.utcnow().isoformat()}] Allocation {allocation_id} relocated: {reason}".strip()
            for location_id in {source_location_id, to_location_id}:
                engine_merge_inventory_records(
                    location_id,
                    change_source='api.allocations.relocate.merge',
                    auto_commit=False,
                )
            db.session.commit()

            return {
                "message": "Allocation relocated successfully",
                "move_result": move_result,
                "tasks_repointed": int(updated),
            }, 200

        except HTTPException as e:
            raise e
        except Exception as e:
            db.session.rollback()
            abort(400, message=public_error_text(e))
 
