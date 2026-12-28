from flask import g, jsonify
from flask.views import MethodView
from flask_smorest import Blueprint, abort
from .auth_utils import require_session_or_api_key, require_operational_access
from marshmallow import Schema, fields
import marshmallow as ma
from Web.models import Inventory, Receipts
from Web.database import db
from sqlalchemy.exc import IntegrityError, OperationalError
from Web.engine.inventory.locking import is_lock_contention
from Web.engine.inventory.serials import integrity_conflict_message
from Web.api.serials import serial_error_fields
from Web.api.schemas import PaginationParameters, ReceiptSchema, wrap_schema_list
from Web.engine.receiving import receive, receive_asn_container
from Web.engine.receiving.requests import record_receipt_request, ReceiptRequestConflict
from .fields import WholeQuantity

blp = Blueprint(
    'receipts', 'receipts', url_prefix='/api/receipts',
    description='Receipts API'
)

ReceiptQuantity = WholeQuantity


class ASNReceiveLineSchema(Schema):
    shipment_line_id = fields.Str(required=True)
    quantity = ReceiptQuantity(required=False)
    expiry_date = fields.Date(required=False, allow_none=True)
    lot = fields.Dict(required=False, allow_none=True)
    condition_code = fields.Str(required=False)
    serial_numbers = fields.List(fields.Str(), required=False, validate=ma.validate.Length(max=10000))


class ReceiveSchema(Schema):
    product_id = fields.Str(required=False)
    quantity = ReceiptQuantity(required=False)
    location = fields.Str(required=True)
    shipment_line_id = fields.Str(required=False, allow_none=True)
    inbound_order_line_id = fields.Str(required=False, allow_none=True)
    purchase_order_line_id = fields.Str(required=False, allow_none=True)
    owner_id = fields.Str(required=False, allow_none=True)
    container = fields.Str(required=False)
    expiry_date = fields.Date(required=False, allow_none=True)
    lot = fields.Dict(required=False, allow_none=True)
    condition_code = fields.Str(required=False)
    serial_numbers = fields.List(
        fields.Str(), required=False, validate=ma.validate.Length(max=10000),
        metadata={"description": "One serial per unit for products that capture serials on receipt."},
    )
    receipt_type = fields.Str(required=False, validate=ma.validate.OneOf(["PO", "SHIPMENT", "ASN", "BLIND"]))
    lines = fields.List(fields.Nested(ASNReceiveLineSchema), required=False)
    use_pre_advised_attributes = fields.Bool(required=False)
    allow_attribute_override = fields.Bool(required=False)
    allow_partial_receipt = fields.Bool(required=False)

    @ma.validates_schema
    def validate_receive_shape(self, data, **kwargs):
        if data.get("receipt_type") == "ASN":
            if not data.get("container"):
                raise ma.ValidationError({"container": ["Container is required for ASN receiving."]})
            if data.get("serial_numbers"):
                raise ma.ValidationError({"serial_numbers": ["Give ASN serials on each line."]})
            return
        missing = [field for field in ("product_id", "quantity") if data.get(field) is None]
        if missing:
            raise ma.ValidationError({field: ["Missing data for required field."] for field in missing})

class ReceiptRequestHeaders(Schema):
    request_key = fields.Str(required=True, data_key="Idempotency-Key", validate=ma.validate.Regexp(r"^[A-Za-z0-9._:-]{1,128}$"))


class ReceiptPaginationParameters(PaginationParameters):
    product_id = fields.Str(data_key="filter[product_id]")
    owner_id = fields.Str(data_key="filter[owner_id]")
    shipment_line_id = fields.Str(data_key="filter[shipment_line_id]")
    inbound_order_line_id = fields.Str(data_key="filter[inbound_order_line_id]")
    location_id = fields.Str(data_key="filter[location_id]")
    received_from = fields.DateTime(data_key="filter[received_from]")
    received_to = fields.DateTime(data_key="filter[received_to]")


ReceiptListEnvelope = wrap_schema_list(ReceiptSchema)


