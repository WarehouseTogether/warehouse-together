from flask import request, jsonify
from Web.engine.integration.requests import record_request, request_actor, RequestConflict
from flask.views import MethodView
from flask_smorest import Blueprint, abort
from .auth_utils import require_session_or_api_key, require_operational_access  # Add authentication import
from marshmallow import Schema, fields, pre_load, validate
from sqlalchemy import func, or_
from sqlalchemy.orm import joinedload, selectinload
from Web.models import InboundOrderLines, InboundShipmentLine, InboundShipments
from Web.database import db
from Web.engine.receiving.scheduling import validate_booking, ReceivingSlotConflict
from Web.api.schemas import InboundShipmentPaginationParameters, InboundShipmentSchema, InboundShipmentLineSchema, PositiveWholeNumber, wrap_schema_data, wrap_schema_list
from Web.engine.receiving import shipment_documents as documents
from sqlalchemy.exc import IntegrityError


blp = Blueprint(
    'inbound_shipments', 'inbound_shipments', url_prefix='/api/inbound-shipments',
    description='Inbound Shipments API'
)

InboundShipmentEnvelope = wrap_schema_data(InboundShipmentSchema)
InboundShipmentListEnvelope = wrap_schema_list(InboundShipmentSchema)


class ShipmentLineWriteSchema(Schema):
    id = fields.String(validate=validate.Length(min=1, max=255))
    product_id = fields.String(validate=validate.Length(min=1))
    owner_id = fields.String(allow_none=True)
    inbound_order_line_id = fields.String(allow_none=True)
    expected_quantity = PositiveWholeNumber(required=True, validate=validate.Range(min=1))
    container_number = fields.String(allow_none=True)
    expected_attributes = fields.Dict(keys=fields.String(), allow_none=False)


class ShipmentCreateSchema(Schema):
    id = fields.String(validate=validate.Length(min=1, max=255))
    reference = fields.String(allow_none=True)
    client_id = fields.String(allow_none=True)
    type = fields.String()
    status = fields.String()
    planned_start_at = fields.DateTime(allow_none=True)
    planned_end_at = fields.DateTime(allow_none=True)
    receiving_slot_id = fields.String(allow_none=True)
    indicative_quantity = fields.Integer(allow_none=True, validate=validate.Range(min=0))
    lines = fields.List(fields.Nested(ShipmentLineWriteSchema), validate=validate.Length(max=500))

    @pre_load
    def normalize_empty(self, data, **kwargs):
        return {key: None if value == '' and key in {
            'reference', 'planned_start_at', 'planned_end_at', 'receiving_slot_id', 'indicative_quantity'
        } else value for key, value in data.items()}


def _mutate(operation, *args, **kwargs):
    try:
        result = operation(*args, **kwargs)
        db.session.commit()
        return {'data': result}
    except LookupError as exc:
        db.session.rollback()
        abort(404, message=str(exc))
    except (documents.ShipmentConflict, ReceivingSlotConflict, RequestConflict, IntegrityError) as exc:
        db.session.rollback()
        abort(409, message='Document conflicts with an existing record' if isinstance(exc, IntegrityError) else str(exc))
    except ValueError as exc:
        db.session.rollback()
        abort(422, message=str(exc))


