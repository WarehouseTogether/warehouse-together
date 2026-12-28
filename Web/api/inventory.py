from flask import jsonify, request
from flask.views import MethodView
from flask_smorest import Blueprint, abort
from sqlalchemy import case, func, or_
from sqlalchemy.exc import IntegrityError, OperationalError
from Web.engine.inventory.locking import is_lock_contention
from sqlalchemy.orm import joinedload
import json
from marshmallow import Schema, ValidationError, fields, validate, validates_schema

from Web.database import db
from Web.engine.integration.requests import RequestConflict, stock_command
from Web.engine.allocation.immediate import reallocate_orderlines
from Web.models import Allocations, Inventory, InventoryLots, InventoryTransactionLog
from Web.engine.inventory.service import (
    ACTIVE_ALLOCATION_STATUSES,
    ADJUSTMENT_SELECTION_MODES,
    SHORT_HOLD_ALLOCATION_TYPE,
    adjust_inventory,
    update_inventory_traceability,
)
from Web.engine.inventory.serials import integrity_conflict_message
from Web.api.serials import serial_abort_kwargs
from .auth_utils import require_session_or_api_key, require_operational_access
from .fields import WholeQuantity
from Web.api.schemas import (
    InventoryPaginationParameters, 
    PaginationParameters,
    InventoryRowSchema,
    wrap_schema_data,
    wrap_schema_list
)

blp = Blueprint(
    'inventory', 'inventory', url_prefix='/api/inventory',
    description='Inventory API'
)

# Envelopes for Swagger and AI documentation
InventoryListEnvelope = wrap_schema_list(InventoryRowSchema)
InventoryEnvelope = wrap_schema_data(InventoryRowSchema)


class InventoryQueryParameters(InventoryPaginationParameters):
    q = fields.String(validate=validate.Length(min=1, max=255),
                      metadata={'description': 'Search product or container identifiers.'})


class InventoryTransactionParameters(PaginationParameters):
    inventory_id = fields.Integer(data_key='filter[inventory_id]')
    transaction_id = fields.Integer(data_key='filter[transaction_id]')
    request_id = fields.String(data_key='filter[request_id]')
    event_type = fields.String(data_key='filter[event_type]', validate=validate.OneOf(['INSERT', 'UPDATE', 'DELETE']))
    change_type = fields.String(data_key='filter[change_type]')
    reason_code = fields.String(data_key='filter[reason_code]')
    product_id = fields.String(data_key='filter[product_id]')
    owner_id = fields.String(data_key='filter[owner_id]')
    location_id = fields.String(data_key='filter[location_id]')
    container_id = fields.String(data_key='filter[container_id]')
    receipt_id = fields.String(data_key='filter[receipt_id]')
    changed_at_from = fields.DateTime(data_key='filter[changed_at_from]')
    changed_at_to = fields.DateTime(data_key='filter[changed_at_to]')
    serial_number = fields.String(data_key='filter[serial_number]')


class InventoryTransactionSchema(Schema):
    id = fields.Integer()
    transaction_id = fields.Integer()
    inventory_id = fields.Integer()
    changed_at = fields.DateTime()
    event_type = fields.String()
    change_type = fields.String(allow_none=True)
    reason_code = fields.String(allow_none=True)
    request_id = fields.String(allow_none=True)
    changed_by_user_id = fields.Integer(allow_none=True)
    changed_by_username = fields.String(allow_none=True)
    change_source = fields.String(allow_none=True)
    from_product_id = fields.String(allow_none=True)
    to_product_id = fields.String(allow_none=True)
    from_location_id = fields.String(allow_none=True)
    to_location_id = fields.String(allow_none=True)
    from_container_id = fields.String(allow_none=True)
    to_container_id = fields.String(allow_none=True)
    from_receipt_id = fields.String(allow_none=True)
    to_receipt_id = fields.String(allow_none=True)
    from_quantity = fields.Integer(allow_none=True)
    to_quantity = fields.Integer(allow_none=True)
    quantity_change = fields.Integer()
    serial_number = fields.String(allow_none=True)
    old_row = fields.Dict(allow_none=True)
    new_row = fields.Dict(allow_none=True)


