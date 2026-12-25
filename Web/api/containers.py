from flask import request
from werkzeug.exceptions import Forbidden
from flask.views import MethodView
from flask_smorest import Blueprint, abort
from Web.api.serials import serial_abort_kwargs
from sqlalchemy.orm import joinedload
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError
from Web.engine.inventory.locking import LockContentionError, is_lock_contention
from sqlalchemy import func
from marshmallow import Schema, ValidationError, fields, validate, validates_schema
from Web.api.fields import WholeQuantity
from Web.engine.packing import close_carton, CartonCloseConflict

from Web.database import db
from Web.error_text import public_error_text
from Web.engine.integration.requests import RequestConflict, stock_command
from Web.models import Allocations, Containers, ContainerTypes, Inventory
from Web.engine.inventory.service import assert_container_attachment_colocated
from Web.engine.inventory.movements import move_containers
from Web.engine.inventory.service import CONTAINER_MOVE_ALLOCATION_POLICIES, DEFAULT_CONTAINER_MOVE_ALLOCATION_POLICY
from Web.engine.journeys.service import assert_container_not_loaded_on_journey
from .auth_utils import require_session_or_api_key, require_operational_access, check_operational_access
from Web.api.schemas import (
    ContainerSchema, 
    ContainerPaginationParameters, 
    ContainerTypeSchema, 
    ContainerTypePaginationParameters,
    wrap_schema_data,
    wrap_schema_list
)
from Web.engine.allocation_statuses import ACTIVE_ALLOCATION_STATUSES

blp = Blueprint(
    'containers', 'containers', url_prefix='/api',
    description='Operations on containers (LPNs / totes / pallets)'
)

# Envelopes for Swagger and AI documentation
ContainerEnvelope = wrap_schema_data(ContainerSchema)
ContainerListEnvelope = wrap_schema_list(ContainerSchema)
ContainerTypeEnvelope = wrap_schema_data(ContainerTypeSchema)
ContainerTypeListEnvelope = wrap_schema_list(ContainerTypeSchema)


class CartonMoveSchema(Schema):
    allocation_id = fields.Integer(required=True, validate=validate.Range(min=1))
    quantity = WholeQuantity(required=True, validate=validate.Range(min=1))
    serial_numbers = fields.List(
        fields.String(validate=validate.Length(min=1, max=500)),
        validate=validate.Length(max=1000),
        metadata={"description": "One serial per unit for products that record serials at packing."},
    )


class SerialOverrideSchema(Schema):
    reason = fields.String(required=True, validate=validate.Length(min=1, max=500))


class CartonCloseSchema(Schema):
    source_container_id = fields.String(required=True, validate=validate.Length(min=1))
    destination_id = fields.String(required=True, validate=validate.Length(min=1))
    moves = fields.List(fields.Nested(CartonMoveSchema), required=True, validate=validate.Length(min=1, max=1000))
    weight = fields.Float(allow_none=True, validate=validate.Range(min=0, min_inclusive=False))
    weight_uom = fields.String(allow_none=True, validate=validate.Length(max=20))
    serial_override = fields.Nested(
        SerialOverrideSchema,
        metadata={"description": "Supervisor approval of serials not recorded as in the warehouse."},
    )


SERIAL_OVERRIDE_FORBIDDEN = 'A supervisor is required to override a serial block'


def _authorize_serial_override(payload):
    # The override is part of the replayed request; only a supervisor may send it.
    if payload.get('serial_override'):
        try:
            check_operational_access('supervisor')
        except Forbidden:
            # Say why, rather than the generic permission message: the app's 403
            # handler reads the description, flask-smorest's the error data.
            error = Forbidden(description=SERIAL_OVERRIDE_FORBIDDEN)
            error.data = {'message': SERIAL_OVERRIDE_FORBIDDEN}
            raise error


class ContainerCreateSchema(ContainerSchema):
    close_carton = fields.Nested(CartonCloseSchema, load_only=True)


class PackingCompletionSchema(CartonCloseSchema):
    type_id = fields.String(allow_none=True)