@blp.route('')
class ShipmentListView(MethodView):
    @require_operational_access("receiver", "supervisor")
    @blp.arguments(ShipmentCreateSchema)
    @blp.response(201, InboundShipmentEnvelope)
    def post(self, data):
        """Create a shipment or ASN and all of its planned lines atomically."""
        if request.headers.get('Idempotency-Key'):
            def create_once():
                payload, status, replayed = record_request(db.session, request_actor(), 'inbound-shipments.create',
                    request.headers['Idempotency-Key'], data,
                    lambda: {'data': InboundShipmentSchema().dump(documents.create_shipment(data))})
                response = jsonify(payload)
                response.status_code = status
                response.headers['Idempotency-Replayed'] = str(replayed).lower()
                return response
            return _mutate(create_once)['data']
        return _mutate(documents.create_shipment, data)

    @require_session_or_api_key
    @blp.arguments(InboundShipmentPaginationParameters, location='query')
    @blp.response(200, InboundShipmentListEnvelope)
    def get(self, params):
        page = params.get('page_number', 1)
        size = params.get('page_size', 50)
        status = params.get('status')
        client_id = params.get('client_id')
        planned_from = params.get('planned_from')
        planned_to = params.get('planned_to')
        receiving_slot_id = params.get('receiving_slot_id')
        container_number = params.get('container_number')
        product_id = params.get('product_id')
        owner_id = params.get('owner_id')
        inbound_order_id = params.get('inbound_order_id')
        sort = params.get('sort')

        query = InboundShipments.query.options(
            joinedload(InboundShipments.receiving_slot),
            selectinload(InboundShipments.lines).joinedload(InboundShipmentLine.product),
            selectinload(InboundShipments.lines).selectinload(InboundShipmentLine.receipts),
        )
        if status:
            query = query.filter(InboundShipments.status == status)
        if client_id:
            query = query.filter(InboundShipments.client_id == client_id)
        if receiving_slot_id:
            query = query.filter(InboundShipments.receiving_slot_id == receiving_slot_id)
        if container_number:
            normalized_container = str(container_number).strip().upper()
            query = query.filter(
                InboundShipments.lines.any(
                    func.upper(func.btrim(InboundShipmentLine.container_number)) == normalized_container
                )
            )
        if product_id:
            query = query.filter(InboundShipments.lines.any(InboundShipmentLine.product_id == product_id))
        if owner_id:
            query = query.filter(InboundShipments.lines.any(InboundShipmentLine.owner_id == owner_id))
        if inbound_order_id:
            query = query.filter(
                InboundShipments.lines.any(
                    InboundShipmentLine.inbound_order_line_id.in_(
                        db.session.query(InboundOrderLines.id).filter(
                            InboundOrderLines.inbound_order_id == inbound_order_id
                        )
                    )
                )
            )
        if planned_from:
            query = query.filter(
                or_(
                    InboundShipments.planned_end_at.is_(None),
                    InboundShipments.planned_end_at >= planned_from,
                )
            )
        if planned_to:
            query = query.filter(InboundShipments.planned_start_at < planned_to)

        allowed_sort_fields = {
            'reference': InboundShipments.reference.asc(),
            '-reference': InboundShipments.reference.desc(),
            'planned_start_at': InboundShipments.planned_start_at.asc().nullslast(),
            '-planned_start_at': InboundShipments.planned_start_at.desc().nullslast(),
        }
        query = query.order_by(allowed_sort_fields.get(sort, InboundShipments.reference.asc()))

        total = query.count()
        rows = query.limit(size).offset((page - 1) * size).all()
        return {
            "data": rows,
            "meta": {
                "page": {
                    "number": page,
                    "size": size,
                    "total": total,
                    "total_pages": (total + size - 1) // size,
                }
            },
        }

class InboundShipmentScheduleUpdateSchema(Schema):
    planned_start_at = fields.DateTime(required=False, allow_none=True)
    planned_end_at = fields.DateTime(required=False, allow_none=True)
    receiving_slot_id = fields.String(required=False, allow_none=True)
    status = fields.String(required=False, allow_none=True)
    reference = fields.String(required=False, allow_none=True)
    client_id = fields.String(required=False, allow_none=True)
    type = fields.String(required=False, allow_none=True)
    indicative_quantity = fields.Integer(required=False, allow_none=True, validate=validate.Range(min=0))

    @pre_load
    def blank_strings_to_none(self, data, **kwargs):
        """Form action_rest payloads often send cleared fields as empty strings."""
        if not isinstance(data, dict):
            return data
        cleaned = dict(data)
        for key in (
            "planned_start_at",
            "planned_end_at",
            "receiving_slot_id",
            "status",
            "reference",
            "client_id",
            "type",
            "indicative_quantity",
        ):
            if key in cleaned and cleaned[key] == "":
                cleaned[key] = None
        return cleaned


