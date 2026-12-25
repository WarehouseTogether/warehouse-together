from flask import request
from flask.views import MethodView
from flask_smorest import Blueprint, abort
from sqlalchemy.orm import joinedload
from sqlalchemy import asc
from sqlalchemy.exc import IntegrityError
import marshmallow as ma
from marshmallow import ValidationError, fields, validates_schema

from Web.database import db
from Web.error_text import public_error_text
from Web.engine.allocation.immediate import reallocate_orderlines
from Web.models import Locations, LocationTypes, Zones, Areas, AreaZones
from Web.engine.location_lock import apply_location_lock, unlock_locations
from .auth_utils import require_session_or_api_key, require_operational_access
from Web.api.schemas import (
    LocationLockSchema,
    PaginationParameters,
    LocationSchema, 
    LocationPaginationParameters, 
    LocationTypeSchema, 
    LocationTypePaginationParameters,
    wrap_schema_data,
    wrap_schema_list
)

blp = Blueprint(
    'locations', 'locations', url_prefix='/api',
    description='Operations on warehouse locations'
)

def _mark_suspense(locations):
    """Set ``is_suspense`` on locations being returned (one settings read per request)."""
    from Web.engine.inventory.service import get_inventory_adjustment_suspense_location

    suspense_id = get_inventory_adjustment_suspense_location(db.session)
    for location in locations:
        location.is_suspense = suspense_id is not None and str(location.id) == str(suspense_id)


# Envelopes for Swagger and AI documentation
LocationEnvelope = wrap_schema_data(LocationSchema)
LocationListEnvelope = wrap_schema_list(LocationSchema)
LocationTypeEnvelope = wrap_schema_data(LocationTypeSchema)
LocationTypeListEnvelope = wrap_schema_list(LocationTypeSchema)
LocationLockEnvelope = wrap_schema_data(LocationLockSchema)


class ZonePaginationParameters(PaginationParameters):
    page_size = fields.Int(load_default=200, data_key="page[size]", validate=ma.validate.Range(min=1, max=500))
    sort = fields.String(load_default="id")
    q = fields.String(data_key="filter[q]")


class AreaPaginationParameters(PaginationParameters):
    page_size = fields.Int(load_default=200, data_key="page[size]", validate=ma.validate.Range(min=1, max=500))
    sort = fields.String(load_default="id")
    q = fields.String(data_key="filter[q]")


class AreaZonePaginationParameters(PaginationParameters):
    page_size = fields.Int(load_default=500, data_key="page[size]", validate=ma.validate.Range(min=1, max=500))
    sort = fields.String(load_default="area_id")
    area_id = fields.String(data_key="filter[area_id]")
    zone_id = fields.String(data_key="filter[zone_id]")


class ZoneSchema(ma.Schema):
    id = fields.String(required=True)
    description = fields.String(allow_none=True)


class AreaSchema(ma.Schema):
    id = fields.String(required=True)
    name = fields.String(allow_none=True)


class AreaZoneSchema(ma.Schema):
    area_id = fields.String(required=True)
    zone_id = fields.String(required=True)


ZoneListEnvelope = wrap_schema_list(ZoneSchema)
AreaListEnvelope = wrap_schema_list(AreaSchema)
AreaZoneListEnvelope = wrap_schema_list(AreaZoneSchema)

def wrap_data(data):
    return {"data": data}

def wrap_list(data, meta):
    return {"data": data, "meta": meta}


class LocationLockRequestSchema(ma.Schema):
    location_ids = fields.List(fields.String(), required=True)
    in_lock = fields.Boolean(required=True, metadata={"example": False})
    out_lock = fields.Boolean(required=True, metadata={"example": True})
    reason_code = fields.String(required=True, metadata={"example": "DAMAGE"})
    comment = fields.String(required=True, metadata={"example": "Recall quarantine"})
    reference = fields.String(required=False, allow_none=True, metadata={"example": "LOCK-2026-001"})


