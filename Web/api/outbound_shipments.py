from flask.views import MethodView
from flask_smorest import Blueprint, abort
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload
from werkzeug.exceptions import HTTPException

from Web.database import db
from Web.error_text import public_error_text
from Web.models import OutboundShipmentLines, OutboundShipments
from Web.engine.shipping.service import (
    add_lines_from_containers,
    create_outbound_shipment,
    delete_outbound_shipment_line,
    ship_outbound_shipment,
    update_outbound_shipment,
)
from Web.engine.journeys.service import assign_shipment_work, update_shipment_plan
from .auth_utils import require_session_or_api_key, require_operational_access
from Web.api.schemas import (
    OutboundShipmentAddLinesSchema,
    OutboundShipmentAssignmentSchema,
    OutboundShipmentCreateSchema,
    OutboundShipmentPaginationParameters,
    OutboundShipmentSchema,
    OutboundShipmentShipSchema,
    OutboundShipmentUpdateSchema,
    wrap_schema_data,
    wrap_schema_list,
)


blp = Blueprint(
    "outbound_shipments",
    "outbound_shipments",
    url_prefix="/api/outbound-shipments",
    description="Outbound shipment planning and shipping API.",
)

OutboundShipmentEnvelope = wrap_schema_data(OutboundShipmentSchema)
OutboundShipmentListEnvelope = wrap_schema_list(OutboundShipmentSchema)


def wrap_data(data):
    return {"data": data}


def wrap_list(data, meta):
    return {"data": data, "meta": meta}


@blp.route("")
class OutboundShipmentsView(MethodView):
    @require_session_or_api_key
    @blp.arguments(OutboundShipmentPaginationParameters, location="query")
    @blp.response(200, OutboundShipmentListEnvelope)
    def get(self, args):
        page_number = args.get("page_number", 1)
        page_size = args.get("page_size", 50)
        status = args.get("status")
        reference = args.get("reference")
        container_id = args.get("container_id")
        order_id = args.get("order_id")
        owner_id = args.get("owner_id")
        tracking_reference = args.get("tracking_reference")
        journey_id = args.get("journey_id")
        consignment_reference = args.get("consignment_reference")
        sort = args.get("sort", "-created_at")
        include = args.get("include", "")

        query = OutboundShipments.query.options(joinedload(OutboundShipments.lines))
        include_set = {item.strip() for item in str(include).split(",") if item.strip()}

        if status:
            statuses = [value.strip().upper() for value in str(status).split(",") if value.strip()]
            query = query.filter(OutboundShipments.status.in_(statuses))
        if reference:
            query = query.filter(OutboundShipments.reference.ilike(f"%{reference}%"))
        if container_id:
            query = query.filter(
                OutboundShipments.lines.any(
                    or_(
                        OutboundShipmentLines.source_container_id_snapshot == container_id,
                        OutboundShipmentLines.root_container_id_snapshot == container_id,
                    )
                )
            )
        if order_id:
            query = query.filter(OutboundShipments.lines.any(OutboundShipmentLines.order_id_snapshot == order_id))
        if owner_id:
            query = query.filter(OutboundShipments.lines.any(OutboundShipmentLines.owner_id_snapshot == owner_id))
        if tracking_reference:
            query = query.filter(OutboundShipments.tracking_reference.ilike(f"%{tracking_reference}%"))
        if journey_id:
            query = query.filter(OutboundShipments.journey_id == journey_id)
        if consignment_reference:
            query = query.filter(
                OutboundShipments.consignment_reference.ilike(f"%{consignment_reference}%")
            )
        if args.get("shipped_from"):
            query = query.filter(OutboundShipments.shipped_at >= args["shipped_from"])
        if args.get("shipped_to"):
            query = query.filter(OutboundShipments.shipped_at <= args["shipped_to"])

        if "lines" in include_set:
            query = query.options(joinedload(OutboundShipments.lines))

        allowed_sort_fields = {
            "reference": OutboundShipments.reference,
            "-reference": OutboundShipments.reference.desc(),
            "status": OutboundShipments.status,
            "-status": OutboundShipments.status.desc(),
            "created_at": OutboundShipments.created_at,
            "-created_at": OutboundShipments.created_at.desc(),
            "shipped_at": OutboundShipments.shipped_at,
            "-shipped_at": OutboundShipments.shipped_at.desc(),
            "delivery_sequence": OutboundShipments.delivery_sequence,
            "-delivery_sequence": OutboundShipments.delivery_sequence.desc(),
        }
        for sort_part in str(sort).split(","):
            sort_key = sort_part.strip()
            if sort_key in allowed_sort_fields:
                query = query.order_by(allowed_sort_fields[sort_key])

        total = query.order_by(None).count()
        shipments = query.limit(page_size).offset((page_number - 1) * page_size).all()

        meta = {
            "page": {
                "number": page_number,
                "size": page_size,
                "total": total,
                "total_pages": (total + page_size - 1) // page_size,
            }
        }
        return wrap_list(shipments, meta)

    @require_operational_access("shipper", "supervisor", process_scripts=("Shipping/create_outbound_shipment.py",))
    @blp.arguments(OutboundShipmentCreateSchema)
    @blp.response(201, OutboundShipmentEnvelope)
    def post(self, data):
        """Create an outbound shipment."""
        try:
            planning_fields = {
                key: data[key]
                for key in (
                    "journey_id",
                    "consignment_reference",
                    "delivery_sequence",
                    "consignee_name",
                    "delivery_address",
                    "delivery_window_start",
                    "delivery_window_end",
                )
                if key in data
            }
            shipment = create_outbound_shipment(
                reference=data["reference"],
                shipment_type=data.get("type"),
                carrier=data.get("carrier"),
                service_level=data.get("service_level"),
                tracking_reference=data.get("tracking_reference"),
                notes=data.get("notes"),
                auto_commit=not bool(planning_fields),
            )
            if planning_fields:
                shipment = update_shipment_plan(shipment.id, values=planning_fields)
            return wrap_data(shipment), 201
        except ValueError as exc:
            db.session.rollback()
            abort(422, message=str(exc))
        except IntegrityError as exc:
            db.session.rollback()
            abort(409, message=public_error_text(exc))
        except HTTPException:
            raise
        except Exception as exc:
            db.session.rollback()
            abort(400, message=public_error_text(exc))