@blp.route('/<string:shipment_id>')
class ShipmentView(MethodView):

    @require_session_or_api_key  # Add authentication
    @blp.response(200, InboundShipmentEnvelope)
    def get(self, shipment_id):
        """Get a shipment by id or reference."""
        shipment = InboundShipments.query.filter(
            or_(InboundShipments.id == shipment_id, InboundShipments.reference == shipment_id)
        ).first()
        if not shipment:
            abort(404, message="Shipment not found")
        return {"data": shipment}

    @require_operational_access("receiver", "supervisor", process_scripts=("Receive/inbound_arrival.py",))
    @blp.arguments(InboundShipmentScheduleUpdateSchema)
    @blp.response(200, InboundShipmentEnvelope)
    def patch(self, data, shipment_id):
        """Change an inbound shipment's status, planned times or receiving slot."""
        shipment = InboundShipments.query.filter_by(id=shipment_id).with_for_update().populate_existing().first()
        if shipment is None:
            abort(404, message="Shipment not found")

        if "client_id" in data and data["client_id"] != shipment.client_id:
            abort(422, message="Changing the shipment client is not allowed")
        if "status" in data and data["status"]:
            data["status"] = data["status"].strip().upper()
            if data["status"] not in {"OPEN", "ARRIVED", "IN_PROGRESS", "RECEIVING", "ON_HOLD", "CLOSED", "CANCELLED"}:
                abort(422, message="Unsupported inbound shipment status")
        if str(shipment.status or '').upper() == 'CANCELLED' and data.get('status') not in (None, 'CANCELLED') and getattr(shipment, 'lines', None):
            abort(409, message="Cancelled shipments with planned lines cannot be reopened; create a new shipment")
        if "type" in data and data["type"] and data["type"] != shipment.type and getattr(shipment, 'lines', None):
            abort(409, message="Shipment type cannot change after lines have been added")

        planned_start_at = data.get("planned_start_at", shipment.planned_start_at)
        planned_end_at = data.get("planned_end_at", shipment.planned_end_at)
        receiving_slot_id = data.get("receiving_slot_id", shipment.receiving_slot_id)
        if receiving_slot_id == "":
            receiving_slot_id = None

        effective_status = data.get("status") or shipment.status
        booking_changed = any(field in data for field in (
            "planned_start_at", "planned_end_at", "receiving_slot_id", "status",
        ))
        if booking_changed:
            try:
                validate_booking(
                    receiving_slot_id=receiving_slot_id,
                    planned_start_at=planned_start_at,
                    planned_end_at=planned_end_at,
                    status=effective_status,
                    shipment_id=shipment.id,
                )
            except ReceivingSlotConflict as exc:
                db.session.rollback()
                abort(409, message=str(exc))
            except ValueError as exc:
                db.session.rollback()
                abort(422, message=str(exc))

        if "receiving_slot_id" in data:
            shipment.receiving_slot_id = receiving_slot_id
        if "planned_start_at" in data:
            shipment.planned_start_at = planned_start_at
        if "planned_end_at" in data:
            shipment.planned_end_at = planned_end_at
        if "status" in data:
            new_status = data.get("status")
            if new_status is not None and new_status != "":
                shipment.status = new_status
        if "type" in data:
            new_type = data.get("type")
            if new_type is not None and new_type != "":
                shipment.type = new_type
        if "reference" in data:
            shipment.reference = (data.get("reference") or "").strip() or None
        if "client_id" in data:
            shipment.client_id = (data.get("client_id") or "").strip() or None
        if "indicative_quantity" in data:
            shipment.indicative_quantity = data.get("indicative_quantity")

        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            abort(409, message="Shipment reference conflicts with an existing record")
        return {"data": shipment}


@blp.route('/<string:shipment_id>/lines')
class ShipmentLinesView(MethodView):
    @require_operational_access("receiver", "supervisor")
    @blp.arguments(ShipmentLineWriteSchema)
    @blp.response(201, wrap_schema_data(InboundShipmentLineSchema))
    def post(self, data, shipment_id):
        """Add a planned line to an inbound shipment."""
        return _mutate(documents.create_line, shipment_id, data)


@blp.route('/<string:shipment_id>/lines/<string:line_id>')
class ShipmentLineView(MethodView):
    @require_operational_access("receiver", "supervisor")
    @blp.arguments(ShipmentLineWriteSchema(partial=True))
    @blp.response(200, wrap_schema_data(InboundShipmentLineSchema))
    def patch(self, data, shipment_id, line_id):
        """Change a planned line on an inbound shipment."""
        return _mutate(documents.update_line, shipment_id, line_id, data)

    @require_operational_access("receiver", "supervisor")
    @blp.response(204)
    def delete(self, shipment_id, line_id):
        """Remove a planned line from an inbound shipment."""
        _mutate(documents.update_line, shipment_id, line_id, delete=True)
