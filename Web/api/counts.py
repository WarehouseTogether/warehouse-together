from flask import g, jsonify, request
from flask.views import MethodView
from flask_smorest import Blueprint, abort
from marshmallow import Schema, ValidationError, fields, validate, validates_schema

from Web.api.schemas import PaginationParameters, wrap_schema_data, wrap_schema_list
from sqlalchemy.exc import IntegrityError, OperationalError
from Web.engine.inventory.locking import is_lock_contention

from Web.database import db
from Web.engine.integration.requests import RequestConflict, stock_command
from Web.engine.allocation.immediate import reallocate_orderlines
from Web.engine.inventory.serials import integrity_conflict_message
from Web.api.serials import serial_abort_kwargs
from Web.models import CountResult, CountSubmission
from Web.engine.counts import (
    CountSubmissionConflictError,
    CountSubmissionNotFoundError,
    CountSubmissionValidationError,
    submit_location_count,
)
from Web.engine.counts.service import COUNT_MODE_CHECK, COUNT_MODE_COMMIT, location_revision
from .auth_utils import require_session_or_api_key, require_operational_access
from .fields import WholeQuantity


blp = Blueprint(
    "counts",
    "counts",
    url_prefix="/api/counts",
    description="Count submission API",
)


class CountLocationLineSchema(Schema):
    product_id = fields.String(required=True)
    owner_id = fields.String(required=True)
    container_id = fields.String(required=False, allow_none=True)
    receipt_id = fields.String(required=False, allow_none=True)
    lot_code = fields.String(required=False, allow_none=True)
    expiry_date = fields.Date(required=False, allow_none=True)
    condition_code = fields.String()
    serial_number = fields.String(
        required=False, allow_none=True,
        metadata={"description": "A serial counted: counted_quantity 1 if found, 0 if missing. FULL products "
                                 "are counted serial by serial: a scan not expected here stamps stock without a "
                                 "serial in this location, moves a serial on hand elsewhere here, or is found stock."},
    )
    unlabelled = fields.Boolean(
        required=False,
        metadata={"description": "FULL products: this quantity line counts units with no serial label. Implied "
                                 "when the submission scans serials for the product; a quantity-only count of a "
                                 "FULL product is otherwise rejected."},
    )
    counted_quantity = WholeQuantity(required=True, validate=validate.Range(min=0))


class CountLocationSubmitSchema(Schema):
    task_header_id = fields.Integer(required=False, allow_none=True)
    location_id = fields.String(required=True)
    counted_by_user_id = fields.Integer(required=False, allow_none=True, validate=validate.Range(min=1))
    count_mode = fields.String(
        required=False,
        allow_none=True,
        validate=validate.OneOf([COUNT_MODE_CHECK, COUNT_MODE_COMMIT]),
    )
    post_adjustments = fields.Boolean(required=False, allow_none=True)
    reason_code = fields.String(required=False, allow_none=True)
    reconciliation_mode = fields.String(
        required=False,
        allow_none=True,
        load_default="SUSPEND",
        validate=validate.OneOf(["DIRECT", "SUSPEND"]),
    )
    lines = fields.List(fields.Nested(CountLocationLineSchema), required=True)
    confirm_empty = fields.Boolean(load_default=False)
    stock_revision = fields.String(validate=validate.Length(equal=64))

    @validates_schema
    def validate_payload(self, data, **kwargs):
        count_mode = str(data.get("count_mode") or "").strip().upper()
        posting = count_mode == COUNT_MODE_COMMIT or (
            not count_mode and data.get("post_adjustments") is True
        )
        if posting and not str(data.get("reason_code") or "").strip():
            raise ValidationError({"reason_code": ["reason_code is required when count_mode is COUNT"]})
        if posting and not data["lines"] and not data["confirm_empty"]:
            raise ValidationError({"confirm_empty": ["Confirm the location is empty before posting"]})
        if posting and not data.get("stock_revision"):
            raise ValidationError({"stock_revision": ["Read the location revision before counting"]})