@blp.route('/containers/<string:container_id>/packing-completion')
class PackingCompletionView(MethodView):
    @require_operational_access('packer', 'supervisor')
    @blp.arguments(PackingCompletionSchema)
    @blp.response(200, ContainerEnvelope)
    def post(self, data, container_id):
        """Atomically close a carton. The container ID is the durable replay key.

        Repeating identical contents returns the original result; changing the
        contents of a previously used container ID is a conflict.
        """
        try:
            payload = dict(data)
            type_id = payload.pop('type_id', None)
            _authorize_serial_override(payload)
            return wrap_data(close_carton(container_id, type_id, payload, actor=_override_actor(payload)))
        except (CartonCloseConflict, LockContentionError) as exc:
            db.session.rollback()
            abort(409, message=str(exc))
        except ValueError as exc:
            abort(422, message=str(exc), **serial_abort_kwargs(exc))
        except IntegrityError:
            db.session.rollback()
            abort(409, message='Carton or stock changed; retry the same packing completion')
        except OperationalError as exc:
            if not is_lock_contention(exc):
                raise
            db.session.rollback()
            abort(409, message='Carton or stock is being changed; retry the same packing completion')


def _override_actor(payload):
    if not payload.get('serial_override'):
        return None
    from flask import g
    return dict(getattr(g, 'audit_actor', {}) or {}) or None


@require_operational_access('packer', 'supervisor')
def _close_carton(carton_id, type_id, payload):
    _authorize_serial_override(payload)
    return close_carton(carton_id, type_id, payload, actor=_override_actor(payload))

def wrap_data(data):
    return {"data": data}

def wrap_list(data, meta):
    return {"data": data, "meta": meta}

def detect_cycle(container_id, parent_id):
    """
    Returns True if setting parent_id as the parent of container_id would create a cycle.
    """
    if not parent_id:
        return False
    if container_id == parent_id:
        return True
    
    current_parent_id = parent_id
    # Walk up the parent chain
    visited = {container_id}
    while current_parent_id:
        if current_parent_id in visited:
            return True
        visited.add(current_parent_id)
        parent_obj = Containers.query.get(current_parent_id)
        if not parent_obj:
            break
        current_parent_id = parent_obj.parent_container_id
    
    return False


def _descendant_container_ids(root_container_id):
    descendants = []
    visited = {root_container_id}
    frontier = [root_container_id]
    while frontier:
        rows = db.session.query(Containers.id).filter(Containers.parent_container_id.in_(frontier)).all()
        frontier = []
        for row in rows:
            child_id = row[0]
            if child_id in visited:
                continue
            visited.add(child_id)
            descendants.append(child_id)
            frontier.append(child_id)
    return descendants


def _allocation_summary(container_id):
    descendant_ids = _descendant_container_ids(container_id)
    container_ids = [container_id, *descendant_ids]
    rows = (
        db.session.query(Allocations.status, func.count(Allocations.id))
        .join(Inventory, Allocations.inventory_id == Inventory.id)
        .filter(Inventory.container_id.in_(container_ids), Allocations.status.in_(ACTIVE_ALLOCATION_STATUSES))
        .group_by(Allocations.status)
        .all()
    )
    counts = {"ALLOCATED": 0, "COMMITTED": 0}
    for status, count in rows:
        counts[str(status)] = int(count or 0)
    allocated_count = sum(counts.values())
    return {
        "container_ids": container_ids,
        "descendant_container_count": len(descendant_ids),
        "active_allocation_counts": counts,
        "active_allocation_count": allocated_count,
        "has_allocated": allocated_count > 0,
    }

class ContainerMovementSchema(Schema):
    container_ids = fields.List(fields.Str(validate=validate.Length(min=1)), required=True,
                                validate=validate.Length(min=1, max=500))
    to_location_id = fields.Str(required=True, validate=validate.Length(min=1))
    allocation_policy = fields.String(
        load_default=DEFAULT_CONTAINER_MOVE_ALLOCATION_POLICY,
        validate=validate.OneOf(sorted(CONTAINER_MOVE_ALLOCATION_POLICIES)),
    )
    mode = fields.String(load_default='atomic', validate=validate.OneOf(['atomic', 'best_effort']))

    @validates_schema
    def distinct_containers(self, data, **kwargs):
        if len(set(data['container_ids'])) != len(data['container_ids']):
            raise ValidationError({'container_ids': ['Container IDs must be distinct']})


