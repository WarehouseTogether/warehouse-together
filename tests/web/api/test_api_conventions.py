from flask import Flask, abort
from flask_smorest import Api
from marshmallow import ValidationError

from Web.api.app_setup import _API_BLUEPRINTS
from Web.api.schemas import PaginationParameters
from Web.routes.errors import register_error_handlers


def _application_with_api_routes():
    app = Flask(__name__)
    app.config.update(
        TESTING=True,
        API_TITLE="API convention test",
        API_VERSION="v1",
        OPENAPI_VERSION="3.0.2",
    )
    api = Api(app)
    for blueprint in _API_BLUEPRINTS:
        api.register_blueprint(blueprint)
    return app


def test_public_api_routes_use_kebab_case_and_no_trailing_slash():
    app = _application_with_api_routes()
    for rule in app.url_map.iter_rules():
        path = str(rule)
        if not path.startswith("/api/") or path.startswith("/api/openapi"):
            continue
        literal_path = "/".join(part for part in path.split("/") if not part.startswith("<"))
        assert "_" not in literal_path, path
        assert not path.endswith("/"), path


def test_superseded_specialist_routes_are_removed():
    app = _application_with_api_routes()
    routes = {str(rule) for rule in app.url_map.iter_rules()}
    assert "/api/products/lookup/<string:code>" not in routes
    assert "/api/receipts/receive" not in routes
    assert "/api/receipts/receive_by_shipment" not in routes
    assert "/api/move/location_context/<string:location_id>" not in routes
    assert "/api/move/container_allocation_summary/<string:container_id>" not in routes
    assert "/api/inbound-orders/<string:inbound_order_id>/header" not in routes
    assert "/api/purchase-orders/<string:po_id>/header" not in routes


def test_shared_pagination_bounds():
    schema = PaginationParameters()
    assert schema.load({}) == {"page_number": 1, "page_size": 50}
    assert schema.load({"page[number]": 2, "page[size]": 100}) == {
        "page_number": 2,
        "page_size": 100,
    }
    for invalid in (
        {"page[number]": 0},
        {"page[size]": 0},
        {"page[size]": 501},
    ):
        try:
            schema.load(invalid)
        except ValidationError:
            continue
        raise AssertionError(f"Expected pagination validation error for {invalid}")


def test_application_api_errors_use_the_standard_envelope_and_hide_internal_details():
    app = Flask(__name__)
    register_error_handlers(app)

    @app.get("/api/fail/<int:status_code>")
    def fail(status_code):
        abort(status_code, description="database connection details")

    client = app.test_client()

    not_found = client.get("/api/fail/404")
    assert not_found.get_json() == {
        "code": 404,
        "status": "Not Found",
        "message": "database connection details",
        "errors": {},
    }

    internal_error = client.get("/api/fail/500")
    assert internal_error.get_json() == {
        "code": 500,
        "status": "Internal Server Error",
        "message": "Internal server error",
        "errors": {},
    }


def test_application_error_handlers_keep_flask_smorest_abort_messages():
    from flask_smorest import abort as smorest_abort

    app = Flask(__name__)
    register_error_handlers(app)

    @app.get("/api/missing")
    def missing():
        smorest_abort(404, message="Wave profile not found", errors={"wave_profile_id": "unknown"})

    @app.get("/api/forbidden")
    def forbidden():
        smorest_abort(403, message="Supervisor access required")

    client = app.test_client()

    assert client.get("/api/missing").get_json() == {
        "code": 404,
        "status": "Not Found",
        "message": "Wave profile not found",
        "errors": {"wave_profile_id": "unknown"},
    }
    assert client.get("/api/forbidden").get_json()["message"] == "Supervisor access required"
    assert client.get("/api/nowhere").get_json()["message"] == "Not found"