@blp.route('/transactions')
class InventoryTransactionsView(MethodView):
    @require_session_or_api_key
    @blp.arguments(InventoryTransactionParameters, location='query')
    @blp.response(200, wrap_schema_list(InventoryTransactionSchema))
    def get(self, args):
        """Read committed stock history, including both sides of a movement or deletion.

        This is an audit collection. Database-generated IDs are not a safe
        commit-order checkpoint for concurrent transactions; use the event feed
        for durable incremental integration.
        """
        query = db.session.query(InventoryTransactionLog)
        for name in ('inventory_id', 'transaction_id', 'request_id', 'event_type', 'change_type', 'reason_code'):
            if name in args:
                query = query.filter(getattr(InventoryTransactionLog, name) == args[name])
        for name in ('product_id', 'location_id', 'container_id', 'receipt_id'):
            if name in args:
                query = query.filter(or_(
                    getattr(InventoryTransactionLog, 'from_' + name) == args[name],
                    getattr(InventoryTransactionLog, 'to_' + name) == args[name],
                ))
        if args.get('serial_number'):
            query = query.filter(
                InventoryTransactionLog.serial_number.isnot(None),
                func.upper(InventoryTransactionLog.serial_number) == func.upper(args['serial_number'].strip()),
            )
        if 'owner_id' in args:
            query = query.filter(or_(
                InventoryTransactionLog.old_row['owner_id'].astext == args['owner_id'],
                InventoryTransactionLog.new_row['owner_id'].astext == args['owner_id'],
            ))
        if args.get('changed_at_from'):
            query = query.filter(InventoryTransactionLog.changed_at >= args['changed_at_from'])
        if args.get('changed_at_to'):
            query = query.filter(InventoryTransactionLog.changed_at <= args['changed_at_to'])
        sort = args.get('sort') or '-id'
        if sort.lstrip('-') not in {'id', 'changed_at', 'transaction_id'}:
            abort(422, message='sort must be id, changed_at or transaction_id (optionally prefixed with -)')
        column = getattr(InventoryTransactionLog, sort.lstrip('-'))
        query = query.order_by(column.desc() if sort.startswith('-') else column.asc(), InventoryTransactionLog.id)
        number, size = args['page_number'], args['page_size']
        total = query.order_by(None).count()
        return wrap_list(query.limit(size).offset((number - 1) * size).all(), {
            'page': {'number': number, 'size': size, 'total': total, 'total_pages': (total + size - 1) // size},
        })


@blp.route('/transactions/<int:transaction_id>')
class InventoryTransactionDetailView(MethodView):
    @require_session_or_api_key
    @blp.response(200, wrap_schema_data(InventoryTransactionSchema))
    def get(self, transaction_id):
        row = db.session.get(InventoryTransactionLog, transaction_id)
        if row is None:
            abort(404, message='Inventory transaction not found')
        return {'data': row}


class ConditionChangeSchema(Schema):
    condition_code = fields.String(required=True)
    quantity = WholeQuantity(required=True)
    expected_condition_code = fields.String(required=True)
    reason_code = fields.String(required=True)
    request_id = fields.String(required=True)


class InventoryPatchEnvelope(Schema):
    data = fields.Nested(InventoryRowSchema, allow_none=True)
    condition_change = fields.Dict()


class InventoryTraceabilityUpdateSchema(Schema):
    condition_change = fields.Nested(ConditionChangeSchema, required=False)
    expiry_date = fields.Date(required=False, allow_none=True)
    lot_attributes = fields.Dict(required=False, allow_none=True)

    @validates_schema
    def validate_payload(self, data, **kwargs):
        if "condition_change" in data and len(data) != 1:
            raise ValidationError("Submit a condition change separately from traceability edits")
        if not data:
            raise ValidationError("At least one updatable field is required")


class InventoryAdjustmentSchema(Schema):
    condition_code = fields.String(required=False)
    product_id = fields.String(required=True)
    location_id = fields.String(required=True)
    owner_id = fields.String(required=True)
    quantity_change = WholeQuantity(required=True)
    reason_code = fields.String(required=True)
    reason_code_type = fields.String(required=False, allow_none=True)
    reconciliation_mode = fields.String(
        required=True,
        validate=validate.OneOf(["DIRECT", "SUSPEND"]),
    )
    selection_mode = fields.String(
        required=False,
        load_default="STRICT",
        validate=validate.OneOf(sorted(ADJUSTMENT_SELECTION_MODES)),
    )
    inventory_id = fields.Integer(required=False, allow_none=True)
    expected_quantity = WholeQuantity(required=False, allow_none=True)
    expected_scope_quantity = WholeQuantity(
        required=False,
        allow_none=True,
        metadata={"description": "On-hand the caller read for this scope; a different current on-hand rejects the adjustment."},
    )
    container_id = fields.String(required=False, allow_none=True)
    receipt_id = fields.String(required=False, allow_none=True)
    lot_code = fields.String(required=False, allow_none=True)
    expiry_date = fields.Date(required=False, allow_none=True)
    lot_attributes = fields.Dict(required=False, allow_none=True)
    serial_numbers = fields.List(
        fields.String(validate=validate.Length(min=1, max=500)),
        required=False,
        validate=validate.Length(max=1000),
        metadata={"description": "One serial per unit written off or found; names serial lines to remove."},
    )

    @validates_schema
    def validate_payload(self, data, **kwargs):
        if int(data.get("quantity_change") or 0) == 0:
            raise ValidationError({"quantity_change": ["quantity_change must not be 0"]})


class InventoryAdjustmentResultSchema(Schema):
    operation_type = fields.String()
    reconciliation_mode = fields.String()
    selection_mode = fields.String()
    quantity_change = fields.Integer()
    moved_quantity = fields.Integer()
    adjusted_quantity = fields.Integer()
    source_location_id = fields.String(allow_none=True)
    destination_location_id = fields.String(allow_none=True)
    source_inventory_ids = fields.List(fields.Integer())
    destination_inventory_ids = fields.List(fields.Integer())
    serial_numbers = fields.List(fields.String())
    released_short_hold_ids = fields.List(fields.Integer(), metadata={
        "description": "Short-pick holds this decrease confirmed as lost.",
    })
    reallocated_allocation_ids = fields.List(fields.Integer(), metadata={
        "description": "Allocations this decrease cut; their order lines were queued for allocation again.",
    })
    requeued_orderline_ids = fields.List(fields.String(), metadata={
        "description": "Order lines this decrease took stock from; they were allocated again straight after it.",
    })
    unnamed_serial_quantity = fields.Integer(metadata={
        "description": "Units of a serial-recording product adjusted without naming serials; review them.",
    })
    source_rows = fields.List(fields.Nested(InventoryRowSchema))
    destination_rows = fields.List(fields.Nested(InventoryRowSchema))


InventoryAdjustmentEnvelope = wrap_schema_data(InventoryAdjustmentResultSchema)


def wrap_list(data, meta):
    return {"data": data, "meta": meta}


def _attach_computed_quantities(inventory_row, allocated_quantity: int = 0, held_quantity: int = 0):
    allocated_value = int(allocated_quantity or 0)
    held_value = int(held_quantity or 0)
    quantity_value = int(inventory_row.quantity or 0)
    inventory_row.allocated_quantity = allocated_value
    inventory_row.held_quantity = held_value
    inventory_row.unallocated_quantity = max(0, quantity_value - allocated_value - held_value)
    return inventory_row


def _is_hold():
    return Allocations.allocation_type == SHORT_HOLD_ALLOCATION_TYPE


def _reserved_sums():
    """Order/replenishment allocations and short-pick holds, summed apart.

    Held units are still in the location (pending a count), not reserved for
    an order, so they are reported as held rather than allocated.
    """
    return (
        func.coalesce(func.sum(case((_is_hold(), 0), else_=Allocations.quantity)), 0).label("allocated_quantity"),
        func.coalesce(func.sum(case((_is_hold(), Allocations.quantity), else_=0)), 0).label("held_quantity"),
    )


def _effective_attributes_filter(parsed_attributes):
    return Inventory.lot.has(InventoryLots.attributes.contains(parsed_attributes))


def _load_inventory_rows_by_ids(inventory_ids):
    if not inventory_ids:
        return []

    normalized_ids = list(dict.fromkeys(int(inventory_id) for inventory_id in inventory_ids))
    alloc_subq = (
        db.session.query(
            Allocations.inventory_id.label("inventory_id"),
            *_reserved_sums(),
        )
        .filter(
            Allocations.inventory_id.in_(normalized_ids),
            Allocations.status.in_(list(ACTIVE_ALLOCATION_STATUSES)),
        )
        .group_by(Allocations.inventory_id)
        .subquery()
    )

    rows = (
        db.session.query(
            Inventory,
            func.coalesce(alloc_subq.c.allocated_quantity, 0).label("allocated_quantity"),
            func.coalesce(alloc_subq.c.held_quantity, 0).label("held_quantity"),
        )
        .outerjoin(alloc_subq, alloc_subq.c.inventory_id == Inventory.id)
        .options(
            joinedload(Inventory.product),
            joinedload(Inventory.location),
            joinedload(Inventory.container),
            joinedload(Inventory.receipt),
            joinedload(Inventory.lot),
        )
        .filter(Inventory.id.in_(normalized_ids))
        .order_by(Inventory.id.asc())
        .all()
    )

    enriched_rows = []
    for inventory_row, allocated_quantity, held_quantity in rows:
        _attach_computed_quantities(inventory_row, allocated_quantity, held_quantity)
        enriched_rows.append(inventory_row)
    return enriched_rows


@blp.route('')
class InventoryView(MethodView):

    @require_session_or_api_key
    @blp.arguments(InventoryQueryParameters, location='query')
    @blp.response(200, InventoryListEnvelope)
    def get(self, args):
        """List inventory rows with allocation data, filtering and pagination"""
        page_number = args.get('page_number', 1)
        page_size = args.get('page_size', 50)
        sort = args.get('sort')
        include = args.get('include')

        product_id = args.get('product_id')
        owner_id = args.get('owner_id')
        location_id = args.get('location_id')
        container_id = args.get('container_id')
        receipt_id = args.get('receipt_id')
        lot_id = args.get('lot_id')
        lot_code = args.get('lot_code')
        qty_min = args.get('qty_min')
        qty_max = args.get('qty_max')
        expiry_date_from = args.get('expiry_date_from')
        expiry_date_to = args.get('expiry_date_to')
        last_moved_from = args.get('last_moved_from')
        last_moved_to = args.get('last_moved_to')
        has_container = args.get('has_container')
        attributes_filter = args.get('attributes')

        alloc_subq = (
            db.session.query(
                Allocations.inventory_id.label("inventory_id"),
                *_reserved_sums(),
            )
            .filter(Allocations.status.in_(list(ACTIVE_ALLOCATION_STATUSES)))
            .group_by(Allocations.inventory_id)
            .subquery()
        )

        allocated_expr = func.coalesce(alloc_subq.c.allocated_quantity, 0)
        held_expr = func.coalesce(alloc_subq.c.held_quantity, 0)
        unallocated_expr = case(
            (Inventory.quantity - allocated_expr - held_expr < 0, 0),
            else_=Inventory.quantity - allocated_expr - held_expr
        )

        query = (
            db.session.query(Inventory, allocated_expr.label("allocated_quantity"), held_expr.label("held_quantity"))
            .outerjoin(alloc_subq, alloc_subq.c.inventory_id == Inventory.id)
            .options(joinedload(Inventory.lot))
        )

        if product_id:
            query = query.filter(Inventory.product_id == product_id)
        if args.get('q'):
            pattern = '%' + args['q'].replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
            query = query.filter(or_(Inventory.product_id.ilike(pattern, escape='\\'),
                                     Inventory.container_id.ilike(pattern, escape='\\')))
        if args.get("condition_code"):
            query = query.filter(Inventory.condition_code == args["condition_code"])
        if args.get("serial_number"):
            query = query.filter(
                Inventory.serial_number.isnot(None),
                func.upper(Inventory.serial_number) == func.upper(args["serial_number"].strip()),
            )
        if owner_id:
            query = query.filter(Inventory.owner_id == owner_id)
        if location_id:
            query = query.filter(Inventory.location_id == location_id)
        if container_id:
            query = query.filter(Inventory.container_id == container_id)
        if receipt_id:
            query = query.filter(Inventory.receipt_id == receipt_id)
        if lot_id is not None:
            query = query.filter(Inventory.lot_id == lot_id)
        if lot_code:
            query = query.filter(Inventory.lot.has(lot_code=lot_code))
        if qty_min is not None:
            query = query.filter(Inventory.quantity >= qty_min)
        if qty_max is not None:
            query = query.filter(Inventory.quantity <= qty_max)
        if expiry_date_from:
            query = query.filter(Inventory.expiry_date >= expiry_date_from)
        if expiry_date_to:
            query = query.filter(Inventory.expiry_date <= expiry_date_to)
        if last_moved_from:
            query = query.filter(Inventory.last_moved >= last_moved_from)
        if last_moved_to:
            query = query.filter(Inventory.last_moved <= last_moved_to)
        if has_container is True:
            query = query.filter(Inventory.container_id.isnot(None))
        if has_container is False:
            query = query.filter(Inventory.container_id.is_(None))

        if attributes_filter:
            try:
                parsed_attributes = json.loads(attributes_filter)
            except json.JSONDecodeError:
                abort(422, message="Validation failed", errors={"filter[attributes]": "Invalid JSON"})
            if not isinstance(parsed_attributes, dict):
                abort(422, message="Validation failed", errors={"filter[attributes]": "Expected a JSON object"})
            query = query.filter(_effective_attributes_filter(parsed_attributes))

        include_set = set()
        if include:
            include_set = {item.strip() for item in include.split(",") if item.strip()}

        if "product" in include_set:
            query = query.options(joinedload(Inventory.product))
        if "location" in include_set:
            query = query.options(joinedload(Inventory.location))
        if "container" in include_set:
            query = query.options(joinedload(Inventory.container))
        if "lot" in include_set:
            query = query.options(joinedload(Inventory.lot))
        if "receipt" in include_set:
            query = query.options(joinedload(Inventory.receipt))
        if "allocations" in include_set:
            query = query.options(
                joinedload(
                    Inventory.allocations.and_(Allocations.status.in_(ACTIVE_ALLOCATION_STATUSES))
                ).joinedload(Allocations.orderline)
            )

        allowed_sort_fields = {
            "id": Inventory.id,
            "product_id": Inventory.product_id,
            "owner_id": Inventory.owner_id,
            "location_id": Inventory.location_id,
            "container_id": Inventory.container_id,
            "receipt_id": Inventory.receipt_id,
            "lot_id": Inventory.lot_id,
            "expiry_date": Inventory.expiry_date,
            "quantity": Inventory.quantity,
            "last_moved": Inventory.last_moved,
            "creation_date": Inventory.creation_date,
            "allocated_quantity": allocated_expr,
            "held_quantity": held_expr,
            "unallocated_quantity": unallocated_expr,
        }

        order_by = []
        if sort:
            for raw_field in sort.split(","):
                field = raw_field.strip()
                if not field:
                    continue
                direction = "asc"
                if field.startswith("-"):
                    direction = "desc"
                    field = field[1:]
                sort_col = allowed_sort_fields.get(field)
                if sort_col is None:
                    continue
                order_by.append(sort_col.desc() if direction == "desc" else sort_col.asc())

        if order_by:
            query = query.order_by(*order_by)
        else:
            query = query.order_by(Inventory.id.asc())

        total = query.order_by(None).count()
        total_pages = (total + page_size - 1) // page_size
        paginated = query.limit(page_size).offset((page_number - 1) * page_size).all()

        # Build list of ORM objects with computed fields attached
        enriched_rows = []
        for inventory_row, allocated_quantity, held_quantity in paginated:
            _attach_computed_quantities(inventory_row, allocated_quantity, held_quantity)

            enriched_rows.append(inventory_row)

        meta = {
            "page": {
                "number": page_number,
                "size": page_size,
                "total": total,
                "total_pages": total_pages
            }
        }

        # Let flask-smorest / marshmallow serialize (avoid double-dump)
        return wrap_list(enriched_rows, meta)


@blp.route('/<int:inventory_id>')
class InventoryDetailView(MethodView):

    @require_session_or_api_key
    @blp.response(200, InventoryEnvelope)
    def get(self, inventory_id):
        rows = _load_inventory_rows_by_ids([inventory_id])
        if not rows:
            abort(404, message='Inventory row not found')
        return {'data': rows[0]}

    @require_operational_access("inventory_controller", "supervisor")
    @blp.arguments(InventoryTraceabilityUpdateSchema)
    @blp.response(200, InventoryPatchEnvelope)
    def patch(self, data, inventory_id):
        """Correct the expiry date, lot details or condition of one stock record. Quantity does not change."""
        try:
            if "condition_change" in data:
                return _apply_condition_change(inventory_id, data['condition_change'])
            update_kwargs = {}
            if "expiry_date" in data:
                update_kwargs["expiry_date"] = data["expiry_date"]
            if "lot_attributes" in data:
                update_kwargs["lot_attributes"] = data["lot_attributes"]

            update_inventory_traceability(
                inventory_id,
                change_source="api.inventory.patch",
                **update_kwargs,
            )

            allocated_quantity, held_quantity = (
                db.session.query(*_reserved_sums())
                .filter(
                    Allocations.inventory_id == inventory_id,
                    Allocations.status.in_(list(ACTIVE_ALLOCATION_STATUSES)),
                )
                .one()
            )
            inventory_row = (
                db.session.query(Inventory)
                .options(
                    joinedload(Inventory.product),
                    joinedload(Inventory.location),
                    joinedload(Inventory.container),
                    joinedload(Inventory.receipt),
                    joinedload(Inventory.lot),
                )
                .filter(Inventory.id == inventory_id)
                .first()
            )
            if inventory_row is None:
                abort(404, message="Inventory row not found")

            _attach_computed_quantities(inventory_row, allocated_quantity, held_quantity)
            return {"data": inventory_row}
        except ValueError as exc:
            db.session.rollback()
            abort(400, message=str(exc))


def _apply_condition_change(inventory_id, data):
    from Web.engine.inventory.conditions import change_condition

    result = change_condition(inventory_id, **data)
    rows = _load_inventory_rows_by_ids([result['inventory_id']])
    return {'data': rows[0] if rows else None, 'condition_change': result}


@blp.route('/<int:inventory_id>/condition-changes')
class InventoryConditionChangesView(MethodView):
    @require_operational_access('inventory_controller', 'supervisor')
    @blp.arguments(ConditionChangeSchema)
    @blp.response(200, InventoryPatchEnvelope)
    def post(self, data, inventory_id):
        """Change stock condition atomically, splitting the requested quantity when necessary.

        Reuse request_id with identical content to recover a committed result.
        expected_condition_code rejects a stale stock selection.
        """
        try:
            return _apply_condition_change(inventory_id, data)
        except ValueError as exc:
            db.session.rollback()
            abort(400, message=str(exc))


@blp.route('/adjust')
class InventoryAdjustView(MethodView):

    @require_operational_access("inventory_controller", "supervisor", process_scripts=("Stock/inventory_adjustment.py",))
    @blp.arguments(InventoryAdjustmentSchema)
    @blp.response(200, InventoryAdjustmentEnvelope)
    def post(self, data):
        """Adjust the quantity of stock held, with a reason."""
        def apply(**options):
            result = adjust_inventory(**data, change_source="api.inventory.adjust", **options)
            result["source_rows"] = _load_inventory_rows_by_ids(result.get("source_inventory_ids") or [])
            result["destination_rows"] = _load_inventory_rows_by_ids(result.get("destination_inventory_ids") or [])
            return result

        try:
            result, replayed = stock_command("inventory.adjust", data, apply, InventoryAdjustmentResultSchema)
            if not replayed:
                reallocate_orderlines(result.get("requeued_orderline_ids"))
            if "Idempotency-Key" in request.headers:
                return jsonify(data=result)
            return {"data": result}
        except RequestConflict as exc:
            abort(409, message=str(exc))
        except ValueError as exc:
            db.session.rollback()
            abort(400, message=str(exc), **serial_abort_kwargs(exc, data.get("serial_numbers")))
        except IntegrityError as exc:
            # A concurrent writer won a serial or stock constraint; nothing was saved.
            db.session.rollback()
            abort(409, message=integrity_conflict_message(exc))
        except OperationalError as exc:
            if not is_lock_contention(exc):
                raise
            db.session.rollback()
            abort(409, message="Stock is being changed by another operation; retry")