@blp.route('/containers/movements', methods=['POST'])
class ContainerMovementsView(MethodView):
    @require_operational_access(
        'inventory_controller', 'supervisor', 'picker', 'packer',
        process_scripts=('Move/move_lp.py', 'Picking/Container_Picking.py', 'Picking/bulk_picking.py'),
    )
    @blp.arguments(ContainerMovementSchema)
    @blp.response(200, description='All requested containers moved atomically.')
    @blp.alt_response(207, description='Best-effort batch contains individual failures.')
    def post(self, data):
        """Move one or many container hierarchies with explicit transaction and allocation policies."""
        result = _perform_container_movements(data)
        return {'data': result}, 207 if result['errors'] else 200


def _perform_container_movements(data, change_source='api.containers.movements'):
    try:
        result, _ = stock_command("move.containers", data, lambda **options: move_containers(
            **data, change_source=change_source, **options))
        return result
    except RequestConflict as exc:
        abort(409, message=str(exc))
    except ValueError as exc:
        abort(400, message=str(exc))
    except SQLAlchemyError:
        db.session.rollback()
        abort(500, message='Database error; no containers in this atomic batch were moved')

@blp.route('/containers')
class ContainersView(MethodView):

    @require_session_or_api_key
    @blp.arguments(ContainerPaginationParameters, location='query')
    @blp.response(200, ContainerListEnvelope)
    def get(self, args):
        """List containers with filtering, sorting and pagination"""
        page_number = args.get('page_number', 1)
        page_size = args.get('page_size', 50)
        type_id = args.get('type_id')
        location_id = args.get('location_id')
        parent_container_id = args.get('parent_container_id')
        sort = args.get('sort', 'id')
        include = args.get('include')

        query = Containers.query
        if args.get('packed_from_container_id'):
            query = query.filter(Containers.packed_from_container_id == args['packed_from_container_id'])

        # Filtering
        if type_id:
            query = query.filter(Containers.type_id == type_id)
        if location_id:
            query = query.filter(
                Containers.inventory_location_id == location_id,
                Containers.inventory_location_count <= 1
            )
        if parent_container_id:
            query = query.filter(Containers.parent_container_id == parent_container_id)

        include_set = {"inventory"}
        if include:
            include_set = {item.strip() for item in include.split(",") if item.strip()}

        # Include related data
        if "type" in include_set:
            query = query.options(joinedload(Containers.type))
        if "inventory" in include_set:
            query = query.options(joinedload(Containers.inventory_rows))

        # Sorting
        allowed_sort_fields = {
            'id': Containers.id,
            'type_id': Containers.type_id,
            'location_id': Containers.inventory_location_id,
            'created_at': Containers.created_at,
            'updated_at': Containers.updated_at,
            '-id': Containers.id.desc(),
            '-type_id': Containers.type_id.desc(),
            '-location_id': Containers.inventory_location_id.desc(),
            '-created_at': Containers.created_at.desc(),
            '-updated_at': Containers.updated_at.desc()
        }
        
        sort_column = allowed_sort_fields.get(sort, Containers.id.asc())
        query = query.order_by(sort_column)

        # Pagination
        total = query.count()
        total_pages = (total + page_size - 1) // page_size
        paginated_containers = query.limit(page_size).offset((page_number - 1) * page_size).all()

        meta = {
            "page": {
                "number": page_number,
                "size": page_size,
                "total": total,
                "total_pages": total_pages
            }
        }

        return wrap_list(paginated_containers, meta)

    @require_operational_access(
        "configurator", "inventory_controller", "supervisor", "picker", "packer",
        process_scripts=(
            "Picking/trolley_scan_and_link_containers.py", "Picking/Container_Picking.py",
            "Utilities/assign_parent_container.py",
        ),
    )
    @blp.arguments(ContainerCreateSchema)
    @blp.response(201, ContainerEnvelope)
    def post(self, new_data):
        """Create a new container"""
        container_id = new_data.get('id').strip()
        type_id = new_data.get('type_id')
        parent_id = new_data.get('parent_container_id')
        
        if not container_id:
            abort(422, message="Validation failed", errors={"id": "ID is required"})

        if 'close_carton' in new_data:
            if parent_id:
                abort(422, message='Close the carton before attaching it to a parent')
            try:
                return wrap_data(_close_carton(container_id, type_id, new_data['close_carton'])), 201
            except CartonCloseConflict as exc:
                abort(409, message=str(exc))
            except ValueError as exc:
                abort(422, message=str(exc), **serial_abort_kwargs(exc))
            except IntegrityError:
                db.session.rollback()
                abort(409, message='Carton or stock changed; retry the same carton close')
            except OperationalError as exc:
                if not is_lock_contention(exc):
                    raise
                db.session.rollback()
                abort(409, message='Carton or stock is being changed; retry the same carton close')

        # Validate existence of FKs
        errors = {}
        if type_id and not ContainerTypes.query.get(type_id):
            errors['type_id'] = "Container type does not exist"
        if 'location_id' in new_data:
            errors['location_id'] = "Location is derived from inventory and cannot be set directly"
        if parent_id:
            if not Containers.query.get(parent_id):
                errors['parent_container_id'] = "Parent container does not exist"
            elif detect_cycle(container_id, parent_id):
                errors['parent_container_id'] = "Cycle detected in container hierarchy"
            else:
                try:
                    assert_container_not_loaded_on_journey(container_id, parent_id)
                    assert_container_attachment_colocated(db.session, container_id, parent_id)
                except ValueError as exc:
                    errors['parent_container_id'] = str(exc)

        if errors:
            abort(422, message="Validation failed", errors=errors)

        # Check for duplicate ID
        if Containers.query.get(container_id):
            abort(409, message="Conflict", errors={"id": "Container ID already exists"})

        new_container = Containers(**new_data)
        db.session.add(new_container)
        
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            abort(422, message="Integrity error during creation")
        except Exception as e:
            db.session.rollback()
            abort(400, message=public_error_text(e))

        return wrap_data(new_container), 201

