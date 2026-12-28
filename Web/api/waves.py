from datetime import datetime, timezone
from functools import wraps
from flask import g, request
from flask_security import current_user
from Web.engine.waves.commands import change_status, change_membership, create_wave, queue_wave, WaveOperationError
from Web.engine.waves.service import allocation_status_for_wave, serialize_wave_progress

from flask.views import MethodView
from flask_smorest import Blueprint, abort
import marshmallow as ma
from marshmallow import fields, validate
from sqlalchemy.orm import aliased
from sqlalchemy import select
from werkzeug.exceptions import HTTPException

from Web.database import db
from Web.models import (
    Waves,
    WaveOrderlines,
    Allocations,
    Orderlines,
    Orders,
    Inventory,
    Locations,
    Products,
    TaskDetail,
    TaskHeader,
)
from Web.engine.inventory.service import ACTIVE_ALLOCATION_STATUSES
from .auth_utils import require_session_or_api_key, check_operational_access
from Web.api.schemas import wrap_schema_data, wrap_schema_list

blp = Blueprint(
    "waves",
    "waves",
    url_prefix="/api/waves",
    description="Wave discovery and wave-allocation detail APIs for clustering workflows.",
)


class WaveDiscoveryParameters(ma.Schema):
    status = fields.String(
        data_key="filter[status]",
        load_default=None,
        metadata={"description": "Optional comma-separated wave statuses (e.g., RELEASED,READY)."},
    )
    clustering_requested = fields.Boolean(
        data_key="filter[clustering_requested]",
        load_default=None,
        allow_none=True,
        metadata={"description": "Filter by whether clustering has been requested."},
    )
    wave_strategy_id = fields.String(
        data_key="filter[wave_strategy_id]",
        load_default=None,
        metadata={"description": "Optional comma-separated wave strategy IDs."},
    )
    limit = fields.Int(
        load_default=50,
        validate=validate.Range(min=1, max=500),
        metadata={"description": "Maximum number of waves to return."},
    )
    sort = fields.String(
        load_default="-priority,created_at",
        metadata={
            "description": (
                "Comma-separated sort fields: priority, -priority, created_at, -created_at, id, -id, status, -status."
            )
        },
    )


class WaveAllocationsParameters(ma.Schema):
    uncovered_only = fields.Boolean(load_default=False)
    allocation_status = fields.String(
        data_key="filter[allocation_status]",
        load_default=None,
        metadata={
            "description": (
                "Optional comma-separated allocation statuses. "
                "Defaults to active allocation statuses used by move flows."
            )
        },
    )
    include_dimensions = fields.Boolean(
        data_key="include[dimensions]",
        load_default=True,
        metadata={"description": "Include product dimensions/cube fields."},
    )


class WaveStatusUpdateSchema(ma.Schema):
    assignment_ids = fields.List(fields.Int(), load_default=None, allow_none=True)
    expected_versions = fields.Dict(keys=fields.String(), values=fields.Int(), load_default=None, allow_none=True)
    reason = fields.String(load_default=None, allow_none=True)
    preview = fields.Boolean(load_default=False)
    status = fields.String(
        required=True,
        metadata={"description": "Target status to set on the wave (e.g., READY)."},
    )
    expected_current_status = fields.String(
        load_default=None,
        allow_none=True,
        metadata={
            "description": (
                "Optional optimistic-concurrency guard. If provided and current status differs, request returns 409."
            )
        },
    )


class WaveCreateSchema(ma.Schema):
    name = fields.String(required=True, validate=validate.Length(min=1, max=255))
    wave_profile_id = fields.String(required=True, validate=validate.Length(min=1))
    priority = fields.Int(load_default=0, validate=validate.Range(min=0, max=1000))
    auto_allocate = fields.Boolean(
        load_default=None, allow_none=True, metadata={"description": "Queue orders for allocation as they are added. Defaults to the profile's setting."}
    )
    auto_cluster = fields.Boolean(
        load_default=None, allow_none=True, metadata={"description": "Request clustering once the wave is allocated. Defaults to the profile's setting."}
    )
    auto_release = fields.Boolean(
        load_default=None, allow_none=True, metadata={"description": "Release the wave once it has its pick tasks. Defaults to the profile's setting."}
    )


