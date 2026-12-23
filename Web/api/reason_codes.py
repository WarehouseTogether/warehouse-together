from flask.views import MethodView
from flask_smorest import Blueprint
from marshmallow import Schema, fields

from Web.database import db
from Web.engine.reason_codes import list_reason_codes
from Web.api.schemas import PaginationParameters, wrap_schema_list
from .auth_utils import require_session_or_api_key


blp = Blueprint(
    "reason_codes",
    "reason_codes",
    url_prefix="/api",
    description="Reason code master data API",
)


class ReasonCodeSchema(Schema):
    code = fields.String()
    description = fields.String()
    active = fields.Boolean()


ReasonCodeListEnvelope = wrap_schema_list(ReasonCodeSchema)


class ReasonCodePaginationParameters(PaginationParameters):
    active = fields.Boolean(data_key="filter[active]")
    type_code = fields.String(data_key="filter[type_code]")


def _pagination_meta(page_number: int, page_size: int, total: int) -> dict:
    return {
        "page": {
            "number": page_number,
            "size": page_size,
            "total": total,
            "total_pages": (total + page_size - 1) // page_size,
        }
    }


@blp.route("/reason-codes")
class ReasonCodeListView(MethodView):
    @require_session_or_api_key
    @blp.arguments(ReasonCodePaginationParameters, location="query")
    @blp.response(200, ReasonCodeListEnvelope)
    def get(self, args):
        page_number = args.get("page_number", 1)
        page_size = args.get("page_size", 50)
        active = args.get("active")
        type_code = args.get("type_code")

        rows = list_reason_codes(
            db.session,
            active=active,
            type_code=type_code,
        )
        total = len(rows)
        start = max(0, (page_number - 1) * page_size)
        end = start + page_size
        return {
            "data": rows[start:end],
            "meta": _pagination_meta(page_number, page_size, total),
        }
