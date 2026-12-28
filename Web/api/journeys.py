from flask.views import MethodView
from flask_smorest import Blueprint, abort
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import HTTPException

from Web.database import db
from Web.error_text import public_error_text
from Web.models import Journeys
from Web.engine.journeys import (
    create_journey,
    get_journey_snapshot,
    load_journey_container,
    transition_journey,
    unload_journey_container,
    update_journey,
)
from Web.api.auth_utils import require_session_or_api_key, require_operational_access, check_operational_access
from Web.api.schemas import (
    JourneyContainerMovementSchema,
    JourneyCreateSchema,
    JourneyPaginationParameters,
    JourneySchema,
    JourneyTransitionSchema,
    JourneyUpdateSchema,
    wrap_schema_data,
    wrap_schema_list,
)


blp = Blueprint(
    "journeys",
    "journeys",
    url_prefix="/api/journeys",
    description="Outbound journey planning and directed loading API.",
)

JourneyEnvelope = wrap_schema_data(JourneySchema)
JourneyListEnvelope = wrap_schema_list(JourneySchema)


def _wrap_data(data):
    return {"data": data}


def _handle_value_error(exc):
    message = str(exc)
    if "not found" in message.lower():
        abort(404, message=message)
    if "changed since" in message.lower() or "already in use" in message.lower():
        abort(409, message=message)
    abort(422, message=message)


@blp.route("")
class JourneysView(MethodView):
    @require_session_or_api_key
    @blp.arguments(JourneyPaginationParameters, location="query")
    @blp.response(200, JourneyListEnvelope)
    def get(self, args):
        page_number = args.get("page_number", 1)
        page_size = args.get("page_size", 50)
        query = Journeys.query

        if args.get("status"):
            statuses = [value.strip().upper() for value in args["status"].split(",") if value.strip()]
            query = query.filter(Journeys.status.in_(statuses))
        if args.get("reference"):
            query = query.filter(Journeys.reference.ilike(f"%{args['reference']}%"))
        if args.get("dock_location_id"):
            query = query.filter(Journeys.dock_location_id == args["dock_location_id"])
        if args.get("planned_from"):
            query = query.filter(Journeys.planned_departure >= args["planned_from"])
        if args.get("planned_to"):
            query = query.filter(Journeys.planned_departure <= args["planned_to"])

        allowed_sort = {
            "planned_departure": Journeys.planned_departure,
            "-planned_departure": Journeys.planned_departure.desc(),
            "reference": Journeys.reference,
            "-reference": Journeys.reference.desc(),
            "status": Journeys.status,
            "-status": Journeys.status.desc(),
            "created_at": Journeys.created_at,
            "-created_at": Journeys.created_at.desc(),
        }
        for sort_key in str(args.get("sort") or "planned_departure").split(","):
            if sort_key.strip() in allowed_sort:
                query = query.order_by(allowed_sort[sort_key.strip()])

        total = query.order_by(None).count()
        rows = query.limit(page_size).offset((page_number - 1) * page_size).all()
        snapshots = [get_journey_snapshot(str(row.id)) for row in rows]
        return {
            "data": snapshots,
            "meta": {
                "page": {
                    "number": page_number,
                    "size": page_size,
                    "total": total,
                    "total_pages": (total + page_size - 1) // page_size,
                }
            },
        }

    @require_operational_access("shipper", "supervisor")
    @blp.arguments(JourneyCreateSchema)
    @blp.response(201, JourneyEnvelope)
    def post(self, data):
        """Create a journey: a vehicle's planned trip."""
        try:
            journey = create_journey(**data)
            return _wrap_data(get_journey_snapshot(journey.id)), 201
        except ValueError as exc:
            db.session.rollback()
            _handle_value_error(exc)
        except IntegrityError as exc:
            db.session.rollback()
            abort(409, message=public_error_text(exc))
        except HTTPException:
            raise
        except Exception as exc:
            db.session.rollback()
            abort(400, message=public_error_text(exc))


@blp.route("/<string:journey_id>")
class JourneyDetailView(MethodView):
    @require_session_or_api_key
    @blp.response(200, JourneyEnvelope)
    def get(self, journey_id):
        try:
            return _wrap_data(get_journey_snapshot(journey_id))
        except ValueError as exc:
            _handle_value_error(exc)

    @require_operational_access("shipper", "supervisor")
    @blp.arguments(JourneyUpdateSchema)
    @blp.response(200, JourneyEnvelope)
    def patch(self, data, journey_id):
        """Change a journey's planned details."""
        try:
            expected_version = data.pop("expected_version", None)
            if not data:
                abort(422, message="No updatable fields supplied")
            journey = update_journey(
                journey_id,
                values=data,
                expected_version=expected_version,
            )
            return _wrap_data(get_journey_snapshot(journey.id))
        except ValueError as exc:
            db.session.rollback()
            _handle_value_error(exc)
        except IntegrityError as exc:
            db.session.rollback()
            abort(409, message=public_error_text(exc))
        except HTTPException:
            raise
        except Exception as exc:
            db.session.rollback()
            abort(400, message=public_error_text(exc))


@blp.route("/<string:journey_id>/transitions", methods=["POST"])
class JourneyTransitionsView(MethodView):
    @require_operational_access("shipper", "supervisor", process_scripts=("Shipping/directed_loading.py",))
    @blp.arguments(JourneyTransitionSchema)
    @blp.response(200, JourneyEnvelope)
    def post(self, data, journey_id):
        """Move a journey through its stages, such as START_LOADING, CLOSE_LOADING or dispatch."""
        # The loading handset may open/close loading, but cannot dispatch,
        # cancel or otherwise administer the journey.
        if data["action"] not in {"START_LOADING", "CLOSE_LOADING"}:
            check_operational_access("shipper", "supervisor")
        try:
            result = transition_journey(
                journey_id,
                data["action"],
                allow_left_offs=bool(data.get("allow_left_offs", False)),
                expected_version=data.get("expected_version"),
            )
            return _wrap_data(result)
        except ValueError as exc:
            db.session.rollback()
            _handle_value_error(exc)
        except HTTPException:
            raise
        except Exception as exc:
            db.session.rollback()
            abort(400, message=public_error_text(exc))


@blp.route("/<string:journey_id>/container-movements", methods=["POST"])
class JourneyContainerMovementsView(MethodView):
    @require_operational_access("shipper", "supervisor", process_scripts=("Shipping/directed_loading.py",))
    @blp.arguments(JourneyContainerMovementSchema)
    def post(self, data, journey_id):
        """Record a container physically loaded onto a journey, or unloaded to a location."""
        try:
            if data["action"] == "LOAD":
                result = load_journey_container(
                    journey_id,
                    data["container_id"],
                    allow_sequence_override=bool(data.get("allow_sequence_override", False)),
                    strict_selection=bool(data.get("strict_selection", False)),
                    source=data.get("source") or "api.journeys.container_movements",
                )
            else:
                if not data.get("to_location_id"):
                    abort(422, message="to_location_id is required for UNLOAD")
                result = unload_journey_container(
                    journey_id,
                    data["container_id"],
                    to_location_id=data["to_location_id"],
                    reason_code=data.get("reason_code"),
                    source=data.get("source") or "api.journeys.container_movements",
                )
            return _wrap_data(result)
        except ValueError as exc:
            db.session.rollback()
            _handle_value_error(exc)
        except HTTPException:
            raise
        except Exception as exc:
            db.session.rollback()
            abort(400, message=public_error_text(exc))