class WaveSummarySchema(ma.Schema):
    id = fields.Int()
    name = fields.String(allow_none=True)
    status = fields.String(allow_none=True)
    priority = fields.Int(allow_none=True)
    auto_allocate = fields.Boolean(allow_none=True)
    auto_cluster = fields.Boolean()
    auto_release = fields.Boolean()
    wave_profile_id = fields.String(allow_none=True)
    wave_strategy_id = fields.String(allow_none=True)
    created_at = fields.DateTime(allow_none=True)
    updated_at = fields.DateTime(allow_none=True)
    clustering_requested_at = fields.DateTime(allow_none=True)


class WaveAllocationRowSchema(ma.Schema):
    allocation_id = fields.Int()
    wave_assignment_id = fields.Int(allow_none=True)
    allocation_status = fields.String(allow_none=True)
    allocation_type = fields.String(allow_none=True)
    allocation_move_type = fields.String(allow_none=True)
    allocation_quantity = fields.Int(allow_none=True)
    allocation_volume = fields.Int(allow_none=True)
    inventory_id = fields.Int(allow_none=True)
    order_id = fields.String(allow_none=True)
    orderline_id = fields.String(allow_none=True)
    product_id = fields.String(allow_none=True)
    product_description = fields.String(allow_none=True)
    product_cube = fields.Int(allow_none=True)
    product_length = fields.Int(allow_none=True)
    product_width = fields.Int(allow_none=True)
    product_height = fields.Int(allow_none=True)
    from_location_id = fields.String(allow_none=True)
    from_location_sort_sequence = fields.Int(allow_none=True)
    from_container_id = fields.String(allow_none=True)


class WaveAllocationsPayloadSchema(ma.Schema):
    wave = fields.Nested(WaveSummarySchema)
    allocations = fields.List(fields.Nested(WaveAllocationRowSchema))
    summary = fields.Dict()


WaveSummaryListEnvelope = wrap_schema_list(WaveSummarySchema)
WaveAllocationsEnvelope = wrap_schema_data(WaveAllocationsPayloadSchema)


def _serialize_wave(wave):
    return {
        'id': wave.id,
        'name': wave.name,
        'status': wave.status,
        'priority': wave.priority,
        'auto_allocate': wave.auto_allocate,
        'auto_cluster': wave.auto_cluster,
        'auto_release': wave.auto_release,
        'wave_profile_id': wave.wave_profile_id,
        'wave_strategy_id': wave.wave_strategy_id,
        **{
            name: getattr(wave, name).isoformat() if getattr(wave, name) else None
            for name in ('created_at', 'released_at', 'closed_at', 'cancelled_at', 'clustering_requested_at')
        },
    }


def wrap_data(data):
    return {"data": data}


def wrap_list(data, meta):
    return {"data": data, "meta": meta}


def _parse_csv_values(raw_value):
    if not raw_value:
        return []
    return [v.strip() for v in str(raw_value).split(",") if v.strip()]


def _check_wave_operation(*, clustering=False):
    """Keep installed wave workflow grants when callers migrate from the UI API."""
    try:
        if clustering:
            check_operational_access("picker", "supervisor", process_scripts=("Picking/bulk_picking.py",))
            return
        if getattr(g, "api_key_name", None) or (
            getattr(current_user, "is_authenticated", False) and current_user.has_role("admin")
        ):
            check_operational_access("supervisor")
            return
    except HTTPException as error:
        if error.code != 403:
            raise
    from .wave_management import wave_operation_required

    outcome = wave_operation_required(lambda: True)()
    if outcome is not True:
        abort(403, message="Wave operation access required")


def require_wave_operation(function):
    @wraps(function)
    @require_session_or_api_key
    def wrapped(*args, **kwargs):
        data = request.get_json(silent=True)
        clustering = (
            request.path.endswith('/status')
            and isinstance(data, dict)
            and str(data.get('status', '')).strip().upper() == 'CLUSTERING'
        )
        _check_wave_operation(clustering=clustering)
        return function(*args, **kwargs)

    return wrapped


def _record_command(command, *args, **kwargs):
    """Every successful wave mutation has durable audit, with optional replay."""
    from uuid import uuid4
    from Web.engine.integration.requests import record_request, request_actor

    actor = request_actor()
    user_id = getattr(current_user, 'id', None)
    if user_id is not None:
        actor = f'user:{user_id}'

    def apply():
        result = command(*args, **kwargs)
        result['audit'] = dict(
            actor=actor,
            changed_at=datetime.now(timezone.utc).isoformat(),
            reason=kwargs.get('reason') or command.__name__,
        )
        return result

    return record_request(
        db.session,
        actor,
        f'{request.method}:{request.path}',
        request.headers.get('Idempotency-Key') or uuid4().hex,
        {'args': args, 'kwargs': kwargs},
        apply,
        status_code=200,
    )


