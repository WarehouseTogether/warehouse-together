from flask.views import MethodView
from flask_smorest import Blueprint, abort
from .auth_utils import require_session_or_api_key, require_operational_access, check_operational_access
from marshmallow import Schema, fields, validate
from Web.models import Owners
from Web.database import db
from Web.engine.receiving.order_validation import (
    create_order_with_lines,
)
from Web.engine.receiving import order_documents as documents
from sqlalchemy.exc import IntegrityError
from Web.api.schemas import DocumentDateTime, PositiveWholeNumber, PaginationParameters, wrap_schema_data
from Web.engine.ownership import (
    ensure_owner_belongs_to_client,
    resolve_client,
    resolve_owner,
)


DEFAULT_INBOUND_ORDER_TYPE = "PURCHASE_ORDER"

blp = Blueprint(
    "inbound_orders",
    "inbound_orders",
    url_prefix="/api/inbound-orders",
    description="Inbound Orders API",
)


def _normalize_identifier(value):
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _normalize_order_type(value):
    normalized = _normalize_identifier(value)
    return (normalized or DEFAULT_INBOUND_ORDER_TYPE).upper()


def _authorize_document_type(value):
    # Return authorization is a supervisor workflow; receiving permissions
    # alone must not allow creating or changing a customer return.
    if _normalize_order_type(value) != DEFAULT_INBOUND_ORDER_TYPE:
        check_operational_access("supervisor")


def _resolve_inbound_order_scope(*, owner_id, client_id=None):
    normalized_owner_id = _normalize_identifier(owner_id)
    if normalized_owner_id is None:
        raise ValueError("owner_id is required")

    normalized_client_id = _normalize_identifier(client_id)
    if normalized_client_id is not None:
        client = resolve_client(client_id=normalized_client_id)
        owner = resolve_owner(client_id=client.id, owner_id=normalized_owner_id)
        ensure_owner_belongs_to_client(owner, client.id)
        return client, owner

    owner = db.session.query(Owners).filter(Owners.id == normalized_owner_id).first()
    if owner is None:
        raise ValueError(f"Owner {normalized_owner_id} not found")
    if not bool(owner.active):
        raise ValueError(f"Owner {normalized_owner_id} is inactive")

    client = resolve_client(client_id=getattr(owner, "client_id", None))
    ensure_owner_belongs_to_client(owner, client.id)
    return client, owner


def _resolve_inbound_order_scope_from_record(inbound_order):
    return _resolve_inbound_order_scope(owner_id=getattr(inbound_order, "owner_id", None))


class InboundOrderLineSchema(Schema):
    id = fields.Str(required=True, validate=validate.Length(min=1, max=255))
    inbound_order_id = fields.Str(dump_only=True)
    product_id = fields.Str(required=True, validate=validate.Length(min=1, max=255))
    owner_id = fields.Str(required=False, allow_none=True, load_only=True)
    expected_quantity = PositiveWholeNumber(required=True, validate=validate.Range(min=1))
    status = fields.Str()
    received_quantity = fields.Int(dump_only=True)


class InboundOrderSchema(Schema):
    id = fields.Str(required=True, validate=validate.Length(min=1, max=255))
    owner_id = fields.Str(required=False, allow_none=True)
    client_id = fields.Str(required=False, allow_none=True, load_only=True)
    type = fields.Str(required=False, allow_none=True)
    status = fields.Str()
    supplier = fields.Str(required=False, allow_none=True)
    expected_arrival_date = DocumentDateTime(required=False, allow_none=True)
    creation_date = DocumentDateTime(required=False, allow_none=True)
    closure_date = DocumentDateTime(required=False, allow_none=True)
    lines = fields.List(fields.Nested(InboundOrderLineSchema))


class InboundOrderPaginationParameters(PaginationParameters):
    status = fields.Str(data_key="filter[status]")
    client_id = fields.Str(data_key="filter[client_id]")
    owner_id = fields.Str(data_key="filter[owner_id]")
    type = fields.Str(data_key="filter[type]")
    supplier = fields.Str(data_key="filter[supplier]")
    product_id = fields.Str(data_key="filter[product_id]")
    expected_from = DocumentDateTime(data_key="filter[expected_from]")
    expected_to = DocumentDateTime(data_key="filter[expected_to]")


