from __future__ import annotations

import json

from apispec.ext.marshmallow import MarshmallowPlugin
from flask import jsonify, redirect, request, session
from flask_smorest import Api
from flask_wtf.csrf import validate_csrf
from flask_login import current_user

from Web.api.allocations import blp as allocations_blueprint
from Web.api.allocation_search_engine import blp as allocation_search_engine_blueprint
from Web.api.allocation_templates_engine import blp as allocation_templates_engine_blueprint
from Web.api.auth_utils import _get_session_authenticated_user
from Web.api.client_owner import blp as client_owner_blueprint
from Web.api.containers import blp as containers_blueprint
from Web.api.counts import blp as counts_blueprint
from Web.api.directed_move import blp as directed_move_blueprint
from Web.api.directed_move_engine import blp as directed_move_engine_blueprint
from Web.api.equipment import blp as equipment_blueprint
from Web.api.events import blp as events_blueprint
from Web.api.surface import SURFACE_TAGS, partition_spec
from Web.api.handset import blp as handset_blueprint
from Web.api.inbound_orders import blp as inbound_orders_blueprint
from Web.api.inbound_shipments import blp as inbound_shipments_blueprint
from Web.api.inspections import blp as inspections_blueprint
from Web.api.inventory import blp as inventory_blueprint
from Web.api.journeys import blp as journeys_blueprint
from Web.api.labour import blp as labour_blueprint
from Web.api.lifecycle import blp as lifecycle_blueprint
from Web.api.locations import blp as locations_blueprint
from Web.api.logs import blp as logs_blueprint
from Web.api.lookup_sources import lookup_sources_engine_blp, lookups_blp
from Web.api.move import blp as move_blueprint
from Web.api.orders import blp as orders_blueprint
from Web.api.outbound_shipments import blp as outbound_shipments_blueprint
from Web.api.printing import blp as printing_blueprint
from Web.api.products import blp as products_blueprint
from Web.api.production import boms_blp, work_orders_blp
from Web.api.receipts import blp as receipts_blueprint
from Web.api.receiving_slots import blp as receiving_slots_blueprint
from Web.api.reason_codes import blp as reason_codes_blueprint
from Web.api.replenishments import blp as replenishments_blueprint
from Web.api.sequences import blp as sequences_blueprint
from Web.api.serials import blp as serials_blueprint
from Web.api.session import blp as session_blueprint
from Web.api.search_sources import global_search_blp, search_sources_engine_blp
from Web.api.tasks import blp as tasks_blueprint
from Web.api.users import blp as users_blueprint
from Web.api.waves import blp as waves_blueprint

_API_BLUEPRINTS = [
    events_blueprint,
    locations_blueprint,
    client_owner_blueprint,
    containers_blueprint,
    counts_blueprint,
    equipment_blueprint,
    tasks_blueprint,
    waves_blueprint,
    products_blueprint,
    boms_blp,
    work_orders_blp,
    inbound_orders_blueprint,
    inbound_shipments_blueprint,
    receiving_slots_blueprint,
    receipts_blueprint,
    reason_codes_blueprint,
    replenishments_blueprint,
    allocations_blueprint,
    inventory_blueprint,
    serials_blueprint,
    inspections_blueprint,
    journeys_blueprint,
    labour_blueprint,
    lifecycle_blueprint,
    orders_blueprint,
    outbound_shipments_blueprint,
    printing_blueprint,
    move_blueprint,
    directed_move_blueprint,
    handset_blueprint,
    sequences_blueprint,
    session_blueprint,
    users_blueprint,
    logs_blueprint,
    global_search_blp,
    search_sources_engine_blp,
    lookups_blp,
    lookup_sources_engine_blp,
    directed_move_engine_blueprint,
    allocation_search_engine_blueprint,
    allocation_templates_engine_blueprint,
]


API_DOCS_ENDPOINTS = {"openapi_engine_json", "openapi_swagger_engine", "openapi_swagger_ui"}


def _resolve_schema_name(schema) -> str:
    schema_cls = schema if isinstance(schema, type) else schema.__class__
    name = schema_cls.__name__
    if name.endswith("Schema"):
        name = name[:-6]
    if not isinstance(schema, type):
        if getattr(schema, "partial", False):
            name += "Patch"
        if getattr(schema, "many", False):
            name += "List"
    return name