def _command_response(command, *args, **kwargs):
    try:
        result, status, replayed = _record_command(command, *args, **kwargs)
        return result, status, {'Idempotency-Replayed': str(replayed).lower()}
    except WaveOperationError as error:
        db.session.rollback()
        abort(error.status_code, message=str(error), errors=error.details)
    except ValueError as error:
        from Web.engine.integration.requests import RequestConflict

        db.session.rollback()
        abort(409 if isinstance(error, RequestConflict) else 422, message=str(error))
    except Exception:
        db.session.rollback()
        raise


@blp.route("")
class WaveDiscoveryView(MethodView):
    @require_session_or_api_key
    @blp.arguments(WaveDiscoveryParameters, location="query")
    @blp.response(200, WaveSummaryListEnvelope)
    def get(self, args):
        """
        Discover waves for downstream clustering/automation.

        Supports filtering by status and wave strategy ID with a hard return limit.
        """
        statuses = [s.upper() for s in _parse_csv_values(args.get("status"))]
        strategy_ids = _parse_csv_values(args.get("wave_strategy_id"))
        clustering_requested = args.get("clustering_requested")
        limit = int(args.get("limit", 50))
        sort = args.get("sort", "-priority,created_at")

        query = Waves.query

        if statuses:
            query = query.filter(Waves.status.in_(statuses))
        if strategy_ids:
            query = query.filter(Waves.wave_strategy_id.in_(strategy_ids))
        if clustering_requested is True:
            query = query.filter(Waves.clustering_requested_at.isnot(None))
        elif clustering_requested is False:
            query = query.filter(Waves.clustering_requested_at.is_(None))

        allowed_sort_fields = {
            "priority": Waves.priority,
            "-priority": Waves.priority.desc(),
            "created_at": Waves.created_at,
            "-created_at": Waves.created_at.desc(),
            "id": Waves.id,
            "-id": Waves.id.desc(),
            "status": Waves.status,
            "-status": Waves.status.desc(),
        }
        for sort_part in str(sort).split(","):
            sort_key = sort_part.strip()
            if sort_key in allowed_sort_fields:
                query = query.order_by(allowed_sort_fields[sort_key])

        rows = query.limit(limit).all()

        meta = {
            "filters": {
                "status": statuses,
                "wave_strategy_id": strategy_ids,
                "clustering_requested": clustering_requested,
                "limit": limit,
                "sort": sort,
            },
            "count": len(rows),
        }
        return wrap_list(rows, meta)

    @require_wave_operation
    @blp.arguments(WaveCreateSchema)
    @blp.response(200)
    def post(self, data):
        """Create an empty wave from a wave profile; add orders with POST /api/waves/{id}/orders."""
        return _command_response(create_wave, data['name'], data['wave_profile_id'],
                                 **{name: data[name] for name in
                                    ('priority', 'auto_allocate', 'auto_cluster', 'auto_release')})


