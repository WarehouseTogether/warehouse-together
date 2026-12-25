from .fields import WholeQuantity
from flask import current_app, g, request
from flask.views import MethodView
from flask_smorest import Blueprint, abort
from werkzeug.exceptions import HTTPException
from sqlalchemy.orm import joinedload, aliased
from sqlalchemy import nulls_last, func, text, case, or_, and_
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import marshmallow as ma
from marshmallow import fields

from Web.database import db
from Web.error_text import public_error_text
from Web.permissions import effective_role_names
from Web.models import (
    TaskHeader, TaskDetail, Inventory, Locations, Equipment, User,
    Containers, ContainerTypes, SequenceRegistry, Allocations, Products, Orderlines, Orders,
    OutboundShipments,
    AreaZones, WaveOrderlines, Waves,
)
from Web.engine.inventory.service import ACTIVE_ALLOCATION_STATUSES
from Web.engine.tasks.service import (
    complete_pick_step,
    complete_pick_steps_batch,
    short_pick_step,
    finalize_task_header,
    _existing_short_reallocation_result,
    assert_task_wave_released,
    lock_pick_commitments,
)
from Web.engine.waves.demand import lock_line_commitments
from Web.engine.reason_codes import validate_active_reason_code, REASON_CODE_TYPE_SHORT_PICK
from .auth_utils import require_session_or_api_key, require_operational_access, check_operational_access
from Web.api.schemas import (
    TaskCommandDetailSchema,
    TaskHeaderSchema,
    TaskHeaderPaginationParameters,
    TaskDetailSchema,
    TaskDetailPaginationParameters,
    TaskNextWorkParameters,
    TaskClaimSchema,
    TaskReleaseSchema,
    TaskStepCompleteSchema,
    TaskBatchCompleteSchema,
    TaskCreateHeaderSchema,
    wrap_schema_data,
    wrap_schema_list
)

blp = Blueprint(
    'tasks', 'tasks', url_prefix='/api',
    description='Tasks API supporting headers, details (steps), and dispatching.'
)

# Envelopes for Swagger and AI documentation
TaskHeaderEnvelope = wrap_schema_data(TaskHeaderSchema)
TaskHeaderListEnvelope = wrap_schema_list(TaskHeaderSchema)
TaskDetailEnvelope = wrap_schema_data(TaskDetailSchema)
TaskDetailListEnvelope = wrap_schema_list(TaskDetailSchema)

def wrap_data(data):
    return {"data": data}

def wrap_list(data, meta):
    return {"data": data, "meta": meta}

def get_pagination_meta(total, page_number, page_size):
    total_pages = (total + page_size - 1) // page_size
    return {
        "page": {
            "total": total,
            "total_pages": total_pages,
            "page": page_number,
            "page_size": page_size,
            "next_page": page_number + 1 if page_number < total_pages else None,
            "previous_page": page_number - 1 if page_number > 1 else None
        }
    }

MOVE_TASK_TYPES = {"PICK", "REPLENISHMENT", "MOVE"}
HEADER_ALLOWED_STATUSES = {"PLANNED", "RELEASED", "ASSIGNED", "IN_PROGRESS", "COMPLETE", "CANCELLED"}
DETAIL_ALLOWED_STATUSES = {"PLANNED", "RELEASED", "ASSIGNED", "IN_PROGRESS", "PARTIAL", "COMPLETE", "CANCELLED", "SHORT"}
IN_PROGRESS_STATUS_VALUES = {"IN_PROGRESS", "IN PROGRESS"}

PICK_EXECUTION_PROCESS_SCRIPTS = (
    "Picking/Container_Picking.py", "Picking/bulk_picking.py", "Picking/full_pallet_picking.py",
)
PICKING_PROCESS_SCRIPTS = (*PICK_EXECUTION_PROCESS_SCRIPTS, "Picking/trolley_scan_and_link_containers.py")
TASK_PROCESS_SCRIPTS = (*PICKING_PROCESS_SCRIPTS, "Move/single_step_replen.py", "Stock/location_count.py")
task_operation_required = require_operational_access(
    "picker", "replenisher", "inventory_controller", "supervisor",
    process_scripts=TASK_PROCESS_SCRIPTS,
)


def _check_task_access(task_type, *, executing=False):
    """Use the persisted task type, not a caller-supplied role or user id."""
    task_type = str(task_type or "").strip().upper()
    if task_type == "PICK":
        check_operational_access(
            "picker", "supervisor",
            process_scripts=PICK_EXECUTION_PROCESS_SCRIPTS if executing else PICKING_PROCESS_SCRIPTS,
        )
    elif task_type == "REPLENISHMENT":
        check_operational_access(
            "replenisher", "inventory_controller", "supervisor",
            process_scripts=("Move/single_step_replen.py",),
        )
    elif task_type in {"COUNT", "COUNT_CHECK"}:
        check_operational_access(
            "inventory_controller", "supervisor",
            process_scripts=() if executing else ("Stock/location_count.py",),
        )
    elif task_type == "MOVE":
        check_operational_access("operative", "inventory_controller", "supervisor")
    else:
        check_operational_access("inventory_controller", "supervisor")


def _task_supervisor():
    if getattr(g, "api_key_name", None) and not (getattr(g, "audit_actor", {}) or {}).get("user_id"):
        return True
    actor_id = (getattr(g, "audit_actor", {}) or {}).get("user_id")
    actor = db.session.get(User, actor_id) if actor_id is not None else None
    return bool(actor and actor.active and {"admin", "supervisor"}.intersection(
        effective_role_names(role.name for role in actor.roles)
    ))


def _task_actor_id(requested_user_id=None, *, assigning=False):
    """Interactive callers act as themselves; integration keys keep their actor contract."""
    actor_id = (getattr(g, "audit_actor", {}) or {}).get("user_id")
    if actor_id is not None:
        if requested_user_id is not None and int(requested_user_id) != int(actor_id):
            if assigning and _task_supervisor():
                return int(requested_user_id)
            abort(403, message="user_id must match the authenticated operator")
        return int(actor_id)
    if getattr(g, "api_key_name", None):
        return requested_user_id
    abort(401, message="Authenticated task operator is required")


def _dispatch_user_id(requested_user_id=None):
    """The operator work is dispatched for: the filter, else the authenticated user."""
    if requested_user_id is not None:
        return int(requested_user_id)
    actor_id = (getattr(g, "audit_actor", {}) or {}).get("user_id")
    return int(actor_id) if actor_id is not None else None


def _is_pick_shortage(reason_code, requested=False):
    normalized = str(reason_code or "").strip().upper()
    if not normalized:
        return requested
    # Legacy handsets send descriptive SHORT: text rather than a catalog code.
    if normalized.startswith("SHORT"):
        return True
    validate_active_reason_code(db.session, normalized, type_code=REASON_CODE_TYPE_SHORT_PICK)
    return True

def _normalize_status(status_value, default_status, allowed_statuses):
    value = default_status if status_value is None else str(status_value).strip().upper().replace(" ", "_")
    if value not in allowed_statuses:
        return None
    return value

def _expand_status_filters(statuses):
    if not statuses:
        return None
    expanded = []
    for status in statuses:
        normalized = str(status).strip().upper().replace(" ", "_")
        if normalized == "IN_PROGRESS":
            expanded.extend(["IN_PROGRESS", "IN PROGRESS"])
        else:
            expanded.append(normalized)
    return list(dict.fromkeys(expanded))

def _is_in_progress_status(status_value):
    return (status_value or "").strip().upper() in IN_PROGRESS_STATUS_VALUES

def _format_sequence_value(value, prefix, suffix, pad_width, pad_char):
    numeric_str = str(value).rjust(pad_width, pad_char) if pad_width > 0 else str(value)
    return f"{prefix}{numeric_str}{suffix}"

def _generate_container_id(sequence_code):
    sequence = SequenceRegistry.query.filter_by(code=sequence_code).first()
    if not sequence:
        raise ValueError(f"Sequence '{sequence_code}' not found")
    if not sequence.is_active:
        raise ValueError(f"Sequence '{sequence_code}' is inactive")

    next_sql = f'SELECT nextval(\'"{sequence.db_schema}"."{sequence.db_sequence_name}"\') AS v'
    value = db.session.execute(text(next_sql)).scalar()
    if value is None:
        raise ValueError(f"No value generated from sequence '{sequence_code}'")

    return _format_sequence_value(value, sequence.prefix, sequence.suffix, sequence.pad_width, sequence.pad_char)

