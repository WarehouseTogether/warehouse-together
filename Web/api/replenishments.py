from flask import request
from flask.views import MethodView
from flask_smorest import Blueprint, abort
from .auth_utils import require_operational_access
from marshmallow import Schema, fields, validate
from marshmallow.exceptions import ValidationError
from werkzeug.exceptions import HTTPException
from Web.database import db
from Web.error_text import public_error_text
from sqlalchemy.exc import SQLAlchemyError
from Web.engine.movement.generate_replenishments import (
    calculate_replenishments_by_product_and_location,
    generate_dynamic_replenishments,
    generate_min_max_replenishments,
)

blp = Blueprint(
    'replenishments', 'replenishments', url_prefix='/api/replenishments',
    description='Replenishments API for generating replenishment work between bins.'
)

class ReplenishmentSchema(Schema):
    location_id = fields.Str(required=True, description="ID of the location.")
    product_id = fields.Str(required=True, description="ID of the product.")
    owner_id = fields.Str(required=False, allow_none=True, description="Optional owner id for owner-scoped triggers.")

class ReplenishmentGenerationSchema(Schema):
    task_header_status = fields.Str(
        load_default="RELEASED",
        validate=validate.OneOf(["PLANNED", "RELEASED"]),
        metadata={"description": "Status to set on generated replenishment task headers."},
    )
    task_detail_status = fields.Str(
        load_default="RELEASED",
        validate=validate.OneOf(["PLANNED", "RELEASED"]),
        metadata={"description": "Status to set on generated replenishment task details."},
    )
    allocation_template_id = fields.Int(
        required=False,
        allow_none=True,
        metadata={"description": "Optional engine allocation template id used to reserve replenishment source stock."},
    )


class DynamicReplenishmentGenerationSchema(ReplenishmentGenerationSchema):
    order_statuses_to_consider = fields.Str(
        load_default="",
        metadata={"description": "Optional comma-separated order statuses to consider."},
    )
    only_consider_orders_in_waves = fields.Bool(
        load_default=True,
        metadata={"description": "Only consider orders that belong to a wave."},
    )
    wave_statuses_to_consider = fields.Str(
        load_default="",
        metadata={"description": "Optional comma-separated wave statuses to consider when waved-only is enabled."},
    )
    area_id = fields.Str(
        load_default=None,
        allow_none=True,
        metadata={"description": "Optional area id limiting dynamic destination locations."},
    )
    max_skus_per_location = fields.Int(
        load_default=1,
        validate=validate.Range(min=1),
        metadata={"description": "Maximum distinct product ids allowed in a dynamic destination location."},
    )
    destination_strategy = fields.Str(
        load_default="TOP_UP_FIRST",
        validate=validate.OneOf(["TOP_UP_FIRST", "EMPTY_FIRST", "SORT_SEQUENCE"]),
        metadata={"description": "Dynamic destination selection strategy."},
    )
    batch_size = fields.Int(
        load_default=500,
        validate=validate.Range(min=1),
        metadata={"description": "Maximum demand groups to process in one run."},
    )
    max_units_per_location = fields.Int(
        load_default=0,
        validate=validate.Range(min=0),
        metadata={"description": "Maximum units of a product (stock plus open replenishment) sent to one "
                                 "destination; the rest spills to the next location. 0 means no cap."},
    )

@blp.route('/calculate', methods=['POST'])
class CalculateReplenishmentResource(MethodView):

    @require_operational_access("inventory_controller", "supervisor")
    @blp.arguments(ReplenishmentSchema)
    @blp.response(200, description="Replenishment calculation completed successfully.")
    @blp.alt_response(400, description="Invalid input.")
    @blp.alt_response(500, description="Database error.")
    def post(self, data):
        """Calculate replenishment needs for a specific product and location.
        
        This endpoint calculates the replenishment requirements based on the specified location and product.
        """
        try:
            result = calculate_replenishments_by_product_and_location(
                data['location_id'],
                data['product_id'],
                owner_id=data.get('owner_id'),
            )
            status_code = 500 if result.get("status") == "error" else 200
            return {"message": result.get("message"), "result": result}, status_code
        except ValueError as e:
            db.session.rollback()  # Rollback in case of error
            abort(400, message=str(e))
        except SQLAlchemyError as e:
            db.session.rollback()  # Rollback in case of error
            abort(500, message="Database error: " + public_error_text(e))
        except Exception as e:
            # Handle other exceptions/errors
            abort(500, message=public_error_text(e))

@blp.route('/generate-min-max', methods=['POST'])
class GenerateMinMaxReplenishmentsResource(MethodView):

    @require_operational_access("inventory_controller", "supervisor")
    @blp.response(200, description="Min/max replenishments have been generated.")
    @blp.alt_response(500, description="Database error.")
    def post(self):
        """Generate replenishments from configured min/max trigger levels.
        
        This endpoint identifies all static pickfaces that need replenishment and creates replenishment tasks.
        """
        try:
            payload = request.get_json(silent=True) or {}
            try:
                data = ReplenishmentGenerationSchema().load(payload)
            except ValidationError as err:
                abort(422, message=err.messages)
            report = generate_min_max_replenishments(
                task_header_status=data.get("task_header_status", "RELEASED"),
                task_detail_status=data.get("task_detail_status", "RELEASED"),
                allocation_template_id=data.get("allocation_template_id"),
            )
            status_code = 500 if int(report.get("errors") or 0) > 0 else 200
            return {"message": report.get("summary"), "report": report}, status_code
        except HTTPException:
            raise
        except Exception as e:
            abort(500, message=public_error_text(e))


@blp.route('/generate-dynamic', methods=['POST'])
class GenerateDynamicReplenishmentsResource(MethodView):

    @require_operational_access("inventory_controller", "supervisor")
    @blp.response(200, description="Dynamic replenishments have been generated.")
    @blp.alt_response(500, description="Database error.")
    def post(self):
        """Generate demand-led dynamic replenishments for eligible orders."""
        try:
            payload = request.get_json(silent=True) or {}
            try:
                data = DynamicReplenishmentGenerationSchema().load(payload)
            except ValidationError as err:
                abort(422, message=err.messages)
            report = generate_dynamic_replenishments(
                order_statuses_to_consider=data.get("order_statuses_to_consider", ""),
                only_consider_orders_in_waves=data.get("only_consider_orders_in_waves", True),
                wave_statuses_to_consider=data.get("wave_statuses_to_consider", ""),
                area_id=data.get("area_id"),
                max_skus_per_location=data.get("max_skus_per_location", 1),
                destination_strategy=data.get("destination_strategy", "TOP_UP_FIRST"),
                task_header_status=data.get("task_header_status", "RELEASED"),
                task_detail_status=data.get("task_detail_status", "RELEASED"),
                allocation_template_id=data.get("allocation_template_id"),
                batch_size=data.get("batch_size", 500),
                max_units_per_location=data.get("max_units_per_location", 0),
            )
            status_code = 500 if int(report.get("errors") or 0) > 0 else 200
            return {"message": report.get("summary"), "report": report}, status_code
        except HTTPException:
            raise
        except Exception as e:
            abort(500, message=public_error_text(e))