@blp.route("/<int:wave_id>/allocations")
class WaveAllocationsView(MethodView):
    @require_session_or_api_key
    @blp.arguments(WaveAllocationsParameters, location="query")
    @blp.response(200, WaveAllocationsEnvelope)
    def get(self, args, wave_id: int):
        """
        Return a wave plus allocation-level detail used by clustering algorithms.

        The payload is intentionally denormalized so scheduler-side clustering can
        avoid additional lookups before task creation.
        """
        wave = Waves.query.get(wave_id)
        if not wave:
            abort(404, message="Wave not found")

        include_dimensions = bool(args.get("include_dimensions", True))

        requested_statuses = [s.upper() for s in _parse_csv_values(args.get("allocation_status"))]
        allocation_statuses = requested_statuses or sorted(list(ACTIVE_ALLOCATION_STATUSES))

        orderline = aliased(Orderlines)
        order = aliased(Orders)
        inv = aliased(Inventory)
        loc = aliased(Locations)
        prod = aliased(Products)

        allocation_rows = (
            db.session.query(
                Allocations.id.label("allocation_id"),
                Allocations.wave_assignment_id.label("wave_assignment_id"),
                Allocations.status.label("allocation_status"),
                Allocations.allocation_type.label("allocation_type"),
                Allocations.move_type.label("allocation_move_type"),
                Allocations.quantity.label("allocation_quantity"),
                Allocations.inventory_id.label("inventory_id"),
                Allocations.orderline_id.label("orderline_id"),
                orderline.order_id.label("order_id"),
                order.planned_outbound_shipment_id.label("planned_outbound_shipment_id"),
                inv.product_id.label("product_id"),
                prod.description.label("product_description"),
                prod.cube.label("product_cube"),
                prod.length.label("product_length"),
                prod.width.label("product_width"),
                prod.height.label("product_height"),
                inv.location_id.label("from_location_id"),
                loc.sort_sequence.label("from_location_sort_sequence"),
                inv.container_id.label("from_container_id"),
            )
            .join(orderline, Allocations.orderline_id == orderline.id)
            .join(order, order.id == orderline.order_id)
            .join(WaveOrderlines, WaveOrderlines.id == Allocations.wave_assignment_id)
            .join(inv, Allocations.inventory_id == inv.id)
            .outerjoin(loc, inv.location_id == loc.id)
            .outerjoin(prod, inv.product_id == prod.id)
            .filter(
                WaveOrderlines.wave_id == wave_id,
                Allocations.status.in_(allocation_statuses),
            )
            .order_by(
                orderline.order_id.asc(),
                loc.sort_sequence.asc(),
                Allocations.id.asc(),
            )
        )
        if args.get("uncovered_only"):
            covered = (
                select(TaskDetail.id)
                .join(TaskHeader)
                .where(
                    TaskDetail.allocation_id == Allocations.id,
                    TaskHeader.status.notin_(["CANCELLED", "COMPLETE"]),
                    TaskDetail.status.notin_(["CANCELLED", "COMPLETE", "SHORT"]),
                )
                .correlate(Allocations)
                .exists()
            )
            allocation_rows = allocation_rows.filter(Allocations.status != "COMMITTED", ~covered)
        allocation_rows = allocation_rows.all()

        allocations = []
        total_units = 0
        total_volume = 0
        for row in allocation_rows:
            cube_value = int(row.product_cube or 0)
            qty_value = int(row.allocation_quantity or 0)
            volume_value = cube_value * qty_value

            item = {
                "allocation_id": int(row.allocation_id),
                "wave_assignment_id": row.wave_assignment_id,
                "allocation_status": row.allocation_status,
                "allocation_type": row.allocation_type,
                "allocation_move_type": row.allocation_move_type,
                "allocation_quantity": qty_value,
                "allocation_volume": volume_value,
                "inventory_id": int(row.inventory_id) if row.inventory_id is not None else None,
                "order_id": row.order_id,
                "planned_outbound_shipment_id": row.planned_outbound_shipment_id,
                "orderline_id": row.orderline_id,
                "product_id": row.product_id,
                "product_description": row.product_description,
                "from_location_id": row.from_location_id,
                "from_location_sort_sequence": row.from_location_sort_sequence,
                "from_container_id": row.from_container_id,
            }

            if include_dimensions:
                item.update(
                    {
                        "product_cube": cube_value if row.product_cube is not None else None,
                        "product_length": row.product_length,
                        "product_width": row.product_width,
                        "product_height": row.product_height,
                    }
                )

            allocations.append(item)
            total_units += qty_value
            total_volume += volume_value

        payload = {
            "wave": wave,
            "allocations": allocations,
            "summary": {
                "allocation_count": len(allocations),
                "total_units": total_units,
                "total_volume": total_volume,
                "statuses_included": allocation_statuses,
                "include_dimensions": include_dimensions,
            },
        }
        return wrap_data(payload)


class WaveMembershipSchema(ma.Schema):
    order_ids = fields.List(
        fields.String(validate=validate.Length(min=1)), required=True, validate=validate.Length(min=1, max=500)
    )
    deallocate = fields.Boolean(load_default=False)


class WaveCommandSchema(ma.Schema):
    expected_current_status = fields.String(load_default=None, allow_none=True)


class WaveQueueSchema(ma.Schema):
    retry_failed = fields.Boolean(load_default=False)


@blp.route("/<int:wave_id>")
class WaveDetailView(MethodView):
    @require_session_or_api_key
    @blp.response(200)
    def get(self, wave_id):
        wave = Waves.query.get_or_404(wave_id)
        return dict(success=True, wave=_serialize_wave(wave), orders=serialize_wave_progress(wave_id))