def _ensure_container_row(
    container_id,
    type_id=None,
    planned_outbound_shipment_id=None,
    assignment_source=None,
):
    if not container_id:
        return

    existing = Containers.query.get(container_id)
    if existing:
        if type_id:
            if existing.type_id and existing.type_id != type_id:
                raise ValueError(
                    f"Container '{container_id}' exists with type '{existing.type_id}', cannot use '{type_id}'"
                )
            if not existing.type_id:
                existing.type_id = type_id
        if planned_outbound_shipment_id:
            if existing.parent_container_id:
                raise ValueError("Planned outbound shipment can only be assigned to a root container")
            if existing.planned_outbound_shipment_id not in {None, planned_outbound_shipment_id}:
                raise ValueError(
                    f"Container '{container_id}' is already planned to outbound shipment "
                    f"'{existing.planned_outbound_shipment_id}'"
                )
            if existing.planned_outbound_shipment_id != planned_outbound_shipment_id:
                existing.planned_outbound_shipment_id = planned_outbound_shipment_id
                existing.shipment_assignment_source = assignment_source
                existing.shipment_assigned_at = datetime.now(timezone.utc)
                existing.version = int(existing.version or 1) + 1
        return

    if type_id and not ContainerTypes.query.get(type_id):
        raise ValueError(f"Container type '{type_id}' does not exist")

    db.session.add(
        Containers(
            id=container_id,
            type_id=type_id,
            planned_outbound_shipment_id=planned_outbound_shipment_id,
            shipment_assignment_source=assignment_source if planned_outbound_shipment_id else None,
            shipment_assigned_at=datetime.now(timezone.utc) if planned_outbound_shipment_id else None,
        )
    )


def _get_task_detail_effective_source(detail):
    allocation = getattr(detail, "allocation", None)
    inventory = getattr(allocation, "inventory", None) if allocation is not None else None
    if inventory is not None:
        return inventory.location_id, inventory.container_id
    return detail.from_location_id, detail.from_container_id


def _apply_task_detail_source_joins(query):
    allocation_alias = aliased(Allocations)
    inventory_alias = aliased(Inventory)
    allocation_location_alias = aliased(Locations)
    stored_location_alias = aliased(Locations)

    query = (
        query.outerjoin(allocation_alias, TaskDetail.allocation_id == allocation_alias.id)
        .outerjoin(inventory_alias, allocation_alias.inventory_id == inventory_alias.id)
        .outerjoin(allocation_location_alias, inventory_alias.location_id == allocation_location_alias.id)
        .outerjoin(stored_location_alias, TaskDetail.from_location_id == stored_location_alias.id)
    )

    effective_from_location_id = func.coalesce(
        inventory_alias.location_id,
        TaskDetail.from_location_id,
    )
    effective_sort_sequence = func.coalesce(
        allocation_location_alias.sort_sequence,
        stored_location_alias.sort_sequence,
    )

    return query, effective_from_location_id, effective_sort_sequence


def _apply_task_detail_area_filter(query, effective_from_location_id, area_id):
    normalized_area_id = str(area_id or "").strip()
    if not normalized_area_id:
        return query

    area_location_ids = (
        db.session.query(Locations.id)
        .join(AreaZones, AreaZones.zone_id == Locations.zone_id)
        .filter(AreaZones.area_id == normalized_area_id)
    )
    return query.filter(effective_from_location_id.in_(area_location_ids))


def _apply_start_location_walk_order(ordering, effective_sort_sequence, start_from_location_id):
    normalized_location_id = str(start_from_location_id or "").strip()
    if not normalized_location_id:
        return ordering

    start_sort_sequence = (
        db.session.query(Locations.sort_sequence)
        .filter(Locations.id == normalized_location_id)
        .scalar()
    )
    if start_sort_sequence is None:
        return ordering

    return [
        case(
            (effective_sort_sequence >= start_sort_sequence, 0),
            else_=1,
        ).asc(),
        nulls_last(effective_sort_sequence.asc()),
        TaskHeader.priority.desc(),
        TaskDetail.sequence.asc(),
        TaskDetail.id.asc(),
    ]

