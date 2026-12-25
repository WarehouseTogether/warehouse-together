from flask import g, request
from flask.views import MethodView
from flask_smorest import Blueprint, abort
from sqlalchemy.orm import joinedload
from sqlalchemy.exc import IntegrityError
from datetime import datetime

from Web.database import db
from Web.error_text import public_error_text
from Web.models import Equipment, EquipmentTypes, Locations, User
from .auth_utils import require_session_or_api_key, require_operational_access, check_operational_access
from Web.api.schemas import (
    EquipmentSchema, 
    EquipmentPaginationParameters, 
    EquipmentTypeSchema, 
    EquipmentTypePaginationParameters,
    wrap_schema_data,
    wrap_schema_list
)

blp = Blueprint(
    'equipment', 'equipment', url_prefix='/api',
    description='Operations on warehouse equipment (forklifts, trolleys, etc.)'
)

# Envelopes for Swagger and AI documentation
EquipmentEnvelope = wrap_schema_data(EquipmentSchema)
EquipmentListEnvelope = wrap_schema_list(EquipmentSchema)
EquipmentTypeEnvelope = wrap_schema_data(EquipmentTypeSchema)
EquipmentTypeListEnvelope = wrap_schema_list(EquipmentTypeSchema)

equipment_operation_required = require_operational_access(
    "picker", "replenisher", "inventory_controller", "supervisor",
    process_scripts=(
        "Utilities/Change_Equipment.py", "Picking/trolley_scan_and_link_containers.py",
        "Picking/bulk_picking.py", "Picking/Container_Picking.py",
    ),
)


def _equipment_user_id(requested_user_id):
    """Operators act as themselves; supervisors may explicitly assign a user."""
    if requested_user_id is not None:
        try:
            if isinstance(requested_user_id, bool):
                raise ValueError()
            normalized = int(requested_user_id)
            if normalized < 1 or str(normalized) != str(requested_user_id).strip():
                raise ValueError()
            requested_user_id = normalized
        except (TypeError, ValueError):
            abort(422, message="user_id must be a positive integer")
    actor_id = (getattr(g, "audit_actor", {}) or {}).get("user_id")
    if actor_id is not None:
        if requested_user_id is not None and requested_user_id != int(actor_id):
            check_operational_access("supervisor")
        return requested_user_id if requested_user_id is not None else int(actor_id)
    return requested_user_id


def wrap_data(data):
    return {"data": data}

def wrap_list(data, meta):
    return {"data": data, "meta": meta}

@blp.route('/equipment')
class EquipmentView(MethodView):

    @require_session_or_api_key
    @blp.arguments(EquipmentPaginationParameters, location='query')
    @blp.response(200, EquipmentListEnvelope)
    def get(self, args):
        """List equipment with filtering, sorting and pagination"""
        page_number = args.get('page_number', 1)
        page_size = args.get('page_size', 50)
        type_id = args.get('equipment_type_id')
        location_id = args.get('location_id')
        active = args.get('active')
        current_user_id = args.get('current_user_id')
        is_logged_on = args.get('is_logged_on')
        sort = args.get('sort', 'id')
        include = args.get('include', '')

        query = Equipment.query

        # Filtering
        if type_id:
            query = query.filter(Equipment.equipment_type_id == type_id)
        if location_id:
            query = query.filter(Equipment.location_id == location_id)
        if active is not None:
            query = query.filter(Equipment.active == active)
        if current_user_id is not None:
            query = query.filter(Equipment.current_user_id == current_user_id)
        if is_logged_on is not None:
            if is_logged_on:
                query = query.filter(Equipment.current_user_id.isnot(None))
            else:
                query = query.filter(Equipment.current_user_id.is_(None))

        # Include expansions
        includes = include.split(',')
        if 'type' in includes:
            query = query.options(joinedload(Equipment.type))
        if 'location' in includes:
            query = query.options(joinedload(Equipment.location))
        if 'current_user' in includes:
            query = query.options(joinedload(Equipment.current_user))

        # Sorting
        allowed_sort_fields = {
            'id': Equipment.id,
            'updated_at': Equipment.updated_at,
            'created_at': Equipment.created_at,
            '-id': Equipment.id.desc(),
            '-updated_at': Equipment.updated_at.desc(),
            '-created_at': Equipment.created_at.desc()
        }
        
        sort_column = allowed_sort_fields.get(sort, Equipment.id.asc())
        query = query.order_by(sort_column)

        # Pagination
        total = query.count()
        total_pages = (total + page_size - 1) // page_size
        paginated_equipment = query.limit(page_size).offset((page_number - 1) * page_size).all()

        meta = {
            "page": {
                "number": page_number,
                "size": page_size,
                "total": total,
                "total_pages": total_pages
            }
        }

        return wrap_list(paginated_equipment, meta)

    @require_operational_access("configurator", "supervisor")
    @blp.arguments(EquipmentSchema)
    @blp.response(201, EquipmentEnvelope)
    def post(self, new_data):
        """Create a new piece of equipment"""
        equipment_id = new_data.get('id').strip()
        type_id = new_data.get('equipment_type_id')
        location_id = new_data.get('location_id')
        
        if not equipment_id:
            abort(422, message="Validation failed", errors={"id": "ID is required"})

        # Validate existence of FKs
        errors = {}
        if not EquipmentTypes.query.get(type_id):
            errors['equipment_type_id'] = "Equipment type does not exist"
        if not Locations.query.get(location_id):
            errors['location_id'] = "Location does not exist"

        if errors:
            abort(422, message="Validation failed", errors=errors)

        # Check for duplicate ID
        if Equipment.query.get(equipment_id):
            abort(409, message="Conflict", errors={"id": "Equipment ID already exists"})

        # Remove login fields if present (not allowed on create)
        new_data.pop('current_user_id', None)
        new_data.pop('logged_on_at', None)
        new_data.pop('last_logged_off_at', None)

        new_equipment = Equipment(**new_data)
        db.session.add(new_equipment)
        
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            abort(422, message="Integrity error during creation")
        except Exception as e:
            db.session.rollback()
            abort(400, message=public_error_text(e))

        return wrap_data(new_equipment), 201