@blp.route("/<int:wave_id>/orders")
class WaveOrdersView(MethodView):
    @require_session_or_api_key
    @blp.response(200)
    def get(self, wave_id):
        Waves.query.get_or_404(wave_id)
        return dict(success=True, orders=serialize_wave_progress(wave_id))

    @require_wave_operation
    @blp.arguments(WaveMembershipSchema)
    @blp.response(200)
    def post(self, data, wave_id):
        """Add up to 500 orders to a wave that has not been clustered or released.

        Only lines the wave's profile selects, with quantity not already in another wave, are added; added_order_ids lists the
        orders that were. Cancelled and held orders are refused. Allocation is queued too when the wave allocates automatically.
        """
        return _command_response(change_membership, wave_id, data['order_ids'])

    @require_wave_operation
    @blp.arguments(WaveMembershipSchema)
    @blp.response(200)
    def delete(self, data, wave_id):
        """Take orders out of a wave before clustering. deallocate also releases their reserved stock."""
        return _command_response(
            change_membership, wave_id, data['order_ids'], remove=True, deallocate=data['deallocate']
        )


@blp.route("/<int:wave_id>/release", methods=["POST"])
class WaveReleaseView(MethodView):
    @require_wave_operation
    @blp.arguments(WaveCommandSchema)
    @blp.response(200)
    def post(self, data, wave_id):
        """Release a wave's pick tasks to the floor, once it has been clustered."""
        _check_wave_operation()
        return _command_response(change_status, wave_id, 'RELEASED', **data)


@blp.route("/<int:wave_id>/cancel", methods=["POST"])
class WaveCancelView(MethodView):
    @require_wave_operation
    @blp.arguments(WaveCommandSchema)
    @blp.response(200)
    def post(self, data, wave_id):
        """Cancel a wave. Its orders can be waved again. Cancel any picking tasks first."""
        _check_wave_operation()
        return _command_response(change_status, wave_id, 'CANCELLED', **data)


@blp.route("/<int:wave_id>/allocate", methods=["POST"])
class WaveAllocateView(MethodView):
    @require_wave_operation
    @blp.arguments(WaveQueueSchema)
    @blp.response(200)
    def post(self, data, wave_id):
        """Queue a wave's orders for allocation, which reserves stock in the background.

        retry_failed also tries again the lines that were short.
        """
        _check_wave_operation()
        return _command_response(queue_wave, wave_id, **data)


class WaveClusterSchema(ma.Schema):
    allowed_containers = fields.String(required=True, validate=validate.Length(min=1))
    created_task_type = fields.String(load_default="PICK")
    task_header_status = fields.String(load_default="PLANNED")
    task_detail_status = fields.String(load_default="PLANNED")
    created_task_subtype = fields.String(load_default=None, allow_none=True)
    full_pallet_subtype = fields.String(
        load_default=None, allow_none=True,
        metadata={"description": "Give each pallet that is taken whole its own task, with this subtype."},
    )


@blp.route("/<int:wave_id>/cluster", methods=["POST"])
class WaveClusterView(MethodView):
    @require_wave_operation
    @blp.arguments(WaveClusterSchema)
    @blp.response(200)
    def post(self, data, wave_id):
        """Cluster a wave's uncovered allocations into order containers, in one transaction.

        Released waves get RELEASED tasks for whatever is allocated and
        uncovered; unreleased waves cluster only once fully allocated.
        """
        from Web.engine.movement.cluster_wave_by_order_container import cluster_wave_by_order_container

        if db.session.get(Waves, wave_id) is None:
            abort(404, message="Wave not found")
        return {"data": cluster_wave_by_order_container(wave_id, **data)}


@blp.route("/<int:wave_id>/allocation-status")
class WaveAllocationStatusView(MethodView):
    @require_session_or_api_key
    @blp.response(200)
    def get(self, wave_id):
        if db.session.get(Waves, wave_id) is None:
            abort(404, message="Wave not found")
        return {"data": allocation_status_for_wave(wave_id)}


@blp.route("/<int:wave_id>/status", methods=["PATCH"])
class WaveStatusUpdateView(MethodView):
    @require_wave_operation
    @blp.arguments(WaveStatusUpdateSchema)
    @blp.response(200)
    def patch(self, data, wave_id):
        """Move a wave on: CLUSTERING asks for pick tasks to be made once every line is allocated, RELEASED releases them.

        READY clears a clustering request, DEFER_REMAINDER takes out what could not be allocated, FINISH closes the wave and
        CANCELLED cancels it. preview shows what deferring or finishing would do.
        """
        _check_wave_operation(clustering=str(data['status']).strip().upper() == 'CLUSTERING')
        return _command_response(change_status, wave_id, **data)