@blp.route('/tasks')
class TaskHeaderListView(MethodView):

    @require_session_or_api_key
    @blp.arguments(TaskHeaderPaginationParameters, location='query')
    @blp.response(200, TaskHeaderListEnvelope)
    def get(self, args):
        """List task headers with extensive filtering and sorting"""
        page_number = args.get('page_number', 1)
        page_size = args.get('page_size', 50)
        statuses = args.get('status')
        task_types = args.get('task_type')
        task_subtypes = args.get('task_subtype')
        user_id = args.get('user_id')
        equipment_id = args.get('equipment_id')
        container_id = args.get('container_id')
        priority_min = args.get('priority_min')
        priority_max = args.get('priority_max')
        reference = args.get('reference')
        reference_like = args.get('reference_like')
        sort = args.get('sort', '-priority,creation_date')
        include = args.get('include', '')

        query = TaskHeader.query
        if args.get("wave_id") is not None:
            query = query.filter(TaskHeader.wave_id == args["wave_id"])
        statuses = _expand_status_filters(statuses)

        if statuses:
            query = query.filter(TaskHeader.status.in_(statuses))
        if task_types:
            query = query.filter(TaskHeader.task_type.in_(task_types))
        if task_subtypes:
            query = query.filter(TaskHeader.task_subtype.in_(task_subtypes))
        if user_id:
            query = query.filter(TaskHeader.user_id == user_id)
        if equipment_id:
            query = query.filter(TaskHeader.equipment_id == equipment_id)
        if container_id:
            query = query.filter(TaskHeader.container_id == container_id)
        if priority_min is not None:
            query = query.filter(TaskHeader.priority >= priority_min)
        if priority_max is not None:
            query = query.filter(TaskHeader.priority <= priority_max)
        if reference:
            query = query.filter(TaskHeader.reference == reference)
        if reference_like:
            query = query.filter(TaskHeader.reference.ilike(f'%{reference_like}%'))

        # Include details
        if 'details' in include.split(','):
            query = query.options(
                joinedload(TaskHeader.details)
                .joinedload(TaskDetail.allocation)
                .joinedload(Allocations.inventory)
                .joinedload(Inventory.location),
                joinedload(TaskHeader.details).joinedload(TaskDetail.from_location),
            )

        # Sorting
        allowed_sort_fields = {
            'priority': TaskHeader.priority,
            '-priority': TaskHeader.priority.desc(),
            'creation_date': TaskHeader.creation_date,
            '-creation_date': TaskHeader.creation_date.desc(),
            'assigned_at': TaskHeader.assigned_at,
            '-assigned_at': TaskHeader.assigned_at.desc(),
            'status': TaskHeader.status,
            '-status': TaskHeader.status.desc()
        }
        
        for sort_part in sort.split(','):
            if sort_part in allowed_sort_fields:
                query = query.order_by(allowed_sort_fields[sort_part])

        total = query.count()
        paginated_headers = query.limit(page_size).offset((page_number - 1) * page_size).all()

        meta = get_pagination_meta(total, page_number, page_size)

        return wrap_list(paginated_headers, meta)

    @require_operational_access("inventory_controller", "supervisor")
    @blp.arguments(TaskCreateHeaderSchema)
    @blp.response(201, TaskHeaderEnvelope)
    def post(self, task_data):
        """
        Create a task header and details in a single request.

        Container behavior:
        - `container.generate=true`: generate a container ID from `container.sequence_code`.
        - `container.id`: use an explicit provided container ID.
        - no `container` and no `container_id`: create the task with no header container assignment.

        Allocation linkage:
        - Each detail may include `allocation_id`.
        - When provided, allocation-backed fields are validated and defaulted from allocation inventory/orderline.

        Example payloads:
        1) Generated container:
        {
          "task_type": "PICK",
          "task_subtype": "ORDER_PICK",
          "reference": "ORD-1001",
          "status": "RELEASED",
          "priority": 70,
          "container": {
            "generate": true,
            "sequence_code": "ContainerLpn",
            "type_id": "TOTE"
          },
          "details": [
            {
              "allocation_id": 12345,
              "to_location_id": "PACK-01"
            }
          ]
        }

        2) Provided container:
        {
          "task_type": "PICK",
          "reference": "ORD-1002",
          "container": {
            "id": "LPN-0009123",
            "type_id": "TOTE"
          },
          "details": [
            {
              "allocation_id": 12346,
              "to_location_id": "PACK-01"
            }
          ]
        }

        3) No container:
        {
          "task_type": "COUNT",
          "task_subtype": "CYCLE_COUNT",
          "reference": "CC-A-01-01",
          "details": [
            {
              "sequence": 1,
              "status": "PLANNED",
              "product_id": "PROD-001",
              "planned_quantity": "1",
              "from_location_id": "A-01-01"
            }
          ]
        }

        Curl examples:
        - Generated container
          curl -X POST "http://localhost:5001/api/tasks" \
            -H "Content-Type: application/json" \
            -H "X-API-Key: <API_KEY>" \
            -d '{"task_type":"PICK","reference":"ORD-1001","container":{"generate":true,"sequence_code":"ContainerLpn","type_id":"TOTE"},"details":[{"allocation_id":12345,"to_location_id":"PACK-01"}]}'

        - Provided container
          curl -X POST "http://localhost:5001/api/tasks" \
            -H "Content-Type: application/json" \
            -H "X-API-Key: <API_KEY>" \
            -d '{"task_type":"PICK","reference":"ORD-1002","container":{"id":"LPN-0009123","type_id":"TOTE"},"details":[{"allocation_id":12346,"to_location_id":"PACK-01"}]}'

        - No container
          curl -X POST "http://localhost:5001/api/tasks" \
            -H "Content-Type: application/json" \
            -H "X-API-Key: <API_KEY>" \
            -d '{"task_type":"COUNT","task_subtype":"CYCLE_COUNT","reference":"CC-A-01-01","details":[{"product_id":"PROD-001","planned_quantity":"1","from_location_id":"A-01-01"}]}'
        """
        errors = {}

        task_type = (task_data.get('task_type') or '').strip().upper()
        if not task_type:
            errors['task_type'] = "task_type is required"

        header_status = _normalize_status(task_data.get('status'), "PLANNED", HEADER_ALLOWED_STATUSES)
        if not header_status:
            errors['status'] = f"Invalid status. Allowed: {sorted(HEADER_ALLOWED_STATUSES)}"
        elif header_status in {"COMPLETE", "CANCELLED"}:
            errors['status'] = "Tasks must be created in a non-terminal status"

        user_id = task_data.get('user_id')
        equipment_id = task_data.get('equipment_id')
        if user_id is not None and not User.query.get(user_id):
            errors['user_id'] = "User does not exist"
        if equipment_id and not Equipment.query.get(equipment_id):
            errors['equipment_id'] = "Equipment does not exist"

        container_id = (task_data.get('container_id') or "").strip() or None
        container_spec = task_data.get('container') or {}
        container_type_id = None
        container_sequence_code = None
        container_planned_shipment_id = None
        if container_id and container_spec:
            errors['container'] = "Provide either container_id or container object, not both"
        elif container_spec:
            generate_container = bool(container_spec.get('generate', False))
            provided_container_id = (container_spec.get('id') or "").strip() or None
            container_type_id = container_spec.get('type_id')
            container_planned_shipment_id = (
                (container_spec.get('planned_outbound_shipment_id') or "").strip() or None
            )
            if generate_container and provided_container_id:
                errors['container.id'] = "container.id cannot be combined with generate=true"
            if generate_container:
                sequence_code = (container_spec.get('sequence_code') or "").strip()
                if not sequence_code:
                    errors['container.sequence_code'] = "sequence_code is required when generate=true"
                else:
                    container_sequence_code = sequence_code
            else:
                container_id = provided_container_id
                if container_type_id and not container_id:
                    errors['container.id'] = "container.id is required when container.type_id is provided"

        wave_id = task_data.get("wave_id")
        if wave_id is not None and not db.session.get(Waves, wave_id):
            errors["wave_id"] = "Wave not found"
        requested_allocation_ids = [row.get("allocation_id") for row in task_data.get("details", []) if row.get("allocation_id") is not None]
        if task_type == "PICK" and requested_allocation_ids:
            try:
                lock_line_commitments(db.session, [line_id for (line_id,) in db.session.query(
                    Allocations.orderline_id,
                ).filter(Allocations.id.in_(requested_allocation_ids)).all()])
            except ValueError as error:
                db.session.rollback()
                abort(409, message=str(error))
        allocations_by_id = {
            row.id: row for row in db.session.query(Allocations)
            .filter(Allocations.id.in_(requested_allocation_ids)).order_by(Allocations.id)
            .with_for_update().populate_existing().all()
        } if requested_allocation_ids else {}
        if len(requested_allocation_ids) != len(set(requested_allocation_ids)):
            errors["details"] = "An allocation can appear only once in a task"
        assignment_ids = {row.wave_assignment_id for row in allocations_by_id.values() if row.wave_assignment_id is not None}
        assignments = {row.id: row for row in db.session.query(WaveOrderlines).filter(WaveOrderlines.id.in_(assignment_ids)).all()} if assignment_ids else {}
        owning_wave_ids = {row.wave_id for row in assignments.values()}
        if len(owning_wave_ids) > 1 or (wave_id is not None and owning_wave_ids and owning_wave_ids != {wave_id}):
            errors["wave_id"] = "Every task must belong to exactly one owning wave"
        elif owning_wave_ids:
            wave_id = next(iter(owning_wave_ids))
        if wave_id is not None:
            owning_wave = db.session.get(Waves, wave_id)
            if owning_wave is not None and (owning_wave.cancelled_at is not None or owning_wave.closed_at is not None):
                errors["wave_id"] = "Cannot create work for a finished or cancelled wave"
        if task_type == "PICK" and requested_allocation_ids:
            covered_ids = {row[0] for row in db.session.query(TaskDetail.allocation_id).join(TaskHeader).filter(
                TaskDetail.allocation_id.in_(requested_allocation_ids),
                TaskHeader.task_type == "PICK", TaskHeader.status != "CANCELLED", TaskDetail.status != "CANCELLED",
            ).all()}
            if covered_ids:
                errors["details"] = "Allocations already have pick work: " + ", ".join(str(value) for value in sorted(covered_ids))

        detail_rows = []
        used_sequences = set()
        next_sequence = 1

        for detail_index, detail_data in enumerate(task_data.get('details') or []):
            detail_prefix = f"details.{detail_index}"
            detail_status = _normalize_status(detail_data.get('status'), "PLANNED", DETAIL_ALLOWED_STATUSES)
            if not detail_status:
                errors[f'{detail_prefix}.status'] = f"Invalid detail status. Allowed: {sorted(DETAIL_ALLOWED_STATUSES)}"
            elif detail_status in {"COMPLETE", "CANCELLED", "SHORT"}:
                errors[f'{detail_prefix}.status'] = "Task details must be created in a non-terminal status"

            sequence = detail_data.get('sequence')
            if sequence is None:
                while next_sequence in used_sequences:
                    next_sequence += 1
                sequence = next_sequence
            if sequence in used_sequences:
                errors[f'{detail_prefix}.sequence'] = "Duplicate sequence within this task"
            used_sequences.add(sequence)

            allocation_id = detail_data.get('allocation_id')
            allocation = None
            if allocation_id is not None:
                allocation = allocations_by_id.get(allocation_id)
                if not allocation:
                    errors[f'{detail_prefix}.allocation_id'] = "Allocation not found"
                elif allocation.status not in ACTIVE_ALLOCATION_STATUSES:
                    errors[f'{detail_prefix}.allocation_id'] = f"Allocation status must be one of {sorted(ACTIVE_ALLOCATION_STATUSES)}"
                elif not allocation.inventory:
                    errors[f'{detail_prefix}.allocation_id'] = "Allocation has no linked inventory row"

            assignment_id = allocation.wave_assignment_id if allocation is not None else None
            if detail_data.get("wave_assignment_id") not in {None, assignment_id}:
                errors[f"{detail_prefix}.wave_assignment_id"] = "Assignment must match the allocation"
            if task_type == "PICK" and wave_id is not None and assignment_id is None:
                errors[f"{detail_prefix}.allocation_id"] = "Wave picking requires an assignment-owned allocation"
            if task_type == "PICK" and allocation is not None and allocation.status == "COMMITTED":
                errors[f"{detail_prefix}.allocation_id"] = "This stock has already been picked"
            if assignment_id is not None:
                assignment = assignments.get(assignment_id)
                if assignment is None or assignment.orderline_id != allocation.orderline_id:
                    errors[f"{detail_prefix}.wave_assignment_id"] = "Allocation assignment does not match its order line"
                elif assignment.settled_at is not None:
                    errors[f"{detail_prefix}.wave_assignment_id"] = "Cannot create work for a finished assignment"

            product_id = detail_data.get('product_id')
            planned_quantity = detail_data.get('planned_quantity')
            actual_quantity = detail_data.get('actual_quantity')
            from_location_id = detail_data.get('from_location_id')
            to_location_id = detail_data.get('to_location_id')
            from_container_id = detail_data.get('from_container_id')
            to_container_id = detail_data.get('to_container_id')
            orderline_id = detail_data.get('orderline_id')

            if allocation and allocation.inventory:
                inventory_row = allocation.inventory
                if product_id and product_id != inventory_row.product_id:
                    errors[f'{detail_prefix}.product_id'] = "product_id does not match allocation inventory"
                else:
                    product_id = inventory_row.product_id

                if from_location_id and from_location_id != inventory_row.location_id:
                    errors[f'{detail_prefix}.from_location_id'] = "from_location_id does not match allocation inventory"
                else:
                    from_location_id = inventory_row.location_id

                if from_container_id is not None and from_container_id != inventory_row.container_id:
                    errors[f'{detail_prefix}.from_container_id'] = "from_container_id does not match allocation inventory"
                else:
                    from_container_id = inventory_row.container_id

                if orderline_id and allocation.orderline_id and orderline_id != allocation.orderline_id:
                    errors[f'{detail_prefix}.orderline_id'] = "orderline_id does not match allocation orderline"
                elif not orderline_id:
                    orderline_id = allocation.orderline_id

                allocation_qty = Decimal(str(allocation.quantity or 0))
                if planned_quantity is None:
                    planned_quantity = allocation.quantity
                else:
                    try:
                        planned_decimal = Decimal(str(planned_quantity))
                        if planned_decimal > allocation_qty or (task_type == "PICK" and planned_decimal != allocation_qty):
                            errors[f'{detail_prefix}.planned_quantity'] = "Pick quantity must match the allocation; split the allocation for smaller work"
                    except (InvalidOperation, TypeError):
                        errors[f'{detail_prefix}.planned_quantity'] = "planned_quantity is invalid"

            if product_id and not Products.query.get(product_id):
                errors[f'{detail_prefix}.product_id'] = "Product does not exist"
            if from_location_id and not Locations.query.get(from_location_id):
                errors[f'{detail_prefix}.from_location_id'] = "From location does not exist"
            if to_location_id and not Locations.query.get(to_location_id):
                errors[f'{detail_prefix}.to_location_id'] = "To location does not exist"
            if from_container_id and not Containers.query.get(from_container_id):
                errors[f'{detail_prefix}.from_container_id'] = "From container does not exist"
            if orderline_id and not Orderlines.query.get(orderline_id):
                errors[f'{detail_prefix}.orderline_id'] = "Orderline does not exist"

            if planned_quantity is not None:
                try:
                    planned = Decimal(str(planned_quantity))
                    if planned < 0:
                        errors[f'{detail_prefix}.planned_quantity'] = "planned_quantity cannot be negative"
                    elif task_type in {"PICK", "MOVE", "REPLENISHMENT"} and (planned <= 0 or planned != planned.to_integral_value()):
                        errors[f'{detail_prefix}.planned_quantity'] = "Move work requires a positive whole-unit quantity"
                except (InvalidOperation, TypeError):
                    errors[f'{detail_prefix}.planned_quantity'] = "planned_quantity is invalid"

            if actual_quantity is not None:
                try:
                    if Decimal(str(actual_quantity)) < 0:
                        errors[f'{detail_prefix}.actual_quantity'] = "actual_quantity cannot be negative"
                    elif task_type == "PICK" and Decimal(str(actual_quantity)) != 0:
                        errors[f'{detail_prefix}.actual_quantity'] = "New pick tasks must have zero completed quantity"
                except (InvalidOperation, TypeError):
                    errors[f'{detail_prefix}.actual_quantity'] = "actual_quantity is invalid"

            detail_rows.append({
                "sequence": sequence,
                "status": detail_status,
                "product_id": product_id,
                "planned_quantity": planned_quantity,
                "actual_quantity": actual_quantity,
                "allocation_id": allocation_id,
                "from_location_id": from_location_id,
                "to_location_id": to_location_id,
                "from_container_id": from_container_id,
                "to_container_id": to_container_id,
                "orderline_id": orderline_id,
                "wave_assignment_id": assignment_id,
            })

        if errors:
            abort(422, message="Validation failed", errors=errors)

        if container_planned_shipment_id:
            planned_shipment = OutboundShipments.query.get(container_planned_shipment_id)
            if not planned_shipment:
                abort(
                    422,
                    message="Validation failed",
                    errors={"container.planned_outbound_shipment_id": "Outbound shipment does not exist"},
                )
            if planned_shipment.status != "OPEN":
                abort(
                    422,
                    message="Validation failed",
                    errors={"container.planned_outbound_shipment_id": "Outbound shipment must be open"},
                )
            detail_order_ids = {
                str(order_id)
                for (order_id,) in (
                    db.session.query(Orderlines.order_id)
                    .filter(
                        Orderlines.id.in_([
                            row["orderline_id"]
                            for row in detail_rows
                            if row.get("orderline_id")
                        ])
                    )
                    .distinct()
                    .all()
                )
                if order_id
            }
            if not detail_order_ids:
                abort(
                    422,
                    message="Validation failed",
                    errors={
                        "container.planned_outbound_shipment_id": (
                            "A planned shipment requires order-linked task details"
                        )
                    },
                )
            conflicting_order = (
                db.session.query(Orders.id)
                .filter(
                    Orders.id.in_(detail_order_ids),
                    or_(
                        Orders.planned_outbound_shipment_id.is_(None),
                        Orders.planned_outbound_shipment_id != container_planned_shipment_id,
                    ),
                )
                .first()
                if detail_order_ids
                else None
            )
            if conflicting_order:
                abort(
                    422,
                    message="Validation failed",
                    errors={
                        "container.planned_outbound_shipment_id": (
                            f"Order {conflicting_order[0]} is not planned to this outbound shipment"
                        )
                    },
                )

        try:
            if container_sequence_code:
                container_id = _generate_container_id(container_sequence_code)

            _ensure_container_row(
                container_id,
                container_type_id,
                container_planned_shipment_id,
                "task_creation",
            )
            for detail_row in detail_rows:
                _ensure_container_row(detail_row.get("to_container_id"))

            new_header = TaskHeader(
                task_type=task_type,
                wave_id=wave_id,
                task_subtype=task_data.get('task_subtype'),
                reference=task_data.get('reference'),
                status=header_status,
                priority=task_data.get('priority', 50),
                notes=task_data.get('notes'),
                container_id=container_id,
                user_id=user_id,
                equipment_id=equipment_id,
                assigned_at=datetime.now(timezone.utc) if header_status == "IN_PROGRESS" else None,
            )
            db.session.add(new_header)
            db.session.flush()

            for detail_row in detail_rows:
                db.session.add(TaskDetail(
                    task_header_id=new_header.id,
                    sequence=detail_row["sequence"],
                    status=detail_row["status"],
                    product_id=detail_row["product_id"],
                    planned_quantity=detail_row["planned_quantity"],
                    actual_quantity=detail_row["actual_quantity"],
                    allocation_id=detail_row["allocation_id"],
                    from_location_id=detail_row["from_location_id"],
                    to_location_id=detail_row["to_location_id"],
                    from_container_id=detail_row["from_container_id"],
                    to_container_id=detail_row["to_container_id"],
                    orderline_id=detail_row["orderline_id"],
                    wave_assignment_id=detail_row["wave_assignment_id"],
                ))

            db.session.commit()
            return wrap_data(new_header), 201
        except ValueError as e:
            db.session.rollback()
            abort(422, message="Validation failed", errors={"container.sequence_code": str(e)})
        except Exception as e:
            db.session.rollback()
            if isinstance(e, HTTPException):
                raise e
            abort(400, message=public_error_text(e))

