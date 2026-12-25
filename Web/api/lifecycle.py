"""Lifecycle configuration and recompute API.

Exposes admin-facing endpoints under ``/api/lifecycle`` for:

* Reading and writing the lifecycle config (``GET / PUT / POST reset``).
* Diagnosing why a wave/order is in its current status (returns the signals
  that fed the rules and the rule(s) that matched).
* Triggering recomputes for a single wave, a single order, or the whole
  dataset (used after editing the config or running data fixes).

The config is stored as a single JSON document in
``engine.global_settings`` under the key ``lifecycle_config`` (see
``engine.lifecycle.config``). The defaults are shipped with the application
and the admin override is opt-in.
"""

from __future__ import annotations

from typing import Any, Dict

import marshmallow as ma
from flask.views import MethodView
from flask_smorest import Blueprint, abort
from werkzeug.exceptions import HTTPException

from Web.database import db
from Web.error_text import public_error_text
from Web.engine.lifecycle import (
    DEFAULT_LIFECYCLE_CONFIG,
    diagnose_order,
    diagnose_wave,
    get_lifecycle_config,
    is_using_default_config,
    recompute_all,
    recompute_order_status,
    recompute_wave_status,
    reset_lifecycle_config,
    set_lifecycle_config,
    validate_lifecycle_config,
)
from Web.engine.lifecycle.config import (
    LifecycleConfigError,
    ORDER_SIGNAL_NAMES,
    WAVE_SIGNAL_NAMES,
)
from .auth_utils import require_session_or_api_key, require_operational_access


blp = Blueprint(
    "lifecycle",
    "lifecycle",
    url_prefix="/api/lifecycle",
    description=(
        "Configurable wave/order lifecycle. The status columns on waves and "
        "orders are derived from operational state (allocations, tasks, "
        "shipments) using rules stored in this configuration."
    ),
)


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class LifecycleConfigSchema(ma.Schema):
    """Loose schema - the canonical validator lives in engine.lifecycle.config."""

    wave = ma.fields.Dict(required=True)
    order = ma.fields.Dict(required=True)


class LifecycleConfigEnvelope(ma.Schema):
    config = ma.fields.Dict(required=True)
    is_default = ma.fields.Boolean(required=True)
    available_signals = ma.fields.Dict(required=True)
    default_config = ma.fields.Dict(required=True)


class LifecycleDiagnoseSchema(ma.Schema):
    wave_id = ma.fields.Integer(allow_none=True)
    order_id = ma.fields.String(allow_none=True)
    current_status = ma.fields.String(allow_none=True)
    is_terminal = ma.fields.Boolean()
    released_at = ma.fields.String(allow_none=True)
    cancelled_at = ma.fields.String(allow_none=True)
    clustering_requested_at = ma.fields.String(allow_none=True)
    computed_status = ma.fields.String(allow_none=True)
    signals = ma.fields.Dict()
    matched_rules = ma.fields.List(ma.fields.Dict())


class LifecycleRecomputeResultSchema(ma.Schema):
    waves_processed = ma.fields.Integer()
    orders_processed = ma.fields.Integer()


class LifecycleRecomputeOneSchema(ma.Schema):
    id = ma.fields.Raw()
    status = ma.fields.String(allow_none=True)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _config_envelope(config: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "config": config,
        "is_default": is_using_default_config(),
        "available_signals": {
            "wave": list(WAVE_SIGNAL_NAMES),
            "order": list(ORDER_SIGNAL_NAMES),
        },
        "default_config": DEFAULT_LIFECYCLE_CONFIG,
    }


# ---------------------------------------------------------------------------
# Config endpoints
# ---------------------------------------------------------------------------


@blp.route("/config")
class LifecycleConfigView(MethodView):
    @require_session_or_api_key
    @blp.response(200, LifecycleConfigEnvelope)
    def get(self):
        """Return the active lifecycle config plus the default and signal catalogue."""
        return _config_envelope(get_lifecycle_config())

    @require_operational_access()
    @blp.arguments(LifecycleConfigSchema)
    @blp.response(200, LifecycleConfigEnvelope)
    @blp.alt_response(422, description="Validation error")
    def put(self, payload):
        """Replace the lifecycle config. Body must be a full ``{wave, order}`` document."""
        try:
            updated = set_lifecycle_config(payload)
        except LifecycleConfigError as exc:
            abort(422, message=str(exc))
        except HTTPException:
            raise
        except Exception as exc:
            db.session.rollback()
            abort(400, message=public_error_text(exc))
        return _config_envelope(updated)