class CountResultSchema(Schema):
    id = fields.Integer()
    submission_id = fields.String()
    task_header_id = fields.Integer(allow_none=True)
    location_id = fields.String()
    product_id = fields.String()
    owner_id = fields.String()
    container_id = fields.String(allow_none=True)
    receipt_id = fields.String(allow_none=True)
    lot_code = fields.String(allow_none=True)
    expiry_date = fields.Date(allow_none=True)
    condition_code = fields.String()
    serial_number = fields.String(allow_none=True)
    serial_resolution = fields.String(
        allow_none=True,
        metadata={"enum": ["MATCHED", "STAMPED", "MISPLACED", "FOUND", "MISSING"],
                  "description": "FULL serial counts only: how the serial was resolved."},
    )
    from_location_id = fields.String(
        allow_none=True, metadata={"description": "MISPLACED serials: where the serial was on hand."},
    )
    counted_quantity = fields.Integer()
    expected_quantity = fields.Integer()
    variance_quantity = fields.Integer()
    counted_by_user_id = fields.Integer()
    counted_at = fields.DateTime()


class CountSubmissionSummarySchema(Schema):
    total_lines = fields.Integer()
    matched_lines = fields.Integer()
    variance_lines = fields.Integer()
    posted_lines = fields.Integer()
    total_counted_quantity = fields.Integer()
    total_expected_quantity = fields.Integer()


class CountLocationSubmitResponseSchema(Schema):
    submission_id = fields.String()
    task_header_id = fields.Integer(allow_none=True)
    location_id = fields.String()
    count_mode = fields.String()
    posted = fields.Boolean()
    results = fields.List(fields.Nested(CountResultSchema))
    summary = fields.Nested(CountSubmissionSummarySchema)
    follow_up_count_task_header_id = fields.Integer(allow_none=True)
    follow_up_count_task_created = fields.Boolean(allow_none=True)
    released_short_hold_ids = fields.List(fields.Integer(), load_default=list)
    requeued_orderline_ids = fields.List(fields.String(), load_default=list)


CountLocationSubmitEnvelope = wrap_schema_data(CountLocationSubmitResponseSchema)


class CountReadParameters(PaginationParameters):
    submission_id = fields.String(data_key='filter[submission_id]')
    task_header_id = fields.Integer(data_key='filter[task_header_id]')
    location_id = fields.String(data_key='filter[location_id]')
    owner_id = fields.String(data_key='filter[owner_id]')
    product_id = fields.String(data_key='filter[product_id]')
    counted_by_user_id = fields.Integer(data_key='filter[counted_by_user_id]')
    counted_at_from = fields.DateTime(data_key='filter[counted_at_from]')
    counted_at_to = fields.DateTime(data_key='filter[counted_at_to]')
    has_variance = fields.Boolean(data_key='filter[has_variance]')


class CountSubmissionSchema(Schema):
    submission_id = fields.String(attribute='id')
    task_header_id = fields.Integer(allow_none=True)
    location_id = fields.String()
    counted_by_user_id = fields.Integer()
    counted_at = fields.DateTime()
    count_mode = fields.String(allow_none=True)
    posted = fields.Boolean(allow_none=True)


def _filtered_count_results(args):
    query = db.session.query(CountResult)
    for name in ('submission_id', 'task_header_id', 'location_id', 'owner_id', 'product_id', 'counted_by_user_id'):
        if name in args:
            query = query.filter(getattr(CountResult, name) == args[name])
    if args.get('counted_at_from'):
        query = query.filter(CountResult.counted_at >= args['counted_at_from'])
    if args.get('counted_at_to'):
        query = query.filter(CountResult.counted_at <= args['counted_at_to'])
    if 'has_variance' in args:
        query = query.filter(CountResult.variance_quantity != 0 if args['has_variance'] else CountResult.variance_quantity == 0)
    return query