@blp.route('/equipment/<string:equipment_id>')
class EquipmentDetailView(MethodView):

    @require_session_or_api_key
    @blp.response(200, EquipmentEnvelope)
    def get(self, equipment_id):
        """Get equipment details"""
        include = request.args.get('include', '')
        includes = include.split(',')
        
        query = Equipment.query
        if 'type' in includes:
            query = query.options(joinedload(Equipment.type))
        if 'location' in includes:
            query = query.options(joinedload(Equipment.location))
        if 'current_user' in includes:
            query = query.options(joinedload(Equipment.current_user))
            
        equipment = query.get(equipment_id)
        if not equipment:
            abort(404, message="Equipment not found")

        return wrap_data(equipment)

    @require_operational_access("configurator", "supervisor")
    @blp.arguments(EquipmentSchema(partial=True))
    @blp.response(200, EquipmentEnvelope)
    def patch(self, update_data, equipment_id):
        """Update equipment metadata"""
        equipment = Equipment.query.get(equipment_id)
        if not equipment:
            abort(404, message="Equipment not found")

        if 'id' in update_data:
            abort(422, message="Updating the equipment ID is not allowed")

        # Forbidden login fields
        for field in ['current_user_id', 'logged_on_at', 'last_logged_off_at']:
            if field in update_data:
                abort(422, message=f"Updating {field} via PATCH is not allowed. Use logon/logoff endpoints.")

        if not update_data:
             abort(422, message="No updatable fields supplied")

        # Validate foreign keys if they are being updated
        errors = {}
        if 'equipment_type_id' in update_data:
            if not EquipmentTypes.query.get(update_data['equipment_type_id']):
                errors['equipment_type_id'] = "Equipment type does not exist"
        
        if 'location_id' in update_data:
            if update_data['location_id'] is None:
                errors['location_id'] = "Location cannot be null"
            elif not Locations.query.get(update_data['location_id']):
                errors['location_id'] = "Location does not exist"

        if errors:
            abort(422, message="Validation failed", errors=errors)

        for key, value in update_data.items():
            setattr(equipment, key, value)

        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            abort(400, message=public_error_text(e))

        return wrap_data(equipment)

@blp.route('/equipment/<string:equipment_id>/log-on', methods=['POST'])
class EquipmentLogonView(MethodView):

    @equipment_operation_required
    @blp.response(200, EquipmentEnvelope)
    def post(self, equipment_id):
        """Log a user onto a piece of equipment"""
        data = request.get_json(silent=True) or {}
        user_id = _equipment_user_id(data.get('user_id'))
        
        if not user_id:
            abort(422, message="user_id is required")

        # Atomic lock
        equipment = Equipment.query.with_for_update().get(equipment_id)
        if not equipment:
            abort(404, message="Equipment not found")
            
        if not equipment.active:
            abort(422, message="Equipment is not active")

        if equipment.current_user_id is not None:
            abort(409, message="Equipment is already in use by another user")

        if not User.query.get(user_id):
            abort(422, message="User does not exist")

        equipment.current_user_id = user_id
        equipment.logged_on_at = datetime.utcnow()
        equipment.last_logged_off_at = None
        
        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            abort(400, message=public_error_text(e))
            
        return wrap_data(equipment)

