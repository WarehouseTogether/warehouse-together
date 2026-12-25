from flask.views import MethodView
from flask_smorest import Blueprint, abort
from .auth_utils import require_operational_access
from .fields import WholeQuantity
from marshmallow import Schema, ValidationError, fields, validate, validates_schema
from Web.database import db
from Web.error_text import public_error_text
from Web.engine.integration.requests import RequestConflict, stock_command
from sqlalchemy.exc import SQLAlchemyError
from Web.engine.inventory.service import (
    move_loose as engine_move_loose,
    merge_inventory_records as engine_merge_inventory_records,
    move_bin as engine_move_bin,
    BIN_MOVE_ALLOCATED_POLICIES,
    BIN_MOVE_COMMITTED_POLICIES,
    BIN_MOVE_UNALLOCATED_ONLY,
    BIN_MOVE_BLOCK,
    move_container as engine_move_container,
    DEFAULT_CONTAINER_MOVE_ALLOCATION_POLICY,
)
from Web.engine.allocation.immediate import reallocate_orderlines

blp = Blueprint(
    'move', 'move', url_prefix='/api/move',
    description='Move API with various operations for managing inventory movement and merging.'
)

class MoveBinSchema(Schema):
    from_bin_id = fields.Str(required=True, description="ID of the source bin.", metadata={"example": "A-01-01"})
    to_bin_id = fields.Str(required=True, description="ID of the destination bin.", metadata={"example": "A-01-02"})
    allocated_policy = fields.Str(
        required=False,
        load_default=BIN_MOVE_UNALLOCATED_ONLY,
        validate=validate.OneOf(list(BIN_MOVE_ALLOCATED_POLICIES)),
        description=(
            "Reserved stock in the bin: UNALLOCATED_ONLY leaves it behind, BLOCK refuses the move, "
            "MOVE takes reservations with the stock, DEALLOCATE releases ALLOCATED reservations first."
        ),
    )
    committed_policy = fields.Str(
        required=False,
        load_default=BIN_MOVE_BLOCK,
        validate=validate.OneOf(list(BIN_MOVE_COMMITTED_POLICIES)),
        description="With DEALLOCATE, picked or packed stock (which cannot be released): BLOCK or MOVE it.",
    )

class MoveLooseSchema(Schema):
    from_location_id = fields.Str(required=True, description="ID of the source location.", metadata={"example": "A-01-01"})
    item_code = fields.Str(required=True, description="Code of the item to be moved.", metadata={"example": "PROD-001"})
    owner_id = fields.Str(required=False, allow_none=True, description="Owner of the stock to move when multiple owners may hold the same SKU.", metadata={"example": "DEFAULT"})
    to_location_id = fields.Str(required=True, description="ID of the destination location.", metadata={"example": "A-01-02"})
    quantity_to_move = WholeQuantity(required=True, description="Quantity of the item to be moved.", metadata={"example": 10})
    from_container = fields.Str(required=False, allow_none=True, description="ID of the source container, if any.", metadata={"example": None})
    to_container = fields.Str(required=False, allow_none=True, description="ID of the destination container, if any.", metadata={"example": None})
    inventory_id = fields.Integer(validate=validate.Range(min=1))
    expected_quantity = WholeQuantity(validate=validate.Range(min=0))
    match_layer = fields.Boolean(
        required=False,
        description="Move only stock of the given lot_id, expiry_date and condition_code (null = none).",
    )
    lot_id = fields.Integer(required=False, allow_none=True, description="Lot of the stock moved (with match_layer).")
    expiry_date = fields.Date(required=False, allow_none=True, description="Expiry of the stock moved (with match_layer).")
    condition_code = fields.Str(required=False, allow_none=True, description="Condition of the stock moved (with match_layer).")
    expected_available_quantity = WholeQuantity(validate=validate.Range(min=0))
    expected_receipt_id = fields.String()
    expected_lot_id = fields.String()
    reason_code = fields.String()

    @validates_schema
    def validate_stock_guards(self, data, **kwargs):
        if any(key.startswith('expected_') for key in data) and 'inventory_id' not in data:
            raise ValidationError({'inventory_id': ['Required when expected stock state is supplied']})

class MergeInventorySchema(Schema):
    location_id = fields.Str(required=True, description="ID of the location where inventory records should be merged.", metadata={"example": "A-01-01"})