@blp.route('/containers/<string:container_id>')
class ContainerDetailView(MethodView):

    @require_session_or_api_key
    @blp.response(200, ContainerEnvelope)
    def get(self, container_id):
        """Get container details"""
        include = request.args.get('include')
        
        query = Containers.query
        include_set = {"inventory"}
        if include:
            include_set = {item.strip() for item in include.split(",") if item.strip()}
        if "type" in include_set:
            query = query.options(joinedload(Containers.type))
        if "inventory" in include_set:
            query = query.options(joinedload(Containers.inventory_rows))
            
        container = query.get(container_id)
        if not container:
            abort(404, message="Container not found")

        if "allocation-summary" in include_set:
            container.allocation_summary = _allocation_summary(container_id)

        return wrap_data(container)

    @require_operational_access(
        "configurator", "inventory_controller", "supervisor", "picker", "packer", "shipper",
        process_scripts=("Utilities/assign_parent_container.py",),
    )
    @blp.arguments(ContainerSchema(partial=True))
    @blp.response(200, ContainerEnvelope)
    def patch(self, update_data, container_id):
        """Update container metadata"""
        container = Containers.query.get(container_id)
        if not container:
            abort(404, message="Container not found")

        if 'id' in update_data:
            abort(422, message="Validation failed", errors={"id": "Updating the container ID is not allowed"})

        if not update_data:
             abort(422, message="No updatable fields supplied")

        # Validate foreign keys if they are being updated
        errors = {}
        if 'type_id' in update_data and update_data['type_id']:
            if not ContainerTypes.query.get(update_data['type_id']):
                errors['type_id'] = "Container type does not exist"
        
        if 'location_id' in update_data:
            errors['location_id'] = "Location is derived from inventory and cannot be set directly"

        if 'parent_container_id' in update_data:
            parent_id = update_data['parent_container_id']
            if parent_id and not Containers.query.get(parent_id):
                errors['parent_container_id'] = "Parent container does not exist"
            elif parent_id and detect_cycle(container_id, parent_id):
                errors['parent_container_id'] = "Cycle detected in container hierarchy"
            else:
                try:
                    assert_container_not_loaded_on_journey(container_id, parent_id)
                    assert_container_attachment_colocated(db.session, container_id, parent_id)
                except ValueError as exc:
                    errors['parent_container_id'] = str(exc)

        if errors:
            abort(422, message="Validation failed", errors=errors)

        for key, value in update_data.items():
            setattr(container, key, value)

        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            abort(400, message=public_error_text(e))

        return wrap_data(container)