def _count_page(query, args, model):
    sort = args.get('sort') or '-counted_at'
    if sort.lstrip('-') not in {'id', 'counted_at'}:
        abort(422, message='sort must be id or counted_at (optionally prefixed with -)')
    column = getattr(model, sort.lstrip('-'))
    number, size = args['page_number'], args['page_size']
    total = query.count()
    rows = query.order_by(column.desc() if sort.startswith('-') else column.asc(), model.id).limit(size).offset((number - 1) * size).all()
    return {'data': rows, 'meta': {'page': {
        'number': number, 'size': size, 'total': total, 'total_pages': (total + size - 1) // size,
    }}}


def _line_serials(args):
    """Each count line's serial, so serial errors index into ``lines``."""
    return [line.get("serial_number") for line in (args.get("lines") or [])]


@blp.route('/results')
class CountResultsView(MethodView):
    @require_session_or_api_key
    @blp.arguments(CountReadParameters, location='query')
    @blp.response(200, wrap_schema_list(CountResultSchema))
    def get(self, args):
        """Read count lines and variances independently of the original operator UI."""
        return _count_page(_filtered_count_results(args), args, CountResult)


@blp.route('/results/<int:result_id>')
class CountResultView(MethodView):
    @require_session_or_api_key
    @blp.response(200, wrap_schema_data(CountResultSchema))
    def get(self, result_id):
        row = db.session.get(CountResult, result_id)
        if row is None:
            abort(404, message='Count result not found')
        return {'data': row}


@blp.route('/submissions')
class CountSubmissionsView(MethodView):
    @require_session_or_api_key
    @blp.arguments(CountReadParameters, location='query')
    @blp.response(200, wrap_schema_list(CountSubmissionSchema))
    def get(self, args):
        """Read persisted submissions, including counts of empty locations.

        Historical submissions have null mode/posted where these were not recorded.
        Product, owner and variance filters match submissions containing a matching line.
        """
        query = db.session.query(CountSubmission)
        for name in ('task_header_id', 'location_id', 'counted_by_user_id'):
            if name in args:
                query = query.filter(getattr(CountSubmission, name) == args[name])
        if args.get('submission_id'):
            query = query.filter(CountSubmission.id == args['submission_id'])
        if args.get('counted_at_from'):
            query = query.filter(CountSubmission.counted_at >= args['counted_at_from'])
        if args.get('counted_at_to'):
            query = query.filter(CountSubmission.counted_at <= args['counted_at_to'])
        if any(name in args for name in ('owner_id', 'product_id', 'has_variance')):
            query = query.filter(CountSubmission.id.in_(
                _filtered_count_results(args).with_entities(CountResult.submission_id)
            ))
        return _count_page(query, args, CountSubmission)


@blp.route('/submissions/<string:submission_id>')
class CountSubmissionView(MethodView):
    @require_session_or_api_key
    @blp.response(200, description='Persisted count outcome. Historical posting metadata may be unknown.')
    def get(self, submission_id):
        row = db.session.get(CountSubmission, submission_id)
        if row is None:
            abort(404, message='Count submission not found')
        if row.result and not row.result.get('historical'):
            return {'data': row.result}
        # Migrations backfill headers for pre-existing count lines, without
        # inferring posting from the current task status or warehouse state.
        lines = CountResultSchema(many=True).dump(
            db.session.query(CountResult).filter_by(submission_id=submission_id).order_by(CountResult.id).all()
        )
        return {'data': {
            **CountSubmissionSchema().dump(row), 'results': lines, 'historical': True,
            'summary': {
                'total_lines': len(lines),
                'matched_lines': sum(line['variance_quantity'] == 0 for line in lines),
                'variance_lines': sum(line['variance_quantity'] != 0 for line in lines),
                'posted_lines': None,
                'total_counted_quantity': sum(line['counted_quantity'] for line in lines),
                'total_expected_quantity': sum(line['expected_quantity'] for line in lines),
            },
        }}


def _counting_user_id(explicit_user_id=None) -> int:
    audit_actor = getattr(g, "audit_actor", {}) or {}
    user_id = audit_actor.get("user_id")
    if user_id is None:
        user_id = explicit_user_id
    if user_id is None:
        abort(
            422,
            message="counted_by_user_id is required when the request is authenticated by API key only",
        )
    return int(user_id)