@blp.route('/equipment/<string:equipment_id>/log-off', methods=['POST'])
class EquipmentLogoffView(MethodView):

    @equipment_operation_required
    @blp.response(200, EquipmentEnvelope)
    def post(self, equipment_id):
        """Log the current user off a piece of equipment"""
        data = request.get_json(silent=True) or {}
        user_id = _equipment_user_id(data.get('user_id'))

        # Atomic lock
        equipment = Equipment.query.with_for_update().get(equipment_id)
        if not equipment:
            abort(404, message="Equipment not found")

        if equipment.current_user_id is None:
            abort(422, message="Equipment is not logged on")

        if user_id and equipment.current_user_id != user_id:
            abort(409, message="Provided user_id does not match the current logged-on user")

        equipment.current_user_id = None
        equipment.logged_on_at = None
        equipment.last_logged_off_at = datetime.utcnow()
        
        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            abort(400, message=public_error_text(e))
            
        return wrap_data(equipment)

@blp.route('/equipment-types')
class EquipmentTypeView(MethodView):

    @require_session_or_api_key
    @blp.arguments(EquipmentTypePaginationParameters, location='query')
    @blp.response(200, EquipmentTypeListEnvelope)
    def get(self, args):
        """List equipment types with pagination and sorting"""
        page_number = args.get('page_number', 1)
        page_size = args.get('page_size', 50)
        active = args.get('active')
        sort = args.get('sort', 'id')

        query = EquipmentTypes.query
        if active is not None:
            query = query.filter(EquipmentTypes.active == active)

        # Sorting
        allowed_sort_fields = {
            'id': EquipmentTypes.id,
            'name': EquipmentTypes.name,
            '-id': EquipmentTypes.id.desc(),
            '-name': EquipmentTypes.name.desc()
        }
        
        sort_column = allowed_sort_fields.get(sort, EquipmentTypes.id.asc())
        query = query.order_by(sort_column)

        # Pagination
        total = query.count()
        total_pages = (total + page_size - 1) // page_size
        paginated_types = query.limit(page_size).offset((page_number - 1) * page_size).all()

        meta = {
            "page": {
                "number": page_number,
                "size": page_size,
                "total": total,
                "total_pages": total_pages
            }
        }

        return wrap_list(paginated_types, meta)

    @require_operational_access("configurator", "supervisor")
    @blp.arguments(EquipmentTypeSchema)
    @blp.response(201, EquipmentTypeEnvelope)
    def post(self, new_data):
        """Create a new equipment type"""
        type_id = new_data.get('id').strip()
        
        if not type_id:
            abort(422, message="Validation failed", errors={"id": "ID is required"})

        # Check for duplicate ID
        if EquipmentTypes.query.get(type_id):
            abort(409, message="Conflict", errors={"id": "Equipment type ID already exists"})

        new_type = EquipmentTypes(**new_data)
        db.session.add(new_type)
        
        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            abort(400, message=public_error_text(e))

        return wrap_data(new_type), 201

@blp.route('/equipment-types/<string:equipment_type_id>')
class EquipmentTypeDetailView(MethodView):

    @require_session_or_api_key
    @blp.response(200, EquipmentTypeEnvelope)
    def get(self, equipment_type_id):
        """Get equipment type details"""
        equipment_type = EquipmentTypes.query.get(equipment_type_id)
        if not equipment_type:
            abort(404, message="Equipment type not found")

        return wrap_data(equipment_type)

    @require_operational_access("configurator", "supervisor")
    @blp.arguments(EquipmentTypeSchema(partial=True))
    @blp.response(200, EquipmentTypeEnvelope)
    def patch(self, update_data, equipment_type_id):
        """Update equipment type metadata"""
        equipment_type = EquipmentTypes.query.get(equipment_type_id)
        if not equipment_type:
            abort(404, message="Equipment type not found")

        if 'id' in update_data:
            abort(422, message="Updating the equipment type ID is not allowed")

        if not update_data:
             abort(422, message="No updatable fields supplied")

        for key, value in update_data.items():
            setattr(equipment_type, key, value)

        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            abort(400, message=public_error_text(e))

        return wrap_data(equipment_type)