class FulfilmentAdjustmentResponseSchema(ma.Schema):
    orderline_id = fields.String(required=True)
    previous_fulfilment_quantity = fields.Integer(required=True)
    fulfilment_quantity = fields.Integer(required=True)
    released_allocation_quantity = fields.Integer(required=True)
    retained_queue_quantity = fields.Integer(required=True)


class TaskNextWorkResponseSchema(ma.Schema):
    task_header = fields.Nested(TaskHeaderSchema)
    task_detail = fields.Nested(TaskCommandDetailSchema, allow_none=True)
    short_pick_count_task_id = fields.Int(allow_none=True)
    short_pick_count_task_created = fields.Boolean(load_default=False)
    short_reallocated = fields.Boolean(load_default=False)
    short_reallocation_task_header_id = fields.Int(allow_none=True)
    short_reallocation_task_detail_ids = fields.List(fields.Int(), load_default=list)
    short_reallocation_area_id = fields.String(allow_none=True)
    short_reallocation_source_locations = fields.List(fields.String(), load_default=list)
    short_reallocation_message = fields.String(allow_none=True)
    short_reallocation_skipped_in_use = fields.Int(
        load_default=0,
        metadata={"description": "Candidate stock lines skipped because another operation held them. "
                                 "Non-zero means the decline was 'stock busy', not 'no stock'."},
    )
    short_held_quantity = fields.Int(load_default=0)
    short_hold_allocation_id = fields.Int(allow_none=True)
    fulfilment_adjustment = fields.Nested(
        FulfilmentAdjustmentResponseSchema,
        allow_none=True,
    )
    inventory_swap = fields.Dict(
        allow_none=True,
        metadata={"description": "Present when the request named picked stock: whether the allocation was swapped onto it, and each allocation moved."},
    )
    serial_units = fields.List(
        fields.Dict(),
        allow_none=True,
        metadata={"description": "Present when serials were scanned: each unit's allocation, serial and action (confirm, swap, exchange or stamp)."},
    )