class LocationLockResponseSchema(ma.Schema):
    location_lock = fields.Nested(LocationLockSchema, allow_none=False)
    location_ids = fields.List(fields.String(), required=True)
    in_lock = fields.Boolean(required=True)
    out_lock = fields.Boolean(required=True)
    released_allocation_ids = fields.List(fields.Integer(), required=True)
    released_allocation_count = fields.Integer(required=True)
    requeued_orderline_ids = fields.List(fields.String(), load_default=list)


class LocationUnlockRequestSchema(ma.Schema):
    location_ids = fields.List(fields.String(), required=False, allow_none=True)
    location_lock_id = fields.Integer(required=False, allow_none=True)

    @validates_schema
    def validate_target(self, data, **kwargs):
        has_location_ids = bool(data.get("location_ids"))
        has_location_lock_id = data.get("location_lock_id") is not None
        if has_location_ids == has_location_lock_id:
            raise ValidationError("Exactly one of location_ids or location_lock_id must be provided")


class LocationUnlockResponseSchema(ma.Schema):
    location_ids = fields.List(fields.String(), required=True)
    released_location_lock_ids = fields.List(fields.Integer(), required=True)
    unlocked_count = fields.Integer(required=True)


LocationLockResponseEnvelope = wrap_schema_data(LocationLockResponseSchema)
LocationUnlockResponseEnvelope = wrap_schema_data(LocationUnlockResponseSchema)


def _build_page_meta(page_number: int, page_size: int, total: int):
    return {
        "page": {
            "number": page_number,
            "size": page_size,
            "total": total,
            "total_pages": (total + page_size - 1) // page_size
        }
    }

def create_location(new_data):
    location_id = new_data.get('id').strip()
    zone_id = new_data.get('zone_id')
    location_type_id = new_data.get('location_type_id')
    
    if not location_id:
        abort(422, message="Validation failed", errors={"id": "ID is required"})

    # Validate existence of Zone and LocationType
    if not Zones.query.get(zone_id):
        abort(422, message="Validation failed", errors={"zone_id": "Zone does not exist"})
    if not LocationTypes.query.get(location_type_id):
        abort(422, message="Validation failed", errors={"location_type_id": "Location type does not exist"})

    # Check for duplicate ID
    if Locations.query.get(location_id):
        abort(409, message="Conflict", errors={"id": "Location ID already exists"})

    new_location = Locations(**new_data)
    db.session.add(new_location)
    
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        abort(422, message="Integrity error during creation")
    except Exception as e:
        db.session.rollback()
        abort(400, message=public_error_text(e))

    return wrap_data(new_location), 201


def update_location(update_data, location_id):
    location = Locations.query.get(location_id)
    if not location:
        abort(404, message="Location not found")

    if 'id' in update_data:
        abort(422, message="Validation failed", errors={"id": "Updating the location ID is not allowed"})

    if not update_data:
         abort(422, message="No updatable fields supplied")

    # Validate foreign keys if they are being updated
    errors = {}
    if 'zone_id' in update_data:
        if not Zones.query.get(update_data['zone_id']):
            errors['zone_id'] = "Zone does not exist"
    
    if 'location_type_id' in update_data:
        if not LocationTypes.query.get(update_data['location_type_id']):
            errors['location_type_id'] = "Location type does not exist"

    if errors:
        abort(422, message="Validation failed", errors=errors)

    for key, value in update_data.items():
        setattr(location, key, value)
    from Web.engine.allocation.opportunities import register_allocation_opportunity
    register_allocation_opportunity(
        db.session, f"Location {location_id} edited ({', '.join(sorted(update_data))})",
        location_ids=[location_id],
    )

    try:
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        abort(400, message=public_error_text(e))

    return wrap_data(location)


