from __future__ import annotations

from flask.views import MethodView
from flask_smorest import Blueprint, abort
from sqlalchemy import func
import marshmallow as ma
from marshmallow import fields, validate

from Web.database import db
from Web.engine.printing.service import (
    PrintingServiceError,
    build_printable_page_payload,
    can_access_printable_page,
    create_print_job,
    printer_query,
)
from Web.page_system.access import parse_page_config
from Web.models import Pages, PageVersions
from Web.printing.models import Printer, PrintJob

from .auth_utils import require_session_or_api_key
from .schemas import (
    PrintPageRequestSchema,
    PrintablePageSchema,
    PrintablePaginationParameters,
    PrinterPaginationParameters,
    PrinterSummarySchema,
    wrap_schema_data,
    wrap_schema_list,
)


blp = Blueprint(
    "printing_api",
    __name__,
    url_prefix="/api",
    description="Operational printing API",
)

PrinterListEnvelope = wrap_schema_list(PrinterSummarySchema)
PrintableListEnvelope = wrap_schema_list(PrintablePageSchema)


def wrap_list(data, meta):
    return {"data": data, "meta": meta}


def wrap_data(data):
    return {"data": data}


@blp.route("/printers")
class PrinterListView(MethodView):
    @require_session_or_api_key
    @blp.arguments(PrinterPaginationParameters, location="query")
    @blp.response(200, PrinterListEnvelope)
    def get(self, args):
        """List printers available for operational printing."""
        page_number = args.get("page_number", 1)
        page_size = args.get("page_size", 50)
        active = args.get("active")
        kind = args.get("kind")
        search_query = (args.get("q") or "").strip()
        sort = args.get("sort", "name")

        query = printer_query(active=active, kind=kind, q=search_query, sort=sort)

        total = query.count()
        printers = query.limit(page_size).offset((page_number - 1) * page_size).all()
        meta = {
            "page": {
                "number": page_number,
                "size": page_size,
                "total": total,
                "total_pages": (total + page_size - 1) // page_size,
            }
        }
        return wrap_list(printers, meta)


@blp.route("/printables")
class PrintableListView(MethodView):
    @require_session_or_api_key
    @blp.arguments(PrintablePaginationParameters, location="query")
    @blp.response(200, PrintableListEnvelope)
    def get(self, args):
        """List printable label/report pages and their parameter definitions."""
        page_number = args.get("page_number", 1)
        page_size = args.get("page_size", 50)
        active = args.get("active")
        printable_type = args.get("printable_type")
        search_query = (args.get("q") or "").strip().lower()
        sort = args.get("sort", "page_name")

        query = (
            db.session.query(Pages, PageVersions)
            .join(PageVersions, PageVersions.page_id == Pages.id)
            .filter(PageVersions.live_version.is_(True))
        )
        if active is not None:
            query = query.filter(Pages.active == active)

        type_filters = ["label", "report"]
        if printable_type:
            type_filters = [printable_type.lower()]
        query = query.filter(func.lower(Pages.type).in_(type_filters))

        payloads = []
        for page, version in query.all():
            if not can_access_printable_page(page):
                continue
            config = parse_page_config(version)
            payload = build_printable_page_payload(page, config)
            if not payload:
                continue
            payloads.append(payload)

        if search_query:
            payloads = [
                payload
                for payload in payloads
                if search_query in (payload.get("page_name") or "").lower()
                or search_query in (payload.get("page_alias") or "").lower()
                or search_query in (payload.get("title") or "").lower()
            ]

        allowed_sort_fields = {
            "page_name": lambda item: (item.get("page_name") or "").lower(),
            "page_alias": lambda item: (item.get("page_alias") or "").lower(),
            "title": lambda item: (item.get("title") or "").lower(),
            "type": lambda item: (item.get("type") or "").lower(),
        }
        reverse = False
        sort_key_name = sort or "page_name"
        if sort_key_name.startswith("-"):
            reverse = True
            sort_key_name = sort_key_name[1:]
        sort_key = allowed_sort_fields.get(sort_key_name, allowed_sort_fields["page_name"])
        payloads.sort(key=sort_key, reverse=reverse)

        total = len(payloads)
        start = (page_number - 1) * page_size
        end = start + page_size
        meta = {
            "page": {
                "number": page_number,
                "size": page_size,
                "total": total,
                "total_pages": (total + page_size - 1) // page_size,
            }
        }
        return wrap_list(payloads[start:end], meta)