@blp.route("/<string:shipment_id>")
class OutboundShipmentDetailView(MethodView):
    @require_session_or_api_key
    @blp.response(200, OutboundShipmentEnvelope)
    def get(self, shipment_id):
        query = OutboundShipments.query.options(joinedload(OutboundShipments.lines))
        shipment = query.filter(OutboundShipments.id == shipment_id).first()
        if shipment is None:
            abort(404, message="Outbound shipment not found")
        return wrap_data(shipment)

    @require_operational_access("shipper", "supervisor")
    @blp.arguments(OutboundShipmentUpdateSchema)
    @blp.response(200, OutboundShipmentEnvelope)
    def patch(self, data, shipment_id):
        """Change an outbound shipment's details, or plan it onto a journey."""
        try:
            base_fields = {
                key: data[key]
                for key in ("reference", "type", "status", "carrier", "service_level", "tracking_reference", "notes")
                if key in data
            }
            planning_fields = {
                key: data[key]
                for key in (
                    "journey_id",
                    "consignment_reference",
                    "delivery_sequence",
                    "consignee_name",
                    "delivery_address",
                    "delivery_window_start",
                    "delivery_window_end",
                )
                if key in data
            }
            if base_fields:
                shipment = update_outbound_shipment(
                    shipment_id,
                    reference=base_fields.get("reference"),
                    shipment_type=base_fields.get("type"),
                    status=base_fields.get("status"),
                    carrier=base_fields.get("carrier"),
                    service_level=base_fields.get("service_level"),
                    tracking_reference=base_fields.get("tracking_reference"),
                    notes=base_fields.get("notes"),
                    expected_version=data.get("expected_version"),
                    auto_commit=not bool(planning_fields),
                )
            if planning_fields:
                shipment = update_shipment_plan(
                    shipment_id,
                    values=planning_fields,
                    expected_version=None if base_fields else data.get("expected_version"),
                )
            elif not base_fields:
                abort(422, message="No updatable fields supplied")
            shipment = (
                OutboundShipments.query
                .options(joinedload(OutboundShipments.lines))
                .filter(OutboundShipments.id == shipment.id)
                .first()
            )
            return wrap_data(shipment)
        except ValueError as exc:
            db.session.rollback()
            message = str(exc)
            if "not found" in message.lower():
                abort(404, message=message)
            if "changed since" in message.lower():
                abort(409, message=message)
            abort(422, message=message)
        except IntegrityError as exc:
            db.session.rollback()
            abort(409, message=public_error_text(exc))
        except HTTPException:
            raise
        except Exception as exc:
            db.session.rollback()
            abort(400, message=public_error_text(exc))