@blp.route('/locations')
class LocationsView(MethodView):

    @require_session_or_api_key
    @blp.arguments(LocationPaginationParameters, location='query')
    @blp.response(200, LocationListEnvelope)
    def get(self, args):
        """List locations with filtering, sorting and pagination"""
        # ...
        # ...
        page_number = args.get('page_number', 1)
        page_size = args.get('page_size', 50)
        zone_id = args.get('zone_id')
        location_type_id = args.get('location_type_id')
        sort = args.get('sort', 'id')
        include = args.get('include')
        include_set = {item.strip() for item in include.split(',') if item.strip()} if include else set()

        query = Locations.query

        # Filtering
        if zone_id:
            query = query.filter(Locations.zone_id == zone_id)
        if location_type_id:
            query = query.filter(Locations.location_type_id == location_type_id)

        # Include type
        if 'type' in include_set:
            query = query.options(joinedload(Locations.location_type))
        if 'lock' in include_set:
            query = query.options(joinedload(Locations.lock))

        # Sorting
        allowed_sort_fields = {
            'id': Locations.id,
            'sort_sequence': Locations.sort_sequence,
            'zone_id': Locations.zone_id,
            'location_type_id': Locations.location_type_id,
            '-id': Locations.id.desc(),
            '-sort_sequence': Locations.sort_sequence.desc(),
            '-zone_id': Locations.zone_id.desc(),
            '-location_type_id': Locations.location_type_id.desc()
        }
        
        sort_column = allowed_sort_fields.get(sort, Locations.id.asc())
        query = query.order_by(sort_column)

        # Pagination
        total = query.count()
        paginated_locations = query.limit(page_size).offset((page_number - 1) * page_size).all()
        _mark_suspense(paginated_locations)

        meta = _build_page_meta(page_number, page_size, total)

        return wrap_list(paginated_locations, meta)

    @require_operational_access("configurator", "supervisor")
    @blp.arguments(LocationSchema)
    @blp.response(201, LocationEnvelope)
    def post(self, new_data):
        """Create a new location"""
        return create_location(new_data)

@blp.route('/zones')
class ZonesView(MethodView):

    @require_session_or_api_key
    @blp.arguments(ZonePaginationParameters, location='query')
    @blp.response(200, ZoneListEnvelope)
    def get(self, args):
        """List zones with filtering, sorting and pagination"""
        page_number = args.get('page_number', 1)
        page_size = args.get('page_size', 200)
        sort = args.get('sort', 'id')
        search_query = args.get('q')

        query = Zones.query

        if search_query:
            pattern = f"%{search_query}%"
            query = query.filter(
                db.or_(
                    Zones.id.ilike(pattern),
                    Zones.description.ilike(pattern),
                )
            )

        allowed_sort_fields = {
            'id': Zones.id,
            '-id': Zones.id.desc(),
            'description': Zones.description,
            '-description': Zones.description.desc(),
        }
        query = query.order_by(allowed_sort_fields.get(sort, Zones.id.asc()))

        total = query.count()
        rows = query.limit(page_size).offset((page_number - 1) * page_size).all()
        data = [{'id': row.id, 'description': row.description} for row in rows]
        return wrap_list(data, _build_page_meta(page_number, page_size, total))


@blp.route('/areas')
class AreasView(MethodView):

    @require_session_or_api_key
    @blp.arguments(AreaPaginationParameters, location='query')
    @blp.response(200, AreaListEnvelope)
    def get(self, args):
        """List areas with filtering, sorting and pagination"""
        page_number = args.get('page_number', 1)
        page_size = args.get('page_size', 200)
        sort = args.get('sort', 'id')
        search_query = args.get('q')

        query = Areas.query

        if search_query:
            pattern = f"%{search_query}%"
            query = query.filter(
                db.or_(
                    Areas.id.ilike(pattern),
                    Areas.name.ilike(pattern),
                )
            )

        allowed_sort_fields = {
            'id': Areas.id,
            '-id': Areas.id.desc(),
            'name': Areas.name,
            '-name': Areas.name.desc(),
        }
        query = query.order_by(allowed_sort_fields.get(sort, Areas.id.asc()))

        total = query.count()
        rows = query.limit(page_size).offset((page_number - 1) * page_size).all()
        data = [{'id': row.id, 'name': row.name} for row in rows]
        return wrap_list(data, _build_page_meta(page_number, page_size, total))