@blp.route("/config/reset")
class LifecycleConfigResetView(MethodView):
    @require_operational_access()
    @blp.response(200, LifecycleConfigEnvelope)
    def post(self):
        """Drop any admin override so the in-code defaults take effect."""
        try:
            reset_lifecycle_config()
        except Exception as exc:
            db.session.rollback()
            abort(400, message=public_error_text(exc))
        return _config_envelope(get_lifecycle_config())


@blp.route("/config/validate")
class LifecycleConfigValidateView(MethodView):
    @require_session_or_api_key
    @blp.arguments(LifecycleConfigSchema)
    @blp.response(200, LifecycleConfigEnvelope)
    @blp.alt_response(422, description="Validation error")
    def post(self, payload):
        """Validate a config without saving it. Useful for editor previews."""
        try:
            normalized = validate_lifecycle_config(payload)
        except LifecycleConfigError as exc:
            abort(422, message=str(exc))
        return {
            "config": normalized,
            "is_default": is_using_default_config(),
            "available_signals": {
                "wave": list(WAVE_SIGNAL_NAMES),
                "order": list(ORDER_SIGNAL_NAMES),
            },
            "default_config": DEFAULT_LIFECYCLE_CONFIG,
        }


# ---------------------------------------------------------------------------
# Diagnose endpoints
# ---------------------------------------------------------------------------


@blp.route("/diagnose/waves/<int:wave_id>")
class LifecycleDiagnoseWaveView(MethodView):
    @require_session_or_api_key
    @blp.response(200, LifecycleDiagnoseSchema)
    @blp.alt_response(404, description="Wave not found")
    def get(self, wave_id):
        """Return the signals and matched rules used to derive a wave's status."""
        result = diagnose_wave(wave_id)
        if result is None:
            abort(404, message="Wave not found")
        return result


@blp.route("/diagnose/orders/<string:order_id>")
class LifecycleDiagnoseOrderView(MethodView):
    @require_session_or_api_key
    @blp.response(200, LifecycleDiagnoseSchema)
    @blp.alt_response(404, description="Order not found")
    def get(self, order_id):
        """Return the signals and matched rules used to derive an order's status."""
        result = diagnose_order(order_id)
        if result is None:
            abort(404, message="Order not found")
        return result


# ---------------------------------------------------------------------------
# Recompute endpoints
# ---------------------------------------------------------------------------


@blp.route("/recompute/waves/<int:wave_id>")
class LifecycleRecomputeWaveView(MethodView):
    @require_operational_access("supervisor")
    @blp.response(200, LifecycleRecomputeOneSchema)
    @blp.alt_response(404, description="Wave not found")
    def post(self, wave_id):
        """Recompute and persist the cached status for a single wave."""
        try:
            new_status = recompute_wave_status(wave_id)
            if new_status is None:
                abort(404, message="Wave not found")
            db.session.commit()
        except HTTPException:
            raise
        except Exception as exc:
            db.session.rollback()
            abort(400, message=public_error_text(exc))
        return {"id": wave_id, "status": new_status}


@blp.route("/recompute/orders/<string:order_id>")
class LifecycleRecomputeOrderView(MethodView):
    @require_operational_access("supervisor")
    @blp.response(200, LifecycleRecomputeOneSchema)
    @blp.alt_response(404, description="Order not found")
    def post(self, order_id):
        """Recompute and persist the cached status for a single order."""
        try:
            new_status = recompute_order_status(order_id)
            if new_status is None:
                abort(404, message="Order not found")
            db.session.commit()
        except HTTPException:
            raise
        except Exception as exc:
            db.session.rollback()
            abort(400, message=public_error_text(exc))
        return {"id": order_id, "status": new_status}


@blp.route("/recompute/all")
class LifecycleRecomputeAllView(MethodView):
    @require_operational_access()
    @blp.response(200, LifecycleRecomputeResultSchema)
    def post(self):
        """Recompute the status of every wave and order. Use after config edits."""
        try:
            counts = recompute_all()
            db.session.commit()
        except Exception as exc:
            db.session.rollback()
            abort(400, message=public_error_text(exc))
        return counts