@blp.route('/container-types')
class ContainerTypeView(MethodView):

    @require_session_or_api_key
    @blp.arguments(ContainerTypePaginationParameters, location='query')
    @blp.response(200, ContainerTypeListEnvelope)
    def get(self, args):
        """List container types with pagination and sorting"""
        page_number = args.get('page_number', 1)
        page_size = args.get('page_size', 50)
        sort = args.get('sort', 'id')

        query = ContainerTypes.query

        # Sorting
        allowed_sort_fields = {
            'id': ContainerTypes.id,
            'name': ContainerTypes.name,
            '-id': ContainerTypes.id.desc(),
            '-name': ContainerTypes.name.desc()
        }
        
        sort_column = allowed_sort_fields.get(sort, ContainerTypes.id.asc())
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
    @blp.arguments(ContainerTypeSchema)
    @blp.response(201, ContainerTypeEnvelope)
    def post(self, new_data):
        """Create a new container type"""
        type_id = new_data.get('id').strip()
        
        if not type_id:
            abort(422, message="Validation failed", errors={"id": "ID is required"})

        # Check for duplicate ID
        if ContainerTypes.query.get(type_id):
            abort(409, message="Conflict", errors={"id": "Container type ID already exists"})

        # Cube rule: If cube provided → store as-is. Else if all 3 dims present → auto-calc.
        length = new_data.get('length')
        width = new_data.get('width')
        height = new_data.get('height')
        cube = new_data.get('cube')

        if cube is None:
            if length is not None and width is not None and height is not None:
                cube = length * width * height

        new_type = ContainerTypes(
            id=type_id,
            name=new_data.get('name'),
            length=length,
            width=width,
            height=height,
            cube=cube
        )
        db.session.add(new_type)
        
        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            abort(400, message=public_error_text(e))

        return wrap_data(new_type), 201

@blp.route('/container-types/<string:container_type_id>')
class ContainerTypeDetailView(MethodView):

    @require_session_or_api_key
    @blp.response(200, ContainerTypeEnvelope)
    def get(self, container_type_id):
        """Get container type details"""
        container_type = ContainerTypes.query.get(container_type_id)
        if not container_type:
            abort(404, message="Container type not found")

        return wrap_data(container_type)

    @require_operational_access("configurator", "supervisor")
    @blp.arguments(ContainerTypeSchema(partial=True))
    @blp.response(200, ContainerTypeEnvelope)
    def patch(self, update_data, container_type_id):
        """Update container type metadata"""
        container_type = ContainerTypes.query.get(container_type_id)
        if not container_type:
            abort(404, message="Container type not found")

        if 'id' in update_data:
            abort(
                422,
                message="Validation failed",
                errors={"id": "Updating the container type ID is not allowed"},
            )

        if not update_data:
             abort(422, message="No updatable fields supplied")

        # Cube rule on patch: if cube explicitly provided → set it.
        # else if dims changed and all 3 available → recalc cube.
        # else leave cube unchanged.
        
        cube_provided = 'cube' in update_data
        dims_changed = any(k in update_data for k in ['length', 'width', 'height'])

        for key, value in update_data.items():
            setattr(container_type, key, value)

        if not cube_provided and dims_changed:
            if container_type.length is not None and container_type.width is not None and container_type.height is not None:
                container_type.cube = container_type.length * container_type.width * container_type.height

        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            abort(400, message=public_error_text(e))

        return wrap_data(container_type)