@blp.route('/area-zones')
class AreaZonesView(MethodView):

    @require_session_or_api_key
    @blp.arguments(AreaZonePaginationParameters, location='query')
    @blp.response(200, AreaZoneListEnvelope)
    def get(self, args):
        """List area-zone mappings with filtering, sorting and pagination"""
        page_number = args.get('page_number', 1)
        page_size = args.get('page_size', 500)
        sort = args.get('sort', 'area_id')
        area_id = args.get('area_id')
        zone_id = args.get('zone_id')

        query = AreaZones.query

        if area_id:
            query = query.filter(AreaZones.area_id == area_id)
        if zone_id:
            query = query.filter(AreaZones.zone_id == zone_id)

        allowed_sort_fields = {
            'area_id': AreaZones.area_id,
            '-area_id': AreaZones.area_id.desc(),
            'zone_id': AreaZones.zone_id,
            '-zone_id': AreaZones.zone_id.desc(),
        }
        query = query.order_by(allowed_sort_fields.get(sort, AreaZones.area_id.asc()))

        total = query.count()
        rows = query.limit(page_size).offset((page_number - 1) * page_size).all()
        data = [{'area_id': row.area_id, 'zone_id': row.zone_id} for row in rows]
        return wrap_list(data, _build_page_meta(page_number, page_size, total))

@blp.route('/locations/<string:location_id>')
class LocationDetailView(MethodView):

    @require_session_or_api_key
    @blp.response(200, LocationEnvelope)
    def get(self, location_id):
        """Get location details"""
        include = request.args.get('include')
        include_set = {item.strip() for item in include.split(',') if item.strip()} if include else set()
        
        query = Locations.query
        if 'type' in include_set:
            query = query.options(joinedload(Locations.location_type))
        if 'lock' in include_set:
            query = query.options(joinedload(Locations.lock))
            
        location = query.get(location_id)
        if not location:
            abort(404, message="Location not found")

        if 'areas' in include_set:
            rows = (
                db.session.query(AreaZones.area_id)
                .filter(AreaZones.zone_id == location.zone_id)
                .order_by(asc(AreaZones.area_id))
                .all()
            )
            location.area_ids = [row[0] for row in rows]
            location.primary_area_id = location.area_ids[0] if location.area_ids else None

        _mark_suspense([location])
        return wrap_data(location)

    @require_operational_access("configurator", "supervisor")
    @blp.arguments(LocationSchema(partial=True))
    @blp.response(200, LocationEnvelope)
    def patch(self, update_data, location_id):
        """Update location metadata"""
        raw_payload = request.get_json(silent=True) or {}
        forbidden_fields = {"location_lock_id", "location_lock"}
        requested_forbidden_fields = sorted(field for field in forbidden_fields if field in raw_payload)
        if requested_forbidden_fields:
            abort(
                422,
                message="Location lock fields must be updated via the lock/unlock endpoints",
                errors={field: "Use /api/location-locks or /api/location-locks/release" for field in requested_forbidden_fields},
            )

        return update_location(update_data, location_id)


@blp.route('/location-locks', methods=['POST'])
class LocationLockResource(MethodView):

    @require_operational_access("inventory_controller", "supervisor")
    @blp.arguments(LocationLockRequestSchema)
    @blp.response(200, LocationLockResponseEnvelope)
    def post(self, data):
        """Apply a shared lock to one or more locations."""
        try:
            result = apply_location_lock(
                location_ids=data.get("location_ids"),
                in_lock=data.get("in_lock"),
                out_lock=data.get("out_lock"),
                reason_code=data.get("reason_code"),
                comment=data.get("comment"),
                reference=data.get("reference"),
            )
            # Committed: allocate the order lines the OUT lock released.
            reallocate_orderlines(result.get("requeued_orderline_ids"))
            return wrap_data(result)
        except ValueError as e:
            db.session.rollback()
            abort(400, message=str(e))
        except Exception as e:
            db.session.rollback()
            abort(500, message=public_error_text(e))