def configure_api(app, csrf) -> Api:
    app.config["API_TITLE"] = "Warehouse Together API"
    app.config["API_VERSION"] = "v1"
    app.config["OPENAPI_VERSION"] = "3.0.2"
    app.config["OPENAPI_URL_PREFIX"] = "/api/"
    app.config["OPENAPI_SWAGGER_UI_PATH"] = "/swagger"
    # 4.1.3 and later ignore ?url= and ?configUrl=, which let a link load another site's spec here.
    app.config["OPENAPI_SWAGGER_UI_URL"] = "https://cdn.jsdelivr.net/npm/swagger-ui-dist@4.19.1/"

    api_key_header = app.config.get("API_KEY_HEADER_NAME", "X-API-Key")
    app.config["API_SPEC_OPTIONS"] = {
        "security": [{"ApiKeyAuth": []}],
        "components": {
            "securitySchemes": {
                "ApiKeyAuth": {
                    "type": "apiKey",
                    "in": "header",
                    "name": api_key_header,
                }
            }
        },
    }

    api = Api(
        app,
        spec_kwargs={
            "marshmallow_plugin": MarshmallowPlugin(
                schema_name_resolver=_resolve_schema_name
            )
        },
    )

    for bp in _API_BLUEPRINTS:
        if sum(bp.name in tags for tags in SURFACE_TAGS.values()) != 1:
            raise ValueError(f"Blueprint {bp.name} must belong to exactly one API interface")
        csrf.exempt(bp)
        api.register_blueprint(bp)

    _register_session_api_csrf_gate(app)
    _hide_internal_endpoints_from_schema(api)
    app.extensions["designer_openapi"] = lambda: api.spec._to_dict_original(api.spec)
    _register_engine_schema_routes(app, api)
    _override_main_swagger_route(app)
    app.before_request(require_sign_in_for_api_docs)

    return api


def require_sign_in_for_api_docs():
    """The API description is only for people who are signed in."""
    if request.blueprint != "api-docs" and request.endpoint not in API_DOCS_ENDPOINTS:
        return None
    if current_user.is_authenticated:
        return None
    if (request.path or "").endswith(".json"):
        return jsonify({"code": 401, "status": "Unauthorized", "message": "Sign in to see the API description"}), 401
    return redirect("/ui")


def _register_session_api_csrf_gate(app) -> None:
    """Require CSRF for browser-session API writes while preserving token APIs."""

    mutating_methods = {"POST", "PUT", "PATCH", "DELETE"}

    def _request_csrf_token():
        return (
            request.headers.get("X-CSRFToken")
            or request.headers.get("X-CSRF-Token")
            or request.form.get("csrf_token")
        )

    @app.before_request
    def _require_csrf_for_session_api_writes():
        if request.method not in mutating_methods:
            return None
        if not (
            (request.path or "").startswith("/api/")
            or request.blueprint in {bp.name for bp in _API_BLUEPRINTS}
        ):
            return None
        # Loading current_user restores remembered logins before deciding whether
        # this is a browser request. A token header must not bypass browser CSRF.
        # An ended session can still hold a user id. It grants nothing and cannot
        # get a token, so it must not stop the person from signing in again.
        if hasattr(app, "login_manager"):
            browser_authenticated = bool(current_user.is_authenticated or _get_session_authenticated_user())
        else:
            browser_authenticated = bool(session.get("_user_id"))
        if not browser_authenticated:
            return None

        try:
            validate_csrf(_request_csrf_token())
        except Exception:
            return jsonify({
                "code": 400,
                "status": "Bad Request",
                "message": "CSRF token missing or invalid",
                "errors": {"csrf_token": "CSRF token missing or invalid"},
            }), 400
        return None


def _hide_internal_endpoints_from_schema(api: Api) -> None:
    """Publish only domain operations, using the same registry as engine docs."""
    import types
    if not hasattr(api.spec, "_to_dict_original"):
        api.spec._to_dict_original = api.spec.to_dict.__func__
    original = api.spec._to_dict_original

    def filtered(spec):
        return partition_spec(original(spec), public=True)

    api.spec.to_dict = types.MethodType(filtered, api.spec)