@blp.route('/bin-to-bin', methods=['POST'])
class MoveBinResource(MethodView):

    @require_operational_access(
        'inventory_controller', 'supervisor',
        process_scripts=('Move/bin_to_bin_move.py',),
    )
    @blp.arguments(MoveBinSchema)
    @blp.response(200, description="Bin contents moved successfully.")
    @blp.alt_response(400, description="Invalid input or source bin not found.")
    @blp.alt_response(500, description="Database error.")
    def post(self, data):
        """Move the contents of one bin to another bin.
        
        If the destination bin's location type has 'explode_container' set to True, 
        the container field will be set to None for each inventory item moved. 
        After the move, inventory records in the destination bin will be merged 
        if the location type allows merging.
        """
        try:
            result, replayed = stock_command("move.bin", data, lambda **options: engine_move_bin(
                data['from_bin_id'],
                data['to_bin_id'],
                change_source='api.move.bin_to_bin',
                allocated_policy=data.get('allocated_policy'),
                committed_policy=data.get('committed_policy'), **options,
            ))
            result = result if isinstance(result, dict) else {}
            # Committed: allocate the order lines the move released.
            if not replayed:
                reallocate_orderlines(result.get("requeued_orderline_ids"))
            return {"message": "Bin contents moved successfully", "data": result}, 200
        except RequestConflict as exc:
            abort(409, message=str(exc))
        except ValueError as e:
            db.session.rollback()  # Rollback in case of error
            abort(400, message=str(e))
        except SQLAlchemyError as e:
            db.session.rollback()  # Rollback in case of error
            abort(500, message="Database error: " + public_error_text(e))
        except Exception as e:
            # Handle exceptions/errors
            abort(500, message=public_error_text(e))

@blp.route('/move-loose', methods=['POST'])
class MoveLooseResource(MethodView):

    @require_operational_access(
        'inventory_controller', 'supervisor', 'packer',
        process_scripts=('Move/Move_Loose_Stock.py', 'Move/single_step_replen.py'),
    )
    @blp.arguments(MoveLooseSchema)
    @blp.response(200, description="Loose items moved successfully.")
    @blp.alt_response(400, description="Invalid input or insufficient inventory.")
    @blp.alt_response(500, description="Database error.")
    def post(self, data):
        """Move loose items from one location to another.
        
        The quantity specified will be moved from the source location to the destination location. 
        If the destination location type has 'explode_container' set to True, 
        the container field will be set to None for each inventory item moved. 
        After the move, inventory records in both the source and destination locations will be merged 
        if their respective location types allow merging.
        """
        try:
            stock_command("move.loose", data, lambda **options: engine_move_loose(
                from_location_id=data['from_location_id'],
                product_id=data['item_code'],
                to_location_id=data['to_location_id'],
                quantity_to_move=data['quantity_to_move'],
                owner_id=data.get('owner_id'),
                from_container=data.get('from_container'),
                to_container=data.get('to_container'),
                change_source='api.move.move_loose',
                **{key: data[key] for key in (
                    'inventory_id', 'expected_quantity', 'expected_available_quantity',
                    'expected_receipt_id', 'expected_lot_id', 'reason_code',
                    'match_layer', 'lot_id', 'expiry_date', 'condition_code',
                ) if key in data},
                merge_after_move=True, **options,
            ))
            return {"message": "Loose items moved successfully"}, 200
        except RequestConflict as exc:
            abort(409, message=str(exc))
        except ValueError as e:
            db.session.rollback()  # Rollback in case of error
            abort(400, message=str(e))
        except SQLAlchemyError as e:
            db.session.rollback()  # Rollback in case of error
            abort(500, message="Database error: " + public_error_text(e))
        except Exception as e:
            # Handle exceptions/errors
            abort(500, message=public_error_text(e))

@blp.route('/merge-inventory', methods=['POST'])
class MergeInventoryResource(MethodView):

    @require_operational_access('inventory_controller', 'supervisor')
    @blp.arguments(MergeInventorySchema)
    @blp.response(200, description="Inventory records merged successfully.")
    @blp.alt_response(400, description="Invalid input or no inventory found.")
    @blp.alt_response(500, description="Database error.")
    def post(self, data):
        """Merge inventory records at a specified location.
        
        Merges inventory records in the specified location if the location type allows merging. 
        Inventory records are merged if all attributes other than quantity, last_moved date, 
        and id are the same.
        """
        try:
            engine_merge_inventory_records(
                data['location_id'],
                change_source='api.move.merge_inventory',
            )
            return {"message": "Inventory records merged successfully"}, 200
        except ValueError as e:
            db.session.rollback()  # Rollback in case of error
            abort(400, message=str(e))
        except SQLAlchemyError as e:
            db.session.rollback()  # Rollback in case of error
            abort(500, message="Database error: " + public_error_text(e))
        except Exception as e:
            # Handle exceptions/errors
            abort(500, message=public_error_text(e))


def move_container(
    container_id: str,
    to_location_id: str,
    allocation_policy: str = DEFAULT_CONTAINER_MOVE_ALLOCATION_POLICY,
):
    # Backward-compatibility helper: delegate to engine
    return engine_move_container(
        container_id,
        to_location_id,
        allocation_policy=allocation_policy,
    )

def move_bin(from_bin_id: str, to_bin_id: str):
    # Backward-compatibility helper: delegate to engine
    return engine_move_bin(from_bin_id, to_bin_id)

def merge_inventory_records(location_id: str):
    # Backward-compatibility endpoint helper delegates to engine implementation
    return engine_merge_inventory_records(location_id)