TaskNextWorkEnvelope = wrap_schema_data(TaskNextWorkResponseSchema)


class PickInventorySwapFieldsMixin:
    """Optional fields naming the stock actually picked (pick inventory swap)."""

    picked_inventory_id = fields.Int(
        allow_none=True,
        validate=ma.validate.Range(min=1),
        metadata={"description": "Inventory line actually picked. If it is not the allocated line, the allocation is swapped onto it when allow_inventory_swap is true and the stock is equivalent."},
    )
    picked_container_id = fields.String(
        allow_none=True,
        metadata={"description": "LP or carton actually picked. A whole-LP pick moves every allocation on the original LP; a pick from an LP swaps onto a matching line in it."},
    )
    picked_serial = fields.String(
        allow_none=True,
        metadata={"description": "Serial scanned for a one-unit pick (same as picked_serials with one entry)."},
    )
    picked_serials = fields.List(
        fields.String(validate=ma.validate.Length(min=1, max=500)),
        allow_none=True,
        validate=ma.validate.Length(max=1000),
        metadata={"description": "Serials scanned, one per unit picked. Each unit is confirmed when it is the allocated serial, swapped onto an equivalent serial line in the same location (FULL products; onto unallocated stock without allow_inventory_swap, exchanging with another order needs it), or, for stock without a serial, stamped with the serial. FULL picks of serial lines must scan."},
    )
    allow_inventory_swap = fields.Boolean(
        load_default=False,
        metadata={"description": "Allow line swaps, container swaps and exchanges with another order's unstarted allocation. Handset processes pass their allow_inventory_swap install setting."},
    )


class TaskStepCompleteWithSwapSchema(PickInventorySwapFieldsMixin, TaskStepCompleteSchema):
    pass


class TaskBatchCompleteWithSwapSchema(PickInventorySwapFieldsMixin, TaskBatchCompleteSchema):
    pass


def _completion_error_status(error):
    from sqlalchemy.exc import IntegrityError, OperationalError
    from Web.engine.inventory.locking import LockContentionError, is_lock_contention
    from Web.engine.tasks.swap import InventorySwapConflict, InventorySwapError
    from Web.engine.tasks.service import TaskChangedError
    if isinstance(error, (InventorySwapConflict, TaskChangedError, LockContentionError)):
        return 409
    if isinstance(error, InventorySwapError):
        return 422
    # A concurrent writer won a serial or stock constraint, or held the stock.
    if isinstance(error, IntegrityError):
        return 409
    if isinstance(error, OperationalError) and is_lock_contention(error):
        return 409
    return 400


def _completion_error_message(error):
    from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError
    if isinstance(error, IntegrityError):
        from Web.engine.inventory.serials import integrity_conflict_message
        return integrity_conflict_message(error)
    if isinstance(error, OperationalError) and _completion_error_status(error) == 409:
        return "Stock is being changed by another operation; retry"
    if isinstance(error, SQLAlchemyError):
        # Never return SQL, parameters or driver text; the detail goes to the log.
        current_app.logger.error("Task completion database error", exc_info=error)
        return "The task could not be completed because of a database error; retry or contact support"
    return str(error)


def _serial_error_kwargs(error, args):
    """Structured ``errors.serial_numbers`` for serial rejections, indexed into the scanned serials."""
    from Web.api.serials import serial_abort_kwargs
    from Web.engine.tasks.serial_pick import SerialPickError, picked_serial_list

    try:
        sent = picked_serial_list(args.get("picked_serial"), args.get("picked_serials"))
    except SerialPickError:
        sent = None
    return serial_abort_kwargs(error, sent)


def _lock_scanned_serials(detail_ids, args):
    """Serial locks precede the commitment and detail locks the views take."""
    from Web.engine.tasks.serial_pick import lock_pick_serials, picked_serial_list

    scans = picked_serial_list(args.get("picked_serial"), args.get("picked_serials"))
    if scans is not None:
        lock_pick_serials(db.session, detail_ids, scans)


def _swap_arguments(args):
    """Engine keyword arguments for picked stock; empty when none was named."""
    named = {
        name: args.get(name)
        for name in ("picked_inventory_id", "picked_container_id", "picked_serial", "picked_serials")
        if args.get(name) is not None
    }
    if not named:
        return {}
    return {**named, "allow_inventory_swap": bool(args.get("allow_inventory_swap"))}