@blp.route('/location-locks/release', methods=['POST'])
class LocationUnlockResource(MethodView):

    @require_operational_access("inventory_controller", "supervisor")
    @blp.arguments(LocationUnlockRequestSchema)
    @blp.response(200, LocationUnlockResponseEnvelope)
    def post(self, data):
        """Unlock one or more locations or clear all locations sharing a lock."""
        try:
            result = unlock_locations(
                location_ids=data.get("location_ids"),
                location_lock_id=data.get("location_lock_id"),
            )
            return wrap_data(result)
        except ValueError as e:
            db.session.rollback()
            abort(400, message=str(e))
        except Exception as e:
            db.session.rollback()
            abort(500, message=public_error_text(e))


@blp.route('/location-types')
class LocationTypeView(MethodView):

    @require_session_or_api_key
    @blp.arguments(LocationTypePaginationParameters, location='query')
    @blp.response(200, LocationTypeListEnvelope)
    def get(self, args):
        """List location types with pagination and sorting"""
        page_number = args.get('page_number', 1)
        page_size = args.get('page_size', 50)
        sort = args.get('sort', 'id')

        query = LocationTypes.query

        # Sorting
        allowed_sort_fields = {
            'id': LocationTypes.id,
            'name': LocationTypes.name,
            '-id': LocationTypes.id.desc(),
            '-name': LocationTypes.name.desc()
        }
        
        sort_column = allowed_sort_fields.get(sort, LocationTypes.id.asc())
        query = query.order_by(sort_column)

        # Pagination
        total = query.count()
        paginated_types = query.limit(page_size).offset((page_number - 1) * page_size).all()

        meta = _build_page_meta(page_number, page_size, total)

        return wrap_list(paginated_types, meta)

    @require_operational_access("configurator", "supervisor")
    @blp.arguments(LocationTypeSchema)
    @blp.response(201, LocationTypeEnvelope)
    def post(self, new_data):
        """Create a new location type"""
        type_id = new_data.get('id').strip()
        
        if not type_id:
            abort(422, message="Validation failed", errors={"id": "ID is required"})

        # Check for duplicate ID
        if LocationTypes.query.get(type_id):
            abort(409, message="Conflict", errors={"id": "Location type ID already exists"})

        new_type = LocationTypes(**new_data)
        db.session.add(new_type)
        
        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            abort(400, message=public_error_text(e))

        return wrap_data(new_type), 201

@blp.route('/location-types/<string:location_type_id>')
class LocationTypeDetailView(MethodView):

    @require_session_or_api_key
    @blp.response(200, LocationTypeEnvelope)
    def get(self, location_type_id):
        """Get location type details"""
        location_type = LocationTypes.query.get(location_type_id)
        if not location_type:
            abort(404, message="Location type not found")

        return wrap_data(location_type)

    @require_operational_access("configurator", "supervisor")
    @blp.arguments(LocationTypeSchema(partial=True))
    @blp.response(200, LocationTypeEnvelope)
    def patch(self, update_data, location_type_id):
        """Update location type metadata"""
        location_type = LocationTypes.query.get(location_type_id)
        if not location_type:
            abort(404, message="Location type not found")

        if 'id' in update_data:
            abort(
                422,
                message="Validation failed",
                errors={"id": "Updating the location type ID is not allowed"},
            )

        if not update_data:
             abort(422, message="No updatable fields supplied")

        for key, value in update_data.items():
            setattr(location_type, key, value)
        if {'pick_from', 'replenish_from'} & set(update_data):
            from Web.engine.allocation.opportunities import register_allocation_opportunity
            register_allocation_opportunity(
                db.session, f"Location type {location_type_id} edited ({', '.join(sorted(update_data))})",
                location_ids=[row[0] for row in db.session.query(Locations.id).filter(
                    Locations.location_type_id == location_type_id).all()],
            )

        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            abort(400, message=public_error_text(e))

        return wrap_data(location_type)