InboundOrderEnvelope = wrap_schema_data(InboundOrderSchema)
InboundOrderLineEnvelope = wrap_schema_data(InboundOrderLineSchema)



def _run(operation, *args, **kwargs):
    try:
        return operation(*args, **kwargs)
    except LookupError as exc:
        db.session.rollback()
        abort(404, message=str(exc))
    except IntegrityError:
        db.session.rollback()
        abort(409, message="Inbound order or line conflicts with an existing record")
    except ValueError as exc:
        db.session.rollback()
        abort(422, message=str(exc))


@blp.route("")
class InboundOrderList(MethodView):
    @require_session_or_api_key
    @blp.arguments(InboundOrderPaginationParameters, location="query")
    def get(self, params):
        rows, meta = documents.list_orders(params)
        return {"data": InboundOrderSchema(many=True).dump(rows), "meta": meta}

    @require_operational_access("receiver", "supervisor")
    @blp.arguments(InboundOrderSchema)
    @blp.response(201, InboundOrderEnvelope)
    def post(self, data):
        """Create a purchase order or other inbound order, with its lines."""
        _authorize_document_type(data.get("type"))
        client, owner = _run(_resolve_inbound_order_scope, owner_id=data.get("owner_id"), client_id=data.get("client_id"))
        order = _run(create_order_with_lines, data, owner=owner, client=client,
                     order_type=_normalize_order_type(data.get("type")))
        return {"data": {**order.__dict__, "lines": order.inbound_order_lines}}


@blp.route("/<string:inbound_order_id>")
class InboundOrderView(MethodView):
    @require_session_or_api_key
    @blp.response(200, InboundOrderEnvelope)
    def get(self, inbound_order_id):
        order = _run(documents.get_order, inbound_order_id)
        return {"data": documents.detail(order)}

    @require_operational_access(
        "receiver", "supervisor",
        process_scripts=("Receive/close_purchase_order.py", "Receive/receive_purchase_order.py"),
    )
    @blp.arguments(InboundOrderSchema(partial=True))
    @blp.response(200, InboundOrderEnvelope)
    def patch(self, data, inbound_order_id):
        """Change an inbound order, or close it with status CLOSED."""
        # Handset closure scripts may only close the document.
        if set(data) - {"status", "closure_date"} or data.get("status") != "CLOSED":
            check_operational_access("receiver", "supervisor")
        if "type" in data:
            _authorize_document_type(data["type"])
        order = _run(documents.get_order, inbound_order_id, lock=True)
        _authorize_document_type(order.type)
        return {"data": _run(documents.update_order, order, data, resolve_scope=_resolve_inbound_order_scope)}


@blp.route("/<string:inbound_order_id>/lines")
class InboundOrderLineView(MethodView):
    @require_operational_access("receiver", "supervisor")
    @blp.arguments(InboundOrderLineSchema)
    @blp.response(201, InboundOrderLineEnvelope)
    def post(self, data, inbound_order_id):
        """Add a line to an inbound order."""
        order = _run(documents.get_order, inbound_order_id, lock=True)
        _authorize_document_type(order.type)
        return {"data": _run(documents.write_line, order, data,
                             resolve_scope=_resolve_inbound_order_scope_from_record)}


@blp.route("/<string:inbound_order_id>/lines/<string:line_id>")
class InboundOrderLineDetailView(MethodView):
    @require_operational_access("receiver", "supervisor")
    @blp.arguments(InboundOrderLineSchema(partial=True))
    @blp.response(200, InboundOrderLineEnvelope)
    def patch(self, data, inbound_order_id, line_id):
        """Change a line on an inbound order."""
        order = _run(documents.get_order, inbound_order_id, lock=True)
        _authorize_document_type(order.type)
        return {"data": _run(documents.write_line, order, data, line_id=line_id,
                             resolve_scope=_resolve_inbound_order_scope_from_record)}