class CountRequestSchema(Schema):
    location_id = fields.String(allow_none=True)
    to_location_id = fields.String(allow_none=True)
    product_id = fields.String(allow_none=True)
    priority = WholeQuantity(allow_none=True, validate=validate.Range(min=0, max=32767))
    note = fields.String(allow_none=True, validate=validate.Length(max=500))


class CountCancelSchema(Schema):
    task_ids = fields.List(WholeQuantity(validate=validate.Range(min=1)), required=True,
                           validate=validate.Length(min=1, max=1000))


def _count_request(operation, **values):
    try:
        result = operation(db.session, **values)
        db.session.commit()
        return {"data": result}
    except ValueError as exc:
        db.session.rollback()
        abort(422, message=str(exc))


@blp.route("/requests", methods=["POST"])
@require_operational_access("inventory_controller", "supervisor")
@blp.arguments(CountRequestSchema)
@blp.response(201)
def request_count(args):
    """Ask for one location, a run of locations, or everywhere a product is stored to be counted."""
    from Web.engine.counts.requests import request_counts

    return _count_request(request_counts, **args)


@blp.route("/requests/cancel", methods=["POST"])
@require_operational_access("inventory_controller", "supervisor")
@blp.arguments(CountCancelSchema)
@blp.response(200)
def cancel_count_request(args):
    """Cancel counts nobody has started."""
    from Web.engine.counts.requests import cancel_counts

    return _count_request(cancel_counts, **args)


@blp.route("/location/revision", methods=["GET"])
@require_operational_access("inventory_controller", "supervisor", process_scripts=("Stock/location_count.py",))
@blp.arguments(Schema.from_dict({"location_id": fields.String(required=True)}), location="query")
def count_revision(args):
    return {"data": {"stock_revision": location_revision(args["location_id"].strip())}}


@blp.route("/location/submit", methods=["POST"])
class CountLocationSubmitView(MethodView):
    @require_operational_access("inventory_controller", "supervisor", process_scripts=("Stock/location_count.py",))
    @blp.arguments(CountLocationSubmitSchema)
    @blp.response(200, CountLocationSubmitEnvelope)
    def post(self, args):
        """Record what was physically counted in one location, and optionally adjust stock to match."""
        try:
            result, replayed = stock_command("count.location", args, lambda **options: submit_location_count(
                task_header_id=args.get("task_header_id"),
                location_id=args["location_id"],
                lines=args["lines"],
                stock_revision=args.get("stock_revision", ""),
                confirm_empty=args["confirm_empty"],
                counted_by_user_id=_counting_user_id(args.get("counted_by_user_id")),
                post_adjustments=args.get("post_adjustments"),
                count_mode=args.get("count_mode"),
                reason_code=args.get("reason_code"),
                reconciliation_mode=args.get("reconciliation_mode"),
                change_source="api.counts.location.submit", **options,
            ), CountLocationSubmitResponseSchema)
        except CountSubmissionNotFoundError as exc:
            abort(404, message=str(exc))
        except (RequestConflict, CountSubmissionConflictError) as exc:
            abort(409, message=str(exc))
        except CountSubmissionValidationError as exc:
            abort(422, message=str(exc), **serial_abort_kwargs(exc, _line_serials(args)))
        except ValueError as exc:
            abort(422, message=str(exc), **serial_abort_kwargs(exc, _line_serials(args)))
        except IntegrityError as exc:
            # Posting moves stock; a concurrent serial or stock writer won a constraint.
            db.session.rollback()
            abort(409, message=integrity_conflict_message(exc))
        except OperationalError as exc:
            if not is_lock_contention(exc):
                raise
            db.session.rollback()
            abort(409, message="Stock is being changed by another operation; retry")

        # Committed: allocate the order lines this count took stock from.
        if not replayed:
            reallocate_orderlines(result.get("requeued_orderline_ids"))
        if "Idempotency-Key" in request.headers:
            return jsonify(data=result)
        return {"data": result}
