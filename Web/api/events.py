"""Durable warehouse notifications and immutable inventory reconciliation."""

import base64
import json
from uuid import uuid4

from flask_smorest import Blueprint, abort
from marshmallow import Schema, fields, validate
from sqlalchemy import func, text, tuple_
from sqlalchemy.orm import load_only

from Web.database import db
from Web.models import Inventory, InventorySnapshot, WarehouseEvent
from Web.api.auth_utils import require_session_or_api_key
from Web.api.scopes import scope_query
from Web.api.schemas import PaginationParameters
from Web.engine.integration.requests import request_actor

blp = Blueprint("integration_events", __name__, url_prefix="/api", description="Committed outcomes and reconciliation")


def encode_cursor(transaction_id, event_id):
    return base64.urlsafe_b64encode(f"{transaction_id}:{event_id}".encode()).decode().rstrip("=")


def decode_cursor(value):
    if not value:
        return 0, 0
    try:
        if len(value) > 128:
            raise ValueError()
        decoded = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True).decode()
        parts = decoded.split(":")
        if len(parts) != 2 or any(not part.isdigit() or len(part) > 20 for part in parts):
            raise ValueError()
        result = tuple(map(int, parts))
        if any(number > 9223372036854775807 for number in result):
            raise ValueError()
        return result
    except (ValueError, UnicodeError):
        abort(422, message="Invalid event cursor")


class EventQuery(Schema):
    cursor = fields.String()
    limit = fields.Integer(load_default=100, validate=validate.Range(min=1, max=500))
    resource = fields.String(data_key="filter[resource]")
    resource_id = fields.String(data_key="filter[resource_id]")
    event_type = fields.String(data_key="filter[event_type]")



class EventPayloadSchema(Schema):
    operation = fields.String(required=True)
    data = fields.Dict(required=True)


class WarehouseEventSchema(Schema):
    id = fields.String(required=True, metadata={"description": "Decimal event ID; use cursor for checkpointing."})
    cursor = fields.String(required=True)
    type = fields.String(required=True)
    resource = fields.String(required=True)
    resource_id = fields.String(required=True)
    schema_version = fields.Integer(required=True)
    occurred_at = fields.DateTime(required=True)
    client_id = fields.String(allow_none=True)
    owner_id = fields.String(allow_none=True)
    payload = fields.Nested(EventPayloadSchema, required=True)


class EventPageSchema(Schema):
    next_cursor = fields.String(required=True)
    has_more = fields.Boolean(required=True)
    schema_version = fields.Integer(required=True)


class EventResponseSchema(Schema):
    data = fields.List(fields.Nested(WarehouseEventSchema), required=True)
    meta = fields.Nested(EventPageSchema, required=True)


class SnapshotMetadataSchema(Schema):
    id = fields.String(required=True)
    created_at = fields.DateTime(required=True)
    filters = fields.Dict(required=True)
    row_count = fields.Integer(required=True)
    event_cursor = fields.String(required=True)
    event_overlap = fields.String(required=True)


class SnapshotCreateResponseSchema(Schema):
    data = fields.Nested(SnapshotMetadataSchema, required=True)


class SnapshotInventorySchema(Schema):
    id = fields.Integer(required=True)
    product_id = fields.String(required=True)
    owner_id = fields.String(required=True)
    location_id = fields.String(required=True)
    container_id = fields.String(allow_none=True)
    receipt_id = fields.String(allow_none=True)
    lot_id = fields.Integer(allow_none=True)
    condition_code = fields.String(required=True)
    serial_number = fields.String(allow_none=True)
    quantity = fields.Integer(required=True)
    expiry_date = fields.String(allow_none=True, metadata={"format": "date"})


class SnapshotPageSchema(Schema):
    number = fields.Integer(required=True)
    size = fields.Integer(required=True)
    total = fields.Integer(required=True)
    total_pages = fields.Integer(required=True)


class SnapshotReadMetadataSchema(Schema):
    snapshot = fields.Nested(SnapshotMetadataSchema, required=True)
    page = fields.Nested(SnapshotPageSchema, required=True)


class SnapshotReadResponseSchema(Schema):
    data = fields.List(fields.Nested(SnapshotInventorySchema), required=True)
    meta = fields.Nested(SnapshotReadMetadataSchema, required=True)


def event_payload(row):
    return {
        "id": str(row.id), "cursor": encode_cursor(row.transaction_id, row.id),
        "type": row.event_type, "resource": row.resource, "resource_id": row.resource_id,
        "schema_version": row.schema_version, "occurred_at": row.occurred_at,
        "client_id": row.client_id, "owner_id": row.owner_id, "payload": row.payload,
    }