@blp.route('/tasks/next')
class TaskNextWorkView(MethodView):

    @require_session_or_api_key
    @blp.arguments(TaskNextWorkParameters, location='query')
    @blp.response(200, TaskNextWorkEnvelope)
    def get(self, args):
        """Dispatch the next unit of work (header or detail)"""
        unit = args['unit']
        prefer = args.get('prefer', 'in_progress')
        task_types = args.get('task_type')
        task_subtypes = args.get('task_subtype')
        statuses = args.get('status')
        user_id = _dispatch_user_id(args.get('user_id'))
        equipment_id = args.get('equipment_id')
        container_id = args.get('container_id')
        area = args.get('area')
        start_from_location_id = args.get('start_from_location_id')
        statuses = _expand_status_filters(statuses)

        if unit == 'header':
            query = TaskHeader.query
            if task_types:
                query = query.filter(TaskHeader.task_type.in_(task_types))
            if task_subtypes:
                query = query.filter(TaskHeader.task_subtype.in_(task_subtypes))
            
            # In-progress work belongs to its operator or equipment; only offer the caller's own.
            if prefer == 'in_progress' and (user_id or equipment_id):
                ip_query = query.filter(TaskHeader.status.in_(['IN_PROGRESS', 'IN PROGRESS']))
                if statuses: 
                    ip_query = ip_query.filter(TaskHeader.status.in_(statuses))
                
                if user_id:
                    ip_query = ip_query.filter(TaskHeader.user_id == user_id)
                if equipment_id:
                    ip_query = ip_query.filter(TaskHeader.equipment_id == equipment_id)
                
                header = ip_query.order_by(TaskHeader.priority.desc(), TaskHeader.creation_date.asc()).first()
                if header:
                    return wrap_data({"task_header": header})

            target_statuses = statuses if statuses else ['RELEASED']
            rel_query = query.filter(TaskHeader.status.in_(target_statuses))
            if user_id:
                rel_query = rel_query.filter((TaskHeader.user_id == user_id) | (TaskHeader.user_id.is_(None)))
            if equipment_id:
                # Only tasks assigned to this equipment (do not include unassigned tasks)
                rel_query = rel_query.filter(TaskHeader.equipment_id == equipment_id)
            
            # Work a supervisor gave this person comes before the shared queue.
            mine = [TaskHeader.user_id.is_(None).asc()] if user_id else []
            header = rel_query.order_by(*mine, TaskHeader.priority.desc(), TaskHeader.creation_date.asc()).first()
            if header:
                return wrap_data({"task_header": header})
            
            abort(404, message="No candidate task headers found")

        else: # unit == 'detail'
            header_query = db.session.query(TaskHeader.id).filter(TaskHeader.status.in_(['IN_PROGRESS', 'IN PROGRESS', 'RELEASED']))
            if task_types:
                header_query = header_query.filter(TaskHeader.task_type.in_(task_types))
            if task_subtypes:
                header_query = header_query.filter(TaskHeader.task_subtype.in_(task_subtypes))
            if user_id:
                header_query = header_query.filter((TaskHeader.user_id == user_id) | (TaskHeader.user_id.is_(None)))
            else:
                # Without a known operator, never hand out work someone else holds.
                header_query = header_query.filter(TaskHeader.user_id.is_(None))
            if equipment_id:
                # Only tasks assigned to this equipment (do not include unassigned tasks)
                header_query = header_query.filter(TaskHeader.equipment_id == equipment_id)
            
            candidate_header_ids = [r[0] for r in header_query.all()]
            if not candidate_header_ids:
                abort(404, message="No candidate headers found for detail dispatch")

            detail_query = (
                TaskDetail.query.options(
                    joinedload(TaskDetail.allocation)
                    .joinedload(Allocations.inventory)
                    .joinedload(Inventory.location),
                    joinedload(TaskDetail.from_location),
                ).join(TaskHeader)
            )
            detail_query, effective_from_location_id, effective_sort_sequence = _apply_task_detail_source_joins(detail_query)
            detail_query = detail_query.filter(TaskDetail.task_header_id.in_(candidate_header_ids))
            detail_query = detail_query.filter(TaskDetail.status.notin_(['COMPLETE', 'CANCELLED', 'SHORT']))
            detail_query = _apply_task_detail_area_filter(detail_query, effective_from_location_id, area)

            detail_ordering = _apply_start_location_walk_order(
                [
                    TaskHeader.priority.desc(),
                    nulls_last(effective_sort_sequence.asc()),
                    TaskDetail.sequence.asc(),
                    TaskDetail.id.asc(),
                ],
                effective_sort_sequence,
                start_from_location_id,
            )
            if user_id:
                # Work a supervisor gave this person comes before the shared queue.
                detail_ordering = [TaskHeader.user_id.is_(None).asc(), *detail_ordering]
            if prefer == 'in_progress' and user_id:
                # Finish the operator's half-done task before starting another.
                detail_ordering = [
                    case(
                        (and_(
                            TaskHeader.status.in_(['IN_PROGRESS', 'IN PROGRESS']),
                            TaskHeader.user_id == user_id,
                        ), 0),
                        else_=1,
                    ).asc(),
                    *detail_ordering,
                ]
            
            detail = detail_query.order_by(*detail_ordering).first()

            if detail:
                return wrap_data({
                    "task_header": detail.header,
                    "task_detail": detail
                })
            
            abort(404, message="No pending task details found")

@blp.route('/tasks/claim', methods=['POST'])
class TaskClaimView(MethodView):

    @task_operation_required
    @blp.arguments(TaskClaimSchema)
    def post(self, args):
        """Claim one or more task headers atomicaly"""
        task_ids = args['task_ids']
        equipment_id = args.get('equipment_id')
        container_id = args.get('container_id')
        set_status = _normalize_status(args.get('set_status', 'IN_PROGRESS'), "IN_PROGRESS", HEADER_ALLOWED_STATUSES)
        if set_status not in {"ASSIGNED", "IN_PROGRESS"}:
            abort(422, message="Claim can only transition tasks to ASSIGNED or IN_PROGRESS")
        user_id = _task_actor_id(args.get('user_id'), assigning=set_status == "ASSIGNED")

        try:
            tasks = TaskHeader.query.filter(TaskHeader.id.in_(task_ids)).with_for_update().all()
            if len(tasks) != len(task_ids):
                missing = set(task_ids) - set([t.id for t in tasks])
                abort(404, message=f"Task IDs not found: {list(missing)}")

            for task in tasks:
                _check_task_access(task.task_type)
                assert_task_wave_released(db.session, task)
                if task.status not in ['RELEASED', 'PLANNED', 'ASSIGNED']:
                    abort(409, message=f"Task {task.id} is in status {task.status} and cannot be claimed")
                
                if task.status == 'ASSIGNED' and set_status != 'IN_PROGRESS' and not _task_supervisor():
                    abort(409, message=f"Task {task.id} is already assigned and can only be started")

                if task.user_id and task.user_id != user_id and not (set_status == "ASSIGNED" and _task_supervisor()):
                    abort(409, message=f"Task {task.id} is already assigned to user {task.user_id}")
                if set_status == 'IN_PROGRESS':
                    if task.equipment_id and equipment_id and task.equipment_id != equipment_id:
                        abort(409, message=f"Task {task.id} is already assigned to equipment {task.equipment_id}")

                task.status = set_status
                if user_id: task.user_id = user_id
                if equipment_id: task.equipment_id = equipment_id
                if container_id: task.container_id = container_id
                if set_status == 'IN_PROGRESS':
                    task.assigned_at = datetime.now(timezone.utc)

            db.session.commit()
            return wrap_data({"updated": [t.id for t in tasks]})

        except Exception as e:
            db.session.rollback()
            if isinstance(e, HTTPException): raise e
            abort(400, message=public_error_text(e))

@blp.route('/tasks/release', methods=['POST'])
class TaskReleaseView(MethodView):

    @task_operation_required
    @blp.arguments(TaskReleaseSchema)
    def post(self, args):
        """Release task headers back to the pool"""
        task_ids = args['task_ids']
        status = args.get('status', 'RELEASED')
        clear_fields = args.get('clear', [])
        reason = args.get('reason')
        force = args.get('force', False)
        actor_id = _task_actor_id()
        normalized_status = _normalize_status(status, "RELEASED", HEADER_ALLOWED_STATUSES)
        if normalized_status != "RELEASED":
            abort(422, message="Release can only transition tasks to RELEASED")

        try:
            tasks = TaskHeader.query.filter(TaskHeader.id.in_(task_ids)).with_for_update().all()
            if len(tasks) != len(task_ids):
                abort(404, message="Some task IDs not found")

            for task in tasks:
                _check_task_access(task.task_type)
                assert_task_wave_released(db.session, task)
                if actor_id is not None and task.user_id and int(task.user_id) != actor_id and not (force and _task_supervisor()):
                    abort(403, message="Cannot release another operator's task")
                if str(task.status or "").strip().upper().replace(" ", "_") in {"COMPLETE", "CANCELLED"}:
                    abort(409, message=f"Task {task.id} is terminal and cannot be released")
                in_progress_details = [d for d in task.details if _is_in_progress_status(d.status)]
                if in_progress_details and not force:
                    abort(409, message=f"Task {task.id} has details in progress. Use force=true to override.")
                
                if force:
                    for d in in_progress_details:
                        d.status = 'PLANNED'

                task.status = normalized_status
                if 'user_id' in clear_fields: task.user_id = None
                if 'equipment_id' in clear_fields: task.equipment_id = None
                if 'container_id' in clear_fields: task.container_id = None
                
                if reason:
                    existing_notes = task.notes if task.notes else ""
                    task.notes = f"{existing_notes}\n[{datetime.now(timezone.utc).isoformat()}] Released: {reason}".strip()

            db.session.commit()
            return wrap_data({"updated": [t.id for t in tasks]})

        except Exception as e:
            db.session.rollback()
            if isinstance(e, HTTPException): raise e
            abort(400, message=public_error_text(e))