def _register_engine_schema_routes(app, api: Api) -> None:
    """All internal and administrative operations share one complementary spec."""
    def _engine_openapi_json():
        original = getattr(api.spec, "_to_dict_original", None)
        raw = original(api.spec) if original else api.spec.to_dict()
        return app.response_class(json.dumps(partition_spec(raw, public=False), indent=2), mimetype="application/json")

    def _engine_swagger_ui():
        # Use flask to directly render flask_smorest's bundled template
        from flask import render_template
        try:
            # Try to use flask_smorest's bundled template directly
            return render_template(
                "swagger_ui.html",
                title="Warehouse Together API (Engine)",
                spec_url="/api/openapi-engine.json",
                swagger_ui_url=app.config.get("OPENAPI_SWAGGER_UI_URL"),
                swagger_ui_config=app.config.get("OPENAPI_SWAGGER_UI_CONFIG", {}),
            )
        except Exception:
            # Fallback if template not found - shouldn't happen but be safe
            from flask import render_template_string
            template = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{{ title }}</title>
  <link rel="stylesheet" type="text/css" href="{{ swagger_ui_url }}swagger-ui.css">
</head>
<body>
  <div id="swagger-ui"></div>
  <script src="{{ swagger_ui_url }}swagger-ui-bundle.js"></script>
  <script src="{{ swagger_ui_url }}swagger-ui-standalone-preset.js"></script>
  <script>
    window.onload = function() {
      SwaggerUIBundle({
        url: "{{ spec_url }}",
        dom_id: '#swagger-ui',
        presets: [SwaggerUIBundle.presets.apis, SwaggerUIStandalonePreset],
        layout: "BaseLayout"
      })
    }
  </script>
</body>
</html>"""
            return render_template_string(
                template,
                title="Warehouse Together API (Engine)",
                spec_url="/api/openapi-engine.json",
                swagger_ui_url=app.config.get("OPENAPI_SWAGGER_UI_URL")
            )

    app.add_url_rule("/api/openapi-engine.json", endpoint="openapi_engine_json", view_func=_engine_openapi_json)
    app.add_url_rule("/api/swagger-engine", endpoint="openapi_swagger_engine", view_func=_engine_swagger_ui)


def _override_main_swagger_route(app) -> None:
    """
    Override the main swagger UI route to use custom title.
    """
    def _wms_swagger_ui():
        from flask import render_template
        try:
            return render_template(
                "swagger_ui.html",
                title="Warehouse Together API (WMS)",
                spec_url="/api/openapi.json",
                swagger_ui_url=app.config.get("OPENAPI_SWAGGER_UI_URL"),
                swagger_ui_config=app.config.get("OPENAPI_SWAGGER_UI_CONFIG", {}),
            )
        except Exception:
            # Fallback if template not found
            from flask import render_template_string
            template = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{{ title }}</title>
  <link rel="stylesheet" type="text/css" href="{{ swagger_ui_url }}swagger-ui.css">
</head>
<body>
  <div id="swagger-ui"></div>
  <script src="{{ swagger_ui_url }}swagger-ui-bundle.js"></script>
  <script src="{{ swagger_ui_url }}swagger-ui-standalone-preset.js"></script>
  <script>
    window.onload = function() {
      SwaggerUIBundle({
        url: "{{ spec_url }}",
        dom_id: '#swagger-ui',
        presets: [SwaggerUIBundle.presets.apis, SwaggerUIStandalonePreset],
        layout: "BaseLayout"
      })
    }
  </script>
</body>
</html>"""
            return render_template_string(
                template,
                title="Warehouse Together API (WMS)",
                spec_url="/api/openapi.json",
                swagger_ui_url=app.config.get("OPENAPI_SWAGGER_UI_URL")
            )
    
    # Override the main swagger route (registered by flask_smorest)
    app.add_url_rule("/api/swagger", endpoint="openapi_swagger_ui", view_func=_wms_swagger_ui, methods=["GET"])
