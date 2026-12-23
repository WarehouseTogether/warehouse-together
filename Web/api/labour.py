from flask import g
from flask.views import MethodView
from flask_smorest import Blueprint, abort
from marshmallow import Schema, fields, validate
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from Web.database import db
from Web.permissions import OPERATIVE_CAPABILITIES
from Web.api.auth_utils import require_operational_access
from Web.api.schemas import wrap_schema_data


blp = Blueprint(
    "labour",
    "labour",
    url_prefix="/api/labour",
    description="The signed-in employee's own activity time",
)

# Time belongs to a person, so an integration key has nothing to record here.
own_time_required = require_operational_access(
    *OPERATIVE_CAPABILITIES, process_scripts=("Utilities/activity_time.py",), allow_api_key=False,
)


class ActivitySchema(Schema):
    activity_code = fields.String()
    name = fields.String()


class CurrentActivitySchema(ActivitySchema):
    since = fields.DateTime()


class RotaSchema(ActivitySchema):
    kind = fields.String(metadata={"description": "ACTIVITY, PAID_BREAK, UNPAID_BREAK, or null when nothing is assigned"})
    shift_starts_at = fields.DateTime()
    shift_ends_at = fields.DateTime()


class ForgottenActivitySchema(ActivitySchema):
    counted_to = fields.DateTime()


class ActivityTimeSchema(Schema):
    current = fields.Nested(CurrentActivitySchema, allow_none=True)
    forgotten = fields.Nested(ForgottenActivitySchema, allow_none=True)
    rota = fields.Nested(RotaSchema, allow_none=True)
    activities = fields.List(fields.Nested(ActivitySchema))
    message = fields.String()


class ActivityTimeCommandSchema(Schema):
    action = fields.String(required=True, validate=validate.OneOf(["START", "STOP"]))
    activity_code = fields.String(load_default=None, allow_none=True)


ActivityTimeEnvelope = wrap_schema_data(ActivityTimeSchema)


def _row(sql, **params):
    row = db.session.execute(text(sql), params).mappings().first()
    return dict(row) if row else None


def activity_state(employee):
    """What the employee is recorded on, what the rota has them on, and what they may start."""
    current = _row(
        """SELECT s.activity_code, a.name, s.started_at AS since
           FROM wms.planning_sessions s JOIN wms.labour_activities a ON a.code = s.activity_code
           WHERE s.user_id = :employee AND s.running ORDER BY s.started_at DESC LIMIT 1""",
        employee=employee,
    )
    forgotten = _row(
        """SELECT s.activity_code, a.name, s.counted_to
           FROM wms.planning_sessions s JOIN wms.labour_activities a ON a.code = s.activity_code
           WHERE s.user_id = :employee AND s.stopped_at IS NULL AND NOT s.running ORDER BY s.started_at DESC LIMIT 1""",
        employee=employee,
    )
    # People sign in shortly before a shift, so one about to start counts as theirs already.
    rota = _row(
        """SELECT b.kind, b.activity_code, a.name, s.starts_at AS shift_starts_at, s.ends_at AS shift_ends_at
           FROM wms.labour_shifts s
           LEFT JOIN wms.labour_shift_blocks b ON b.shift_id = s.id
            AND b.starts_at <= greatest(now(), s.starts_at) AND b.ends_at > greatest(now(), s.starts_at)
           LEFT JOIN wms.labour_activities a ON a.code = b.activity_code
           WHERE s.user_id = :employee AND s.status <> 'CANCELLED'
            AND s.starts_at <= now() + interval '1 hour' AND s.ends_at > now()
           ORDER BY s.starts_at LIMIT 1""",
        employee=employee,
    )
    activities = db.session.execute(
        text(
            """SELECT code AS activity_code, name FROM wms.labour_activities
               WHERE active AND wms.planning_factor(:employee, required_skill_code, current_date) IS NOT NULL
               ORDER BY name, code"""
        ),
        {"employee": employee},
    ).mappings()
    return {"current": current, "forgotten": forgotten, "rota": rota, "activities": [dict(row) for row in activities]}


def record_activity(employee, action, activity_code):
    if action == "START":
        missing = _row(
            """SELECT a.name AS activity, k.name AS skill
               FROM wms.labour_activities a JOIN wms.labour_skills k ON k.code = a.required_skill_code
               WHERE a.code = :activity AND a.active
                AND wms.planning_factor(:employee, a.required_skill_code, current_date) IS NULL""",
            employee=employee, activity=activity_code,
        )
        if missing:
            raise ValueError(f"You need a current {missing['skill']} skill to start {missing['activity']}")
    return db.session.execute(
        text("SELECT wms.planning_clock(:employee, :activity, :action)"),
        {"employee": employee, "activity": activity_code, "action": action},
    ).scalar_one()


@blp.route("/activity")
class ActivityTimeView(MethodView):
    @own_time_required
    @blp.response(200, ActivityTimeEnvelope)
    def get(self):
        """Show the signed-in employee's current activity, rota and available activities"""
        return {"data": activity_state(g.audit_actor["user_id"])}

    @own_time_required
    @blp.arguments(ActivityTimeCommandSchema)
    @blp.response(200, ActivityTimeEnvelope)
    def post(self, args):
        """Start, switch or stop the signed-in employee's recorded activity"""
        employee = g.audit_actor["user_id"]
        try:
            message = record_activity(employee, args["action"], args["activity_code"])
            db.session.commit()
        except ValueError as exc:
            db.session.rollback()
            abort(422, message=str(exc))
        except DBAPIError as exc:
            db.session.rollback()
            if getattr(exc.orig, "pgcode", None) != "P0001":
                raise
            abort(422, message=exc.orig.diag.message_primary)
        return {"data": {**activity_state(employee), "message": message}}