@blp.route('')
class ReceiptResource(MethodView):
    @require_session_or_api_key
    @blp.arguments(ReceiptPaginationParameters, location="query")
    @blp.response(200, ReceiptListEnvelope)
    def get(self, params):
        page_number = params.get("page_number", 1)
        page_size = params.get("page_size", 50)
        query = Receipts.query

        for field_name in ("product_id", "owner_id", "inbound_shipment_line_id", "inbound_order_line_id"):
            param_name = "shipment_line_id" if field_name == "inbound_shipment_line_id" else field_name
            value = params.get(param_name)
            if value:
                query = query.filter(getattr(Receipts, field_name) == value)

        location_id = params.get("location_id")
        if location_id:
            query = query.filter(Receipts.inventory.any(Inventory.location_id == location_id))
        if params.get("received_from"):
            query = query.filter(Receipts.received_date >= params["received_from"])
        if params.get("received_to"):
            query = query.filter(Receipts.received_date <= params["received_to"])

        sort = params.get("sort") or "-received_date"
        allowed_sort_fields = {
            "received_date": Receipts.received_date,
            "-received_date": Receipts.received_date.desc(),
            "product_id": Receipts.product_id,
            "-product_id": Receipts.product_id.desc(),
            "quantity": Receipts.quantity,
            "-quantity": Receipts.quantity.desc(),
        }
        for sort_key in str(sort).split(","):
            if sort_key.strip() in allowed_sort_fields:
                query = query.order_by(allowed_sort_fields[sort_key.strip()])

        total = query.order_by(None).count()
        receipts = query.limit(page_size).offset((page_number - 1) * page_size).all()
        return {
            "data": receipts,
            "meta": {
                "page": {
                    "number": page_number,
                    "size": page_size,
                    "total": total,
                    "total_pages": (total + page_size - 1) // page_size,
                }
            },
        }

    @require_operational_access(
        "receiver", "supervisor",
        process_scripts=(
            "Receive/BlindReceive.py",
            "Receive/receive_purchase_order.py",
            "Receive/receive_delivery.py",
            "Receive/receive_asn.py",
        ),
    )
    @blp.arguments(ReceiveSchema)
    @blp.arguments(ReceiptRequestHeaders, location="headers")
    @blp.response(201, ReceiptListEnvelope)
    def post(self, data, headers):
        """Receive goods that have physically arrived into stock, against a purchase order, an ASN or nothing (blind)."""
        actor_info = g.audit_actor
        actor = (
            f"user:{actor_info['user_id']}" if actor_info.get("user_id") is not None
            else actor_info["username"]
        )

        def create_receipts():
            if data.get("receipt_type") == "ASN":
                asn_data = {
                    key: data[key]
                    for key in (
                        "container", "location", "lines", "condition_code", "use_pre_advised_attributes",
                        "allow_attribute_override", "allow_partial_receipt",
                    )
                    if key in data
                }
                receipts = receive_asn_container(
                    **asn_data, change_source="api.receipts.receive_asn_container", commit=False,
                )
            else:
                receipt = receive(
                    **{key: value for key, value in data.items() if key not in {
                        "lines", "use_pre_advised_attributes", "allow_attribute_override", "allow_partial_receipt"
                    }},
                    change_source="api.receipts.receive", commit=False,
                )
                receipts = [receipt]
            return ReceiptListEnvelope().dump({"data": receipts})

        try:
            result = record_receipt_request(db.session, actor, headers["request_key"], data, create_receipts)
            # Return the stored JSON snapshot, including for retries after stock moves.
            return jsonify(result), 201
        except ReceiptRequestConflict as exc:
            abort(409, message="Receipt request conflict", errors={"request_key": str(exc)})
        except ValueError as exc:
            db.session.rollback()
            abort(422, message="Validation failed", errors={
                "receipt": str(exc), **serial_error_fields(exc, data.get("serial_numbers")),
            })
        except IntegrityError as exc:
            db.session.rollback()
            abort(409, message="Receipt conflict", errors={"receipt": integrity_conflict_message(exc)})
        except OperationalError as exc:
            if not is_lock_contention(exc):
                raise
            db.session.rollback()
            abort(409, message="Receipt conflict", errors={"receipt": "Stock is being changed by another operation; retry"})