@blp.route('/task-details')
class TaskDetailListView(MethodView):

    @require_session_or_api_key
    @blp.arguments(TaskDetailPaginationParameters, location='query')
    @blp.response(200, TaskDetailListEnvelope)
    def get(self, args):
        """List task details with filtering and sorting"""
        page_number = args.get('page_number', 1)
        page_size = args.get('page_size', 50)
        header_id = args.get('task_header_id')
        statuses = args.get('status')
        from_loc = args.get('from_location_id')
        to_loc = args.get('to_location_id')
        product_id = args.get('product_id')
        user_id = args.get('user_id')
        equipment_id = args.get('equipment_id')
        container_id = args.get('container_id')
        sort = args.get('sort', 'sequence')
        statuses = _expand_status_filters(statuses)

        query = TaskDetail.query.join(TaskHeader)

        if header_id: query = query.filter(TaskDetail.task_header_id == header_id)
        if statuses: query = query.filter(TaskDetail.status.in_(statuses))
        if from_loc:
            query, effective_from_location_id, _ = _apply_task_detail_source_joins(query)
            query = query.filter(effective_from_location_id == from_loc)
        if to_loc: query = query.filter(TaskDetail.to_location_id == to_loc)
        if product_id: query = query.filter(TaskDetail.product_id == product_id)
        if user_id: query = query.filter(TaskHeader.user_id == user_id)
        if equipment_id: query = query.filter(TaskHeader.equipment_id == equipment_id)
        if container_id: query = query.filter(TaskHeader.container_id == container_id)

        allowed_sort_fields = {
            'sequence': TaskDetail.sequence,
            '-sequence': TaskDetail.sequence.desc(),
            'created_at': TaskHeader.creation_date,
            '-created_at': TaskHeader.creation_date.desc(),
            'status': TaskDetail.status,
            '-status': TaskDetail.status.desc()
        }
        
        for sort_part in sort.split(','):
            if sort_part in allowed_sort_fields:
                query = query.order_by(allowed_sort_fields[sort_part])

        total = query.count()
        paginated_details = query.limit(page_size).offset((page_number - 1) * page_size).all()

        meta = get_pagination_meta(total, page_number, page_size)

        return wrap_list(paginated_details, meta)

@blp.route('/task-details/complete-batch', methods=['POST'])
class TaskStepBatchCompleteActionView(MethodView):

    @require_operational_access("picker", "supervisor", process_scripts=PICK_EXECUTION_PROCESS_SCRIPTS)
    @blp.arguments(TaskBatchCompleteWithSwapSchema)
    @blp.response(200, description="Task details completed as a batch.")
    def post(self, args):
        """Complete compatible task details as one grouped picking transaction."""
        try:
            user_id = _task_actor_id(args["user_id"])
            for header in db.session.query(TaskHeader).join(TaskDetail).filter(
                TaskDetail.id.in_(args["task_detail_ids"]),
            ).distinct().all():
                _check_task_access(header.task_type, executing=True)
            _lock_scanned_serials(args["task_detail_ids"], args)
            lock_pick_commitments(db.session, args["task_detail_ids"])
            # The generic batch engine also accepts MOVE and REPLENISHMENT.
            # Authorize every persisted type before it can execute any member
            # of the batch, using the same detail-then-header lock order as
            # single completion. Keep the headers locked through execution.
            details = (
                db.session.query(TaskDetail)
                .filter(TaskDetail.id.in_(args["task_detail_ids"]))
                .with_for_update()
                .all()
            )
            header_ids = {detail.task_header_id for detail in details}
            headers = (
                db.session.query(TaskHeader)
                .filter(TaskHeader.id.in_(header_ids))
                .order_by(TaskHeader.id)
                .with_for_update()
                .populate_existing()
                .all()
            )
            for header in headers:
                _check_task_access(header.task_type, executing=True)
            result = complete_pick_steps_batch(
                task_detail_ids=args["task_detail_ids"],
                user_id=user_id,
                actual_qty=args["actual_qty"],
                from_location_id=args.get("from_location_id"),
                scanned_product_id=args.get("scanned_product_id"),
                to_location_id=args.get("to_location_id"),
                to_container_id=args.get("to_container_id"),
                reason_code=args.get("reason_code"),
                generate_cycle_count_on_shortage=bool(args.get("generate_cycle_count_on_shortage")),
                accept_short_as_fulfilment=bool(args.get("accept_short_as_fulfilment")),
                **_swap_arguments(args),
            )
            return wrap_data(result)
        except Exception as e:
            db.session.rollback()
            if isinstance(e, HTTPException): raise e
            abort(_completion_error_status(e), message=_completion_error_message(e), **_serial_error_kwargs(e, args))