@blp.route("/events", methods=["GET"])
@require_session_or_api_key
@blp.arguments(EventQuery, location="query")
@blp.response(200, EventResponseSchema)
def events(args):
    """Replay committed outcomes; keep the cursor with the same filters/scope."""
    cursor = decode_cursor(args.get("cursor"))
    # Sequence IDs alone can lose slow commits. Gate on the oldest active
    # transaction and order by transaction ID then event ID. Every transaction
    # below this watermark has finished; no later commit can appear behind us.
    watermark = db.session.execute(text("SELECT txid_snapshot_xmin(txid_current_snapshot())")).scalar_one()
    query = scope_query(db.session.query(WarehouseEvent), WarehouseEvent).filter(
        WarehouseEvent.transaction_id < watermark,
        tuple_(WarehouseEvent.transaction_id, WarehouseEvent.id) > cursor,
    )
    for name in ("resource", "resource_id", "event_type"):
        if args.get(name):
            query = query.filter(getattr(WarehouseEvent, name) == args[name])
    rows = query.order_by(WarehouseEvent.transaction_id, WarehouseEvent.id).limit(args["limit"] + 1).all()
    has_more = len(rows) > args["limit"]
    rows = rows[:args["limit"]]
    next_cursor = encode_cursor(rows[-1].transaction_id, rows[-1].id) if rows else encode_cursor(*cursor)
    return {"data": [event_payload(row) for row in rows],
            "meta": {"next_cursor": next_cursor, "has_more": has_more, "schema_version": 1}}


class SnapshotCreate(Schema):
    product_id = fields.String()
    owner_id = fields.String()
    location_id = fields.String()


def snapshot_metadata(row):
    return {"id": row.id, "created_at": row.created_at, "filters": row.filters,
            "row_count": row.row_count, "event_cursor": row.event_cursor,
            "event_overlap": "Events after this cursor may already be reflected; reconcile by identity, not by adding deltas."}


@blp.route("/inventory-snapshots", methods=["POST"])
@require_session_or_api_key
@blp.arguments(SnapshotCreate)
@blp.response(201, SnapshotCreateResponseSchema)
def create_snapshot(args):
    """Materialize a stable stock view for reconciliation, capped at 100,000 layers."""
    # SELECT returns the watermark and rows from ONE statement/MVCC snapshot.
    # A repeatable-read transaction cannot be requested after authentication
    # has already queried the database, so use a single statement instead.
    query = scope_query(db.session.query(Inventory), Inventory)
    for name, value in args.items():
        query = query.filter(getattr(Inventory, name) == value)
    columns = (Inventory.id, Inventory.product_id, Inventory.owner_id, Inventory.location_id,
               Inventory.container_id, Inventory.receipt_id, Inventory.lot_id, Inventory.condition_code,
               Inventory.serial_number, Inventory.quantity, Inventory.expiry_date)
    initial_watermark = db.session.execute(text("SELECT txid_snapshot_xmin(txid_current_snapshot())")).scalar_one()
    rows = query.with_entities(*columns, func.txid_snapshot_xmin(func.txid_current_snapshot()).label("watermark"))\
        .order_by(Inventory.id).limit(100001).all()
    if len(rows) > 100000:
        abort(422, message="Snapshot exceeds 100,000 stock layers; narrow the product, owner or location filter")
    watermark = rows[0].watermark if rows else initial_watermark
    data = [{key: value for key, value in row._mapping.items() if key != "watermark"} for row in rows]
    snapshot = InventorySnapshot(id=str(uuid4()), actor=request_actor(), filters=args,
                                 event_cursor=encode_cursor(max(0, watermark - 1), 9223372036854775807),
                                 row_count=len(data), rows=json.loads(json.dumps(data, default=str)))
    db.session.add(snapshot)
    db.session.commit()
    return {"data": snapshot_metadata(snapshot)}, 201


@blp.route("/inventory-snapshots/<string:snapshot_id>", methods=["GET"])
@require_session_or_api_key
@blp.arguments(PaginationParameters, location="query")
@blp.response(200, SnapshotReadResponseSchema)
def get_snapshot(args, snapshot_id):
    snapshot = db.session.query(InventorySnapshot).options(load_only(
        InventorySnapshot.id, InventorySnapshot.created_at, InventorySnapshot.filters,
        InventorySnapshot.event_cursor, InventorySnapshot.row_count,
    )).filter_by(id=snapshot_id, actor=request_actor()).first()
    if snapshot is None:
        abort(404, message="Inventory snapshot not found")
    offset = (args["page_number"] - 1) * args["page_size"]
    # Read only the requested JSON array slice rather than materializing the
    # entire snapshot on each page. Authorization is checked above.
    data = db.session.execute(text("""
        SELECT element FROM engine.inventory_snapshots s,
          LATERAL jsonb_array_elements(s.rows) WITH ORDINALITY AS r(element, ordinal)
        WHERE s.id=:id AND s.actor=:actor AND ordinal > :offset AND ordinal <= :stop ORDER BY ordinal
    """), {"id": snapshot_id, "actor": request_actor(), "offset": offset, "stop": offset + args["page_size"]}).scalars().all()
    total = snapshot.row_count
    return {"data": data, "meta": {"snapshot": snapshot_metadata(snapshot), "page": {
        "number": args["page_number"], "size": args["page_size"], "total": total,
        "total_pages": (total + args["page_size"] - 1) // args["page_size"],
    }}}
