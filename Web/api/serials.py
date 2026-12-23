"""Serial number status and history."""

from datetime import date, datetime

from flask.views import MethodView
from flask_smorest import Blueprint, abort
from marshmallow import Schema, fields

from Web.api.schemas import wrap_schema_data
from Web.database import db
from Web.engine.inventory.serials import (
    SERIAL_CAPTURE_MODES, SerialError, capture_mode, serial_error_details, serial_history, serial_status,
    serial_stock_summary,
)
from Web.models import Products
from .auth_utils import require_session_or_api_key

blp = Blueprint(
    'serials', 'serials', url_prefix='/api/serials',
    description='Serial number status and history',
)


class SerialStatusSchema(Schema):
    product_id = fields.String(metadata={'example': 'PROD-001'})
    serial_number = fields.String(metadata={'example': 'SN0001'})
    serial_key = fields.String(metadata={'example': 'SN0001'})
    serial_capture = fields.String(metadata={'enum': list(SERIAL_CAPTURE_MODES)})
    status = fields.String(metadata={
        'enum': ['ON_HAND', 'IN_WAREHOUSE', 'SHIPPED', 'REMOVED', 'UNKNOWN'],
        'description': 'ON_HAND when a stock line holds the serial; otherwise decided by the latest event.',
    })
    at = fields.String(allow_none=True, metadata={'format': 'date-time'})
    decided_by = fields.Dict(allow_none=True, metadata={'description': 'The record that decided the status.'})
    location_id = fields.String(allow_none=True)
    container_id = fields.String(allow_none=True)
    order_id = fields.String(allow_none=True)
    outbound_shipment_id = fields.String(allow_none=True)
    history = fields.List(fields.Dict(), metadata={
        'description': 'Receipts, inventory audit entries and shipment lines for the serial, oldest first.',
    })


def serial_error_fields(error, sent=None):
    """``errors`` fields for a rejected request: ``{"serial_numbers": [{index, serial, message, ...}]}``.

    Empty unless the rejection was about serials. ``sent`` is the request's
    serial list, used to give each entry its index and the serial as sent.
    Merge into the endpoint's usual 4xx ``errors`` object; the message is unchanged.
    """
    details = serial_error_details(error, sent)
    return {'serial_numbers': details} if details else {}


def serial_abort_kwargs(error, sent=None, **errors):
    """``abort`` keyword arguments carrying ``errors`` only when there are any."""
    errors = {**errors, **serial_error_fields(error, sent)}
    return {'errors': errors} if errors else {}


class SerialStockSummarySchema(Schema):
    product_id = fields.String(metadata={'example': 'PROD-001'})
    serial_capture = fields.String(metadata={'enum': list(SERIAL_CAPTURE_MODES)})
    serial_capture_changed_at = fields.String(allow_none=True, metadata={'format': 'date-time'})
    units_on_hand = fields.Integer(metadata={'description': 'Units on stock lines in a location.'})
    units_with_serial = fields.Integer()
    units_without_serial = fields.Integer(metadata={
        'description': 'Units with no serial yet. After a switch to FULL each gets one at its next pick, '
                       'carton close or count.',
    })
    serial_lines = fields.Integer()


def _json(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _json(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json(item) for item in value]
    return value


@blp.route('/<string:product_id>/<path:serial>')
class SerialStatusView(MethodView):
    @require_session_or_api_key
    @blp.response(200, wrap_schema_data(SerialStatusSchema))
    @blp.alt_response(404, description='Product not found.')
    @blp.alt_response(422, description='Invalid serial number.')
    def get(self, product_id, serial):
        """Where a serial is: on hand, in the warehouse, shipped, removed or unknown.

        Serials match case-insensitively. GS1 scans are accepted; the serial is
        read from application identifier (21).
        """
        product = db.session.get(Products, product_id)
        if product is None:
            abort(404, message='Product not found')
        try:
            result = serial_status(product.id, serial)
            result['history'] = serial_history(product.id, serial)
        except SerialError as exc:
            abort(422, message='Validation failed', errors={'serial': str(exc)})
        result['serial_capture'] = capture_mode(product)
        return {'data': _json(result)}


@blp.route('/<string:product_id>')
class SerialStockSummaryView(MethodView):
    @require_session_or_api_key
    @blp.response(200, wrap_schema_data(SerialStockSummarySchema))
    @blp.alt_response(404, description='Product not found.')
    def get(self, product_id):
        """How many of the product's units on hand have a serial, and how many still have none."""
        product = db.session.get(Products, product_id)
        if product is None:
            abort(404, message='Product not found')
        return {'data': _json(serial_stock_summary(db.session, product.id))}