@blp.route('/task-details/<int:task_detail_id>/complete', methods=['POST'])
class TaskStepCompleteActionView(MethodView):

    @task_operation_required
    @blp.arguments(TaskStepCompleteWithSwapSchema)
    @blp.response(200, TaskNextWorkEnvelope) # Reusing this as it has header + detail
    def post(self, args, task_detail_id):
        """Complete a task step (executes inventory move for move-type tasks)."""
        user_id = _task_actor_id(args['user_id'])
        actual_qty = args['actual_qty']
        scanned_loc = args.get('from_location_id')
        scanned_prod = args.get('scanned_product_id')
        to_container = args.get('to_container_id')
        to_location = args.get('to_location_id')
        reason_code = args.get('reason_code')
        generate_cycle_count_on_shortage = bool(args.get('generate_cycle_count_on_shortage'))
        reallocate_short = bool(args.get('reallocate_short'))
        reallocate_short_area_id = str(args.get('reallocate_short_area_id') or '').strip() or None
        accept_short_as_fulfilment = bool(args.get('accept_short_as_fulfilment'))
        swap_arguments = _swap_arguments(args)
        swap_requested = bool(swap_arguments)
        response_extra = {}

        try:
            candidate = TaskDetail.query.filter_by(id=task_detail_id).first()
            if candidate is None:
                abort(404, message="Task detail not found")
            _check_task_access(candidate.header.task_type, executing=True)
            _lock_scanned_serials([task_detail_id], args)
            lock_pick_commitments(db.session, [task_detail_id])
            detail = TaskDetail.query.filter_by(id=task_detail_id).with_for_update().populate_existing().first()
            if not detail:
                abort(404, message="Task detail not found")

            _check_task_access(detail.header.task_type, executing=True)
            if detail.header.user_id and int(detail.header.user_id) != user_id:
                abort(403, message="Task is assigned to another user")
            assert_task_wave_released(db.session, detail.header)
            header_status = str(detail.header.status or "").strip().upper().replace(" ", "_")
            detail_status = str(detail.status or "").strip().upper().replace(" ", "_")
            if header_status == "CANCELLED":
                abort(409, message="This pick was cancelled: its stock was adjusted or reallocated. Move on to the next pick")
            if detail_status == "CANCELLED":
                abort(409, message="This pick was cancelled: its stock was adjusted or reallocated. Move on to the next pick")
            if (
                header_status == "COMPLETE"
                and detail_status in {"COMPLETE", "SHORT"}
                and detail.actual_quantity is not None
            ):
                terminal_result = {
                    "task_detail": detail,
                    "task_header": detail.header,
                }
                if detail_status == "SHORT":
                    terminal_result.update(
                        _existing_short_reallocation_result(
                            db.session,
                            detail=detail,
                            requested_area_id=reallocate_short_area_id,
                        )
                    )
                return wrap_data(terminal_result)
            if header_status == "COMPLETE" and detail_status not in {"COMPLETE", "SHORT"}:
                abort(409, message="Cannot complete a detail under a terminal task header")

            if detail.status == 'COMPLETE':
                if detail.actual_quantity is None:
                    abort(409, message="Task detail is terminal but has no actual_quantity; reconcile it before retrying")
                return wrap_data({
                    "task_detail": detail,
                    "task_header": detail.header
                })

            if detail.status == 'CANCELLED':
                abort(409, message="This pick was cancelled: its stock was adjusted or reallocated. Move on to the next pick")

            expected_from_location, _ = _get_task_detail_effective_source(detail)
            if scanned_loc and scanned_loc != expected_from_location:
                abort(422, message=f"Location mismatch: expected {expected_from_location}, scanned {scanned_loc}")
            if scanned_prod and scanned_prod != detail.product_id:
                abort(422, message=f"Product mismatch: expected {detail.product_id}, scanned {scanned_prod}")
            
            if actual_qty < 0:
                abort(422, message="Actual quantity cannot be negative")

            header = detail.header
            task_type = (header.task_type or "").upper()

            if task_type in MOVE_TASK_TYPES and detail_status != "SHORT":
                expected_actual = args.get("expected_actual_quantity", Decimal("0"))
                if expected_actual != Decimal(str(detail.actual_quantity or 0)):
                    abort(409, message="Task progress changed; refresh the task before confirming another movement")

            remaining_qty = Decimal(str(detail.planned_quantity or 0)) - Decimal(str(detail.actual_quantity or 0))
            short_options = generate_cycle_count_on_shortage or reallocate_short or accept_short_as_fulfilment
            pick_shortage = task_type == "PICK" and actual_qty < remaining_qty and _is_pick_shortage(
                reason_code, requested=short_options,
            )
            if swap_requested and task_type not in MOVE_TASK_TYPES:
                abort(422, message="Picked stock can only be named for move-type tasks")
            from Web.engine.tasks.serial_pick import picked_serial_list

            serial_scanned = picked_serial_list(args.get("picked_serial"), args.get("picked_serials")) is not None
            if pick_shortage and swap_requested and not serial_scanned:
                # Scanned serials on a short are checked by short_pick_step: each
                # must be the allocated serial or stamp stock without one.
                from Web.engine.tasks.swap import InventorySwapError, assert_no_swap_for_short
                try:
                    assert_no_swap_for_short(
                        db.session, detail,
                        picked_inventory_id=swap_arguments.get("picked_inventory_id"),
                        picked_container_id=swap_arguments.get("picked_container_id"),
                        picked_serial=swap_arguments.get("picked_serial"),
                    )
                except InventorySwapError as swap_error:
                    abort(422, message=str(swap_error))
            if pick_shortage:
                effective_to_location = to_location or detail.to_location_id
                short_pick_result = short_pick_step(
                    detail_id=detail.id,
                    user_id=user_id,
                    actual_qty=actual_qty,
                    to_location_id=effective_to_location,
                    to_container_id=to_container,
                    generate_cycle_count_on_shortage=generate_cycle_count_on_shortage,
                    reallocate_short=reallocate_short,
                    reallocate_short_area_id=reallocate_short_area_id,
                    accept_short_as_fulfilment=accept_short_as_fulfilment,
                    shortage_reason=reason_code or "SHORT_PICK",
                    **(
                        {"picked_serials": picked_serial_list(args.get("picked_serial"), args.get("picked_serials"))}
                        if serial_scanned else {}
                    ),
                )
                if short_pick_result.get("count_task_header_id") is not None:
                    response_extra["short_pick_count_task_id"] = short_pick_result["count_task_header_id"]
                    response_extra["short_pick_count_task_created"] = bool(
                        short_pick_result.get("count_task_created")
                    )
                response_extra.update({
                    "short_reallocated": bool(short_pick_result.get("short_reallocated")),
                    "short_reallocation_task_header_id": short_pick_result.get("short_reallocation_task_header_id"),
                    "short_reallocation_task_detail_ids": short_pick_result.get("short_reallocation_task_detail_ids") or [],
                    "short_reallocation_area_id": short_pick_result.get("short_reallocation_area_id"),
                    "short_reallocation_source_locations": short_pick_result.get("short_reallocation_source_locations") or [],
                    "short_reallocation_message": short_pick_result.get("short_reallocation_message"),
                    "short_reallocation_skipped_in_use": int(short_pick_result.get("short_reallocation_skipped_in_use") or 0),
                    "short_held_quantity": int(short_pick_result.get("short_held_quantity") or 0),
                    "short_hold_allocation_id": short_pick_result.get("short_hold_allocation_id"),
                    "fulfilment_adjustment": short_pick_result.get("fulfilment_adjustment"),
                })
            elif task_type in MOVE_TASK_TYPES:
                effective_to_location = to_location or detail.to_location_id
                if not effective_to_location:
                    abort(422, message="to_location_id is required for this task type")

                if to_container:
                    detail.to_container_id = to_container
                if to_location:
                    detail.to_location_id = to_location

                completion = complete_pick_step(
                    detail_id=detail.id,
                    user_id=user_id,
                    scanned_qty=actual_qty,
                    to_location_id=effective_to_location,
                    to_container_id=to_container,
                    exception_reason_code=reason_code,
                    **swap_arguments,
                )
                if isinstance(completion, dict) and "inventory_swap" in completion:
                    response_extra["inventory_swap"] = completion["inventory_swap"]
                if isinstance(completion, dict) and completion.get("short_held_quantity"):
                    response_extra.update({
                        "short_held_quantity": int(completion["short_held_quantity"]),
                        "short_hold_allocation_id": completion.get("short_hold_allocation_id"),
                        "short_pick_count_task_id": completion.get("short_count_task_id"),
                        "short_pick_count_task_created": bool(completion.get("short_count_task_created")),
                    })
                serial_units = ((completion or {}).get("move_result") or {}).get("serial_units")
                if serial_units:
                    response_extra["serial_units"] = serial_units
            else:
                detail.actual_quantity = actual_qty
                detail.status = 'COMPLETE'
                if to_container:
                    detail.to_container_id = to_container

                if not _is_in_progress_status(header.status):
                    header.status = 'IN_PROGRESS'
                    if not header.user_id:
                        header.user_id = user_id

                finalize_task_header(db.session, header)

                db.session.commit()

            if reason_code:
                existing_notes = header.notes if header.notes else ""
                header.notes = f"{existing_notes}\n[{datetime.now(timezone.utc).isoformat()}] Step {detail.id} {reason_code}".strip()
                db.session.commit()

            detail = (
                TaskDetail.query.options(
                    joinedload(TaskDetail.allocation)
                    .joinedload(Allocations.inventory)
                    .joinedload(Inventory.location),
                    joinedload(TaskDetail.from_location),
                )
                .filter_by(id=task_detail_id)
                .first()
            )
            header = detail.header if detail else header
            
            return wrap_data({
                "task_detail": detail,
                "task_header": header,
                **response_extra,
            })

        except Exception as e:
            db.session.rollback()
            if isinstance(e, HTTPException): raise e
            abort(_completion_error_status(e), message=_completion_error_message(e), **_serial_error_kwargs(e, args))


class TaskPrioritySchema(ma.Schema):
    priority = WholeQuantity(required=True, validate=ma.validate.Range(min=0, max=32767))
    expected_priority = WholeQuantity(allow_none=True)


class TaskBulkPrioritySchema(TaskPrioritySchema):
    task_ids = fields.List(WholeQuantity(validate=ma.validate.Range(min=1)), required=True,
                           validate=ma.validate.Length(min=1, max=1000))
    only_raise = fields.Bool(load_default=False)


@blp.route('/tasks/<int:task_id>', methods=['PATCH'])
class TaskMetadataView(MethodView):
    @require_operational_access('inventory_controller', 'supervisor')
    @blp.arguments(TaskPrioritySchema)
    @blp.response(200)
    def patch(self, data, task_id):
        """Change the priority of an open task, optionally checking its old value."""
        return _change_task_priorities([task_id], **data)


class TaskAssignSchema(ma.Schema):
    task_ids = fields.List(WholeQuantity(validate=ma.validate.Range(min=1)), required=True,
                           validate=ma.validate.Length(min=1, max=1000))
    user_id = WholeQuantity(allow_none=True, load_default=None)

    @ma.pre_load
    def one_task(self, data, **kwargs):
        # A form about one task sends its id on its own.
        if data.get('task_ids') is not None and not isinstance(data['task_ids'], list):
            data = {**data, 'task_ids': [data['task_ids']]}
        return data


@blp.route('/tasks/assign', methods=['POST'])
class TaskAssignView(MethodView):
    @require_operational_access('supervisor')
    @blp.arguments(TaskAssignSchema)
    @blp.response(200)
    def post(self, data):
        """Give open tasks to one person, or back to the queue when user_id is empty."""
        from Web.engine.tasks.priorities import assign_tasks
        try:
            result = {'data': assign_tasks(data['task_ids'], data['user_id'])}
            db.session.commit()
            return result
        except ValueError as error:
            db.session.rollback()
            abort(409, message=str(error))


@blp.route('/tasks/priorities', methods=['POST'])
class TaskBulkPriorityView(MethodView):
    @require_operational_access('inventory_controller', 'supervisor')
    @blp.arguments(TaskBulkPrioritySchema)
    @blp.response(200)
    def post(self, data):
        """Atomically update at most 1000 open task priorities."""
        return _change_task_priorities(**data)


def _change_task_priorities(task_ids, **data):
    from Web.engine.tasks.priorities import update_priorities
    try:
        def update():
            return {'data': update_priorities(task_ids, **data)}
        if request.headers.get('Idempotency-Key'):
            from Web.engine.integration.requests import record_request, request_actor
            result, status, replayed = record_request(db.session, request_actor(),
                'task.priorities', request.headers['Idempotency-Key'],
                {'task_ids': task_ids, **data}, update, status_code=200)
            return result, status, {'Idempotency-Replayed': str(replayed).lower()}
        result = update()
        db.session.commit()
        return result
    except ValueError as error:
        db.session.rollback()
        abort(409, message=str(error))
    except Exception:
        db.session.rollback()
        raise