class PrintJobRequestSchema(PrintPageRequestSchema):
    """One immutable print job with a raw or template content source."""
    job_type = fields.String(validate=validate.OneOf(["raw", "template"]))
    page_name = fields.String(validate=validate.Length(min=1, max=200))
    raw_content = fields.String()
    raw_content_base64 = fields.String()
    content_type = fields.String(validate=validate.Length(min=1, max=50))
    metadata = fields.Dict(keys=fields.String(), values=fields.Raw())

    @ma.validates_schema
    def validate_content(self, data, **kwargs):
        sources = sum(bool(data.get(key)) for key in ("page_name", "raw_content", "raw_content_base64"))
        if sources != 1:
            raise ma.ValidationError("Provide exactly one of page_name, raw_content or raw_content_base64")
        if data.get("job_type") == "template" and not data.get("page_name"):
            raise ma.ValidationError("Template jobs require page_name")
        if data.get("job_type") == "raw" and data.get("page_name"):
            raise ma.ValidationError("Raw jobs cannot use page_name")


class PrintJobPaginationParameters(ma.Schema):
    page_number = fields.Int(load_default=1, data_key="page[number]", validate=validate.Range(min=1))
    page_size = fields.Int(load_default=50, data_key="page[size]", validate=validate.Range(min=1, max=500))
    printer_id = fields.Int(data_key="filter[printer_id]")
    status = fields.String(data_key="filter[status]", validate=validate.OneOf(["queued", "processing", "completed", "failed", "cancelled"]))


class PrintJobSchema(ma.Schema):
    id = fields.Int()
    job_type = fields.String()
    content_type = fields.String(allow_none=True)
    printer_id = fields.Int(allow_none=True)
    printer_name = fields.String(allow_none=True)
    copies = fields.Int()
    priority = fields.Int()
    status = fields.String()
    scheduled_at = fields.String(allow_none=True)
    started_at = fields.String(allow_none=True)
    completed_at = fields.String(allow_none=True)
    error_message = fields.String(allow_none=True)
    requested_by = fields.String(allow_none=True)
    metadata = fields.Dict(allow_none=True)
    created_at = fields.String(allow_none=True)
    raw_content_size = fields.Int(allow_none=True)


PrintJobEnvelope = wrap_schema_data(PrintJobSchema)
PrintJobListEnvelope = wrap_schema_list(PrintJobSchema)


@blp.route("/printers/<int:printer_id>")
class PrinterDetailView(MethodView):
    @require_session_or_api_key
    @blp.response(200, wrap_schema_data(PrinterSummarySchema))
    def get(self, printer_id):
        """Read operational printer details; configuration stays administrative."""
        printer = db.session.get(Printer, printer_id)
        if printer is None:
            abort(404, message="Printer not found")
        return wrap_data(printer)


@blp.route("/print-jobs")
class PrintJobListView(MethodView):
    @require_session_or_api_key
    @blp.arguments(PrintJobRequestSchema)
    @blp.response(201, PrintJobEnvelope)
    def post(self, payload):
        """Queue raw bytes or render a permitted label template and queue it."""
        try:
            return wrap_data(create_print_job(payload).to_dict()), 201
        except PrintingServiceError as exc:
            db.session.rollback()
            abort(exc.status_code, message=exc.message)

    @require_session_or_api_key
    @blp.arguments(PrintJobPaginationParameters, location="query")
    @blp.response(200, PrintJobListEnvelope)
    def get(self, args):
        """Read job progress; worker claiming and acknowledgement remain separate."""
        query = PrintJob.query
        if args.get("printer_id") is not None:
            query = query.filter_by(printer_id=args["printer_id"])
        if args.get("status"):
            query = query.filter_by(status=args["status"])
        total = query.count()
        size, number = args["page_size"], args["page_number"]
        jobs = query.order_by(PrintJob.created_at.desc(), PrintJob.id.desc()).limit(size).offset((number - 1) * size).all()
        return wrap_list([job.to_dict() for job in jobs], {"page": {
            "number": number, "size": size, "total": total, "total_pages": (total + size - 1) // size,
        }})


@blp.route("/print-jobs/<int:job_id>")
class PrintJobDetailView(MethodView):
    @require_session_or_api_key
    @blp.response(200, PrintJobEnvelope)
    def get(self, job_id):
        """Read job status and metadata without exposing worker payload access."""
        job = db.session.get(PrintJob, job_id)
        if job is None:
            abort(404, message="Print job not found")
        return wrap_data(job.to_dict())