@blp.route("/<string:shipment_id>/lines", methods=["POST"])
class OutboundShipmentAddLinesView(MethodView):
    @require_operational_access("shipper", "supervisor", process_scripts=("Shipping/add_containers_to_shipment.py",))
    @blp.arguments(OutboundShipmentAddLinesSchema)
    @blp.response(200, OutboundShipmentEnvelope)
    def post(self, data, shipment_id):
        """Add packed containers to an outbound shipment."""
        try:
            add_lines_from_containers(
                shipment_id,
                container_ids=data["container_ids"],
                strict=bool(data.get("strict", True)),
            )
            shipment = (
                OutboundShipments.query
                .options(joinedload(OutboundShipments.lines))
                .filter(OutboundShipments.id == shipment_id)
                .first()
            )
            return wrap_data(shipment)
        except ValueError as exc:
            db.session.rollback()
            message = str(exc)
            if "not found" in message.lower():
                abort(404, message=message)
            abort(422, message=message)
        except IntegrityError as exc:
            db.session.rollback()
            abort(409, message=public_error_text(exc))
        except Exception as exc:
            db.session.rollback()
            abort(400, message=public_error_text(exc))


@blp.route("/<string:shipment_id>/assignments", methods=["POST"])
class OutboundShipmentAssignmentsView(MethodView):
    @require_operational_access("shipper", "supervisor")
    @blp.arguments(OutboundShipmentAssignmentSchema)
    def post(self, data, shipment_id):
        """Plan orders or containers onto an outbound shipment, or take them off."""
        try:
            return wrap_data(
                assign_shipment_work(
                    shipment_id,
                    action=data["action"],
                    order_ids=data.get("order_ids"),
                    container_ids=data.get("container_ids"),
                    source=data.get("source") or "api.outbound_shipments.assignments",
                    allow_reassignment=bool(data.get("allow_reassignment", False)),
                    expected_version=data.get("expected_version"),
                )
            )
        except ValueError as exc:
            db.session.rollback()
            message = str(exc)
            if "not found" in message.lower():
                abort(404, message=message)
            if "changed since" in message.lower():
                abort(409, message=message)
            abort(422, message=message)
        except Exception as exc:
            db.session.rollback()
            abort(400, message=public_error_text(exc))


@blp.route("/<string:shipment_id>/lines/<string:line_id>", methods=["DELETE"])
class OutboundShipmentLineDeleteView(MethodView):
    @require_operational_access("shipper", "supervisor")
    def delete(self, shipment_id, line_id):
        """Remove a line from an outbound shipment."""
        try:
            delete_outbound_shipment_line(shipment_id, line_id)
            return "", 204
        except ValueError as exc:
            db.session.rollback()
            message = str(exc)
            if "not found" in message.lower():
                abort(404, message=message)
            abort(422, message=message)
        except Exception as exc:
            db.session.rollback()
            abort(400, message=public_error_text(exc))


@blp.route("/<string:shipment_id>/ship", methods=["POST"])
class OutboundShipmentShipView(MethodView):
    @require_operational_access("shipper", "supervisor", process_scripts=("Shipping/ship_outbound_shipment.py",))
    @blp.arguments(OutboundShipmentShipSchema)
    @blp.response(200, OutboundShipmentEnvelope)
    def post(self, data, shipment_id):
        """Ship an outbound shipment. Its stock leaves the warehouse."""
        try:
            ship_outbound_shipment(
                shipment_id,
                tracking_reference=data.get("tracking_reference"),
                shipped_at=data.get("shipped_at"),
            )
            shipment = (
                OutboundShipments.query
                .options(joinedload(OutboundShipments.lines))
                .filter(OutboundShipments.id == shipment_id)
                .first()
            )
            return wrap_data(shipment)
        except HTTPException as exc:
            raise exc
        except ValueError as exc:
            db.session.rollback()
            message = str(exc)
            if "not found" in message.lower():
                abort(404, message=message)
            abort(422, message=message)
        except IntegrityError as exc:
            db.session.rollback()
            abort(409, message=public_error_text(exc))
        except Exception as exc:
            db.session.rollback()
            abort(400, message=public_error_text(exc))
