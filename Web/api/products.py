from flask.views import MethodView
from flask_smorest import Blueprint, abort
# from flask_security import auth_required # Removed
from .auth_utils import require_session_or_api_key, require_operational_access # Changed to local import

from marshmallow import Schema, fields
from decimal import Decimal, InvalidOperation
import re
from types import SimpleNamespace

from Web.models import Products, UOM, ProductUOM, ProductBarcode  # Adjust the import statement according to your project structure
from Web.database import db
from Web.error_text import public_error_text
from Web.engine.inventory.traceability import validate_product_traceability_configuration
from Web.engine.ownership import resolve_client

from Web.api.schemas import (
    ProductCreateSchema,
    ProductSchema, 
    ProductPaginationParameters, 
    UOMSchema, 
    UOMPaginationParameters,
    ProductUOMSchema,
    wrap_schema_data,
    wrap_schema_list
)

blp = Blueprint(
    'products', 'products', url_prefix='/api',
    description='Product API'
)

# Envelopes for Swagger and AI documentation
ProductEnvelope = wrap_schema_data(ProductSchema)
ProductListEnvelope = wrap_schema_list(ProductSchema)
UOMEnvelope = wrap_schema_data(UOMSchema)
UOMListEnvelope = wrap_schema_list(UOMSchema)
ProductUOMEnvelope = wrap_schema_data(ProductUOMSchema)
ProductUOMListEnvelope = wrap_schema_list(ProductUOMSchema)
DEFAULT_PRODUCT_UOM_FIELDS = ('default_uom', 'default_inbound_uom', 'default_pick_uom')


def lookup_products_by_code(code):
    """Return every distinct SKU matching an identifier or active barcode."""
    normalized = str(code or "").strip()
    if not normalized:
        return []
    product_ids = {normalized}
    product_ids.update(
        row.product_id
        for row in ProductBarcode.query.filter_by(barcode=normalized, active=True).all()
    )
    return [
        product for product_id in sorted(product_ids)
        if (product := Products.query.get(product_id)) is not None
    ]

def ensure_ea_exists():
    """Ensure the EA UOM exists in the database."""
    ea = UOM.query.get("EA")
    if not ea:
        ea = UOM(code="EA", name="Each", active=True)
        db.session.add(ea)
        db.session.flush()  # Use flush to avoid premature commit if in transaction
    return ea

def normalize_uom_code(value, field_name):
    code = str(value or '').strip().upper()
    if not code:
        abort(422, message="Validation failed", errors={field_name: "UOM code is required"})
    return code


def resolve_default_uom_codes(payload, base_uom_code):
    resolved = {}
    for field_name in DEFAULT_PRODUCT_UOM_FIELDS:
        resolved[field_name] = normalize_uom_code(payload.get(field_name, base_uom_code), field_name)
    return resolved


def validate_default_uom_mappings(product_id, default_uom_values):
    errors = {}
    for field_name, uom_code in default_uom_values.items():
        if not ProductUOM.query.get((product_id, uom_code)):
            errors[field_name] = f"Product UOM '{uom_code}' does not exist for this product"

    if errors:
        abort(422, message="Validation failed", errors=errors)


def normalize_product_uoms(raw_uoms, *, base_uom_code):
    if raw_uoms in (None, {}):
        return {
            base_uom_code: {
                "code": base_uom_code,
                "name": None,
                "active": True,
                "conversion_factor": Decimal("1"),
            }
        }

    if not isinstance(raw_uoms, dict):
        abort(422, message="Validation failed", errors={"uoms": "Must be an object keyed by UOM code"})

    normalized = {}
    errors = {}

    for raw_code, raw_definition in raw_uoms.items():
        code = normalize_uom_code(raw_code, "uoms")
        field_prefix = f"uoms.{code}"

        if not isinstance(raw_definition, dict):
            errors[field_prefix] = "Must be an object"
            continue

        factor_raw = raw_definition.get("conversion_factor")
        try:
            factor = Decimal(str(factor_raw))
        except (InvalidOperation, TypeError, ValueError):
            errors[f"{field_prefix}.conversion_factor"] = "Conversion factor must be a valid decimal"
            continue

        if factor <= 0:
            errors[f"{field_prefix}.conversion_factor"] = "Conversion factor must be greater than 0"
            continue

        if code == base_uom_code and factor != Decimal("1"):
            errors[f"{field_prefix}.conversion_factor"] = "Conversion factor for the base UOM must be 1"
            continue

        name = raw_definition.get("name")
        if name is not None:
            name = str(name).strip() or None

        normalized[code] = {
            "code": code,
            "name": name,
            "active": bool(raw_definition.get("active", True)),
            "conversion_factor": factor,
        }

    if errors:
        abort(422, message="Validation failed", errors=errors)

    normalized.setdefault(
        base_uom_code,
        {
            "code": base_uom_code,
            "name": None,
            "active": True,
            "conversion_factor": Decimal("1"),
        },
    )
    return normalized


def ensure_uoms_exist_for_product(uom_definitions):
    errors = {}

    for code, definition in uom_definitions.items():
        existing = UOM.query.get(code)
        if existing:
            if not existing.active:
                errors[f"uoms.{code}"] = f"UOM '{code}' is inactive"
            continue

        if code == "EA":
            continue

        if not definition.get("name"):
            errors[f"uoms.{code}.name"] = "Name is required when creating a new UOM"
        if definition.get("active") is False:
            errors[f"uoms.{code}.active"] = "Product UOMs must be active when created"

    if errors:
        abort(422, message="Validation failed", errors=errors)

    for code, definition in uom_definitions.items():
        if UOM.query.get(code):
            continue
        if code == "EA":
            ensure_ea_exists()
            continue
        db.session.add(
            UOM(
                code=code,
                name=definition["name"],
                active=definition.get("active", True),
            )
        )


def validate_create_default_uoms(default_uom_values, uom_definitions):
    available_codes = set(uom_definitions.keys())
    errors = {}
    for field_name, uom_code in default_uom_values.items():
        if uom_code not in available_codes:
            errors[field_name] = f"Product UOM '{uom_code}' must be present in uoms when creating a product"
    if errors:
        abort(422, message="Validation failed", errors=errors)


def validate_traceability_settings(payload, *, existing_product=None):
    candidate = SimpleNamespace(
        attribute_group_id=payload.get("attribute_group_id", getattr(existing_product, "attribute_group_id", None)),
        lot_tracked=payload.get("lot_tracked", getattr(existing_product, "lot_tracked", False)),
        expiry_tracked=payload.get("expiry_tracked", getattr(existing_product, "expiry_tracked", False)),
        minimum_life_on_receipt=payload.get(
            "minimum_life_on_receipt",
            getattr(existing_product, "minimum_life_on_receipt", None),
        ),
    )
    try:
        validate_product_traceability_configuration(db.session, candidate)
    except ValueError as exc:
        message = str(exc)
        if "minimum_life_on_receipt" in message:
            abort(422, message="Validation failed", errors={"minimum_life_on_receipt": message})
        if "attribute group" in message or "lot tracking" in message:
            abort(422, message="Validation failed", errors={"attribute_group_id": message})
        abort(422, message="Validation failed", errors={"lot_tracked": message})

@blp.route('/uoms')
class UOMView(MethodView):

    @require_session_or_api_key
    @blp.arguments(UOMPaginationParameters, location='query')
    @blp.response(200, UOMListEnvelope)
    @blp.alt_response(500, description="Database error.")
    def get(self, args):
        """List UOMs with pagination and sorting"""
        page_number = args.get('page_number', 1)
        page_size = args.get('page_size', 50)
        active = args.get('active')
        sort = args.get('sort', 'code')

        query = UOM.query
        if active is not None:
            query = query.filter(UOM.active == active)

        allowed_sort_fields = {
            'code': UOM.code,
            'name': UOM.name,
            '-code': UOM.code.desc(),
            '-name': UOM.name.desc()
        }
        
        sort_column = allowed_sort_fields.get(sort, UOM.code.asc())
        query = query.order_by(sort_column)

        total = query.count()
        total_pages = (total + page_size - 1) // page_size
        paginated_uoms = query.limit(page_size).offset((page_number - 1) * page_size).all()

        meta = {
            "page": {
                "number": page_number,
                "size": page_size,
                "total": total,
                "total_pages": total_pages
            }
        }

        return {"data": paginated_uoms, "meta": meta}

    @require_operational_access("configurator", "supervisor")
    @blp.arguments(UOMSchema)
    @blp.response(201, UOMEnvelope)
    @blp.alt_response(400, description="Invalid input or database error.")
    @blp.alt_response(409, description="UOM code already exists.")
    @blp.alt_response(422, description="Validation failed.")
    def post(self, new_data):
        """Create a new UOM"""
        code = new_data.get('code', '').strip().upper()
        
        if not code:
            abort(422, message="Validation failed", errors={"code": "Code is required"})
            
        if not re.match(r'^[A-Z0-9_]+$', code):
            abort(422, message="Validation failed", errors={"code": "Invalid code format. Use A-Z, 0-9 and _ only."})

        if UOM.query.get(code):
            abort(409, message="Conflict", errors={"code": "UOM code already exists"})

        new_uom = UOM(code=code, name=new_data.get('name'), active=new_data.get('active', True))
        db.session.add(new_uom)
        
        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            abort(400, message=public_error_text(e))

        return {"data": new_uom}, 201

@blp.route('/uoms/<string:code>')
class UOMDetailView(MethodView):

    @require_session_or_api_key
    @blp.response(200, UOMEnvelope)
    @blp.alt_response(404, description="UOM not found.")
    def get(self, code):
        """Get UOM details"""
        uom = UOM.query.get(code.upper())
        if not uom:
            abort(404, message="UOM not found")
        return {"data": uom}

    @require_operational_access("configurator", "supervisor")
    @blp.arguments(UOMSchema(partial=True))
    @blp.response(200, UOMEnvelope)
    @blp.alt_response(400, description="Invalid input or database error.")
    @blp.alt_response(404, description="UOM not found.")
    @blp.alt_response(422, description="Validation failed.")
    def patch(self, update_data, code):
        """Update UOM metadata"""
        uom = UOM.query.get(code.upper())
        if not uom:
            abort(404, message="UOM not found")

        if 'code' in update_data:
            abort(422, message="Updating the UOM code is not allowed")

        for key, value in update_data.items():
            setattr(uom, key, value)

        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            abort(400, message=public_error_text(e))

        return {"data": uom}


def create_product(new_product_data):
    try:
        client = resolve_client(client_id=new_product_data.get('client_id'))
    except ValueError as exc:
        abort(422, message="Validation failed", errors={"client_id": str(exc)})

    raw_uoms = new_product_data.pop('uoms', None)
    base_uom_code = normalize_uom_code(new_product_data.get('base_uom_code', 'EA'), 'base_uom_code')
    default_uom_values = resolve_default_uom_codes(new_product_data, base_uom_code)
    product_uom_definitions = normalize_product_uoms(raw_uoms, base_uom_code=base_uom_code)
    validate_create_default_uoms(default_uom_values, product_uom_definitions)
    ensure_uoms_exist_for_product(product_uom_definitions)

    validate_traceability_settings(new_product_data)

    new_product_data['client_id'] = client.id
    new_product_data['base_uom_code'] = base_uom_code
    new_product_data.update(default_uom_values)
    new_product = Products(**new_product_data)
    db.session.add(new_product)
    db.session.flush()

    for uom_code, definition in product_uom_definitions.items():
        db.session.add(
            ProductUOM(
                product_id=new_product.id,
                uom_code=uom_code,
                conversion_factor=definition["conversion_factor"],
            )
        )

    try:
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        abort(400, message=public_error_text(e))

    return {"data": new_product}, 201


def update_product(update_data, product_id):
    product = Products.query.get_or_404(product_id)

    if 'id' in update_data:
        abort(422, message="Changing the product ID is not allowed.")
        
    if 'base_uom_code' in update_data:
        abort(422, message="Changing the base UOM code is not allowed in v1.")
    if 'client_id' in update_data:
        abort(422, message="Changing the product client_id is not allowed.")

    normalized_defaults = {}
    for field_name in DEFAULT_PRODUCT_UOM_FIELDS:
        if field_name in update_data:
            normalized_defaults[field_name] = normalize_uom_code(update_data[field_name], field_name)

    if normalized_defaults:
        validate_default_uom_mappings(product_id, normalized_defaults)
        update_data.update(normalized_defaults)

    validate_traceability_settings(update_data, existing_product=product)
    
    for key, value in update_data.items():
        setattr(product, key, value)
    
    try:
        db.session.commit()
        return {"data": product}
    except Exception as e:
        db.session.rollback()
        abort(400, message=public_error_text(e))


@blp.route('/products')
class ProductView(MethodView):

    @require_session_or_api_key # Changed
    @blp.arguments(ProductPaginationParameters, location='query')
    @blp.response(200, ProductListEnvelope)
    @blp.alt_response(500, description="Database error.")
    def get(self, args):
        """List all products with pagination"""
        page = args.get('page_number', 1)
        size = args.get('page_size', 50)
        client_id = args.get('client_id')
        code = args.get('code')
        barcode = args.get('barcode')
        active = args.get('active')
        query = Products.query
        if code:
            matches = [
                product for product in lookup_products_by_code(code)
                if (not client_id or product.client_id == client_id)
                and (active is None or product.active == active)
            ]
            total = len(matches)
            start = (page - 1) * size
            return {
                "data": matches[start:start + size],
                "meta": {
                    "page": {
                        "number": page,
                        "size": size,
                        "total": total,
                        "total_pages": (total + size - 1) // size,
                    }
                },
            }
        if client_id:
            query = query.filter(Products.client_id == client_id)
        if barcode:
            query = query.filter(
                Products.id.in_(
                    db.session.query(ProductBarcode.product_id).filter(
                        ProductBarcode.barcode == barcode,
                        ProductBarcode.active.is_(True),
                    )
                )
            )
        if active is not None and hasattr(Products, 'active'):
            query = query.filter(Products.active == active)

        allowed_sort_fields = {
            "id": Products.id,
            "-id": Products.id.desc(),
            "description": Products.description,
            "-description": Products.description.desc(),
        }
        for sort_key in str(args.get("sort") or "id").split(","):
            if sort_key.strip() in allowed_sort_fields:
                query = query.order_by(allowed_sort_fields[sort_key.strip()])

        total = query.count()
        paginated_products = query.limit(size).offset((page - 1) * size).all()
        
        meta = {
            "page": {
                "number": page,
                "size": size,
                "total": total,
                "total_pages": (total + size - 1) // size
            }
        }
        return {"data": paginated_products, "meta": meta}

    @require_operational_access("configurator", "supervisor")
    @blp.arguments(ProductCreateSchema)
    @blp.response(201, ProductEnvelope)
    @blp.alt_response(400, description="Invalid input or database error.")
    @blp.alt_response(422, description="Validation failed.")
    def post(self, new_product_data):
        """Create a new product"""
        return create_product(new_product_data)

@blp.route('/products/<string:product_id>')
class ProductEdit(MethodView):
    @require_session_or_api_key
    @blp.response(200, ProductEnvelope)
    @blp.alt_response(404, description="Product not found.")
    def get(self, product_id):
        """Get a single product by ID"""
        product = Products.query.get_or_404(product_id)
        return {"data": product}
    
    @require_operational_access("configurator", "supervisor")
    @blp.arguments(ProductSchema(partial=True), location='json')
    @blp.response(200, ProductEnvelope)
    @blp.alt_response(400, description="Invalid input or database error.")
    @blp.alt_response(404, description="Product not found.")
    @blp.alt_response(422, description="Validation failed.")
    def patch(self, update_data, product_id):
        """Update an existing product"""
        return update_product(update_data, product_id)


def create_product_uom(new_data, product_id):
    product = Products.query.get_or_404(product_id)
    uom_code = new_data.get('uom_code', '').strip().upper()
    conversion_factor = new_data.get('conversion_factor')

    # Validate UOM exists and is active
    uom = UOM.query.get(uom_code)
    if not uom:
        abort(422, message="Validation failed", errors={"uom_code": "UOM does not exist"})
    if not uom.active:
        abort(422, message="Validation failed", errors={"uom_code": "UOM is not active"})

    if float(conversion_factor) <= 0:
        abort(422, message="Validation failed", errors={"conversion_factor": "Must be greater than 0"})

    # Check if uom_code == product.base_uom_code
    if uom_code == product.base_uom_code:
        if float(conversion_factor) != 1:
            abort(422, message="Validation failed", errors={"conversion_factor": "Conversion factor for base UOM must be 1"})

    # Check for duplicate
    if ProductUOM.query.get((product_id, uom_code)):
        abort(409, message="Conflict", errors={"uom_code": "Mapping already exists for this product"})

    new_mapping = ProductUOM(
        product_id=product_id,
        uom_code=uom_code,
        conversion_factor=conversion_factor
    )
    db.session.add(new_mapping)
    
    try:
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        abort(400, message=public_error_text(e))

    return {"data": new_mapping}, 201


def update_product_uom(update_data, product_id, uom_code):
    uom_code = uom_code.upper()
    product = Products.query.get_or_404(product_id)
    mapping = ProductUOM.query.get_or_404((product_id, uom_code))

    if 'conversion_factor' in update_data:
        factor = update_data['conversion_factor']
        if float(factor) <= 0:
            abort(422, message="Validation failed", errors={"conversion_factor": "Must be greater than 0"})
        
        if uom_code == product.base_uom_code and float(factor) != 1:
            abort(422, message="Validation failed", errors={"conversion_factor": "Conversion factor for base UOM must be 1"})
        
        mapping.conversion_factor = factor

    try:
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        abort(400, message=public_error_text(e))

    return {"data": mapping}


@blp.route('/products/<string:product_id>/uoms')
class ProductUOMView(MethodView):

    @require_session_or_api_key
    @blp.response(200, ProductUOMListEnvelope)
    @blp.alt_response(404, description="Product not found.")
    def get(self, product_id):
        """List UOM conversions for a product"""
        product = Products.query.get_or_404(product_id)
        mappings = ProductUOM.query.filter_by(product_id=product_id).all()
        return {"data": mappings}

    @require_operational_access("configurator", "supervisor")
    @blp.arguments(ProductUOMSchema)
    @blp.response(201, ProductUOMEnvelope)
    @blp.alt_response(400, description="Invalid input or database error.")
    @blp.alt_response(404, description="Product not found.")
    @blp.alt_response(409, description="Mapping already exists.")
    @blp.alt_response(422, description="Validation failed.")
    def post(self, new_data, product_id):
        """Create a new UOM conversion for a product"""
        return create_product_uom(new_data, product_id)

@blp.route('/products/<string:product_id>/uoms/<string:uom_code>')
class ProductUOMDetailView(MethodView):

    @require_operational_access("configurator", "supervisor")
    @blp.arguments(ProductUOMSchema(partial=True))
    @blp.response(200, ProductUOMEnvelope)
    @blp.alt_response(400, description="Invalid input or database error.")
    @blp.alt_response(404, description="Product or UOM mapping not found.")
    @blp.alt_response(422, description="Validation failed.")
    def patch(self, update_data, product_id, uom_code):
        """Update a product UOM conversion factor"""
        return update_product_uom(update_data, product_id, uom_code)

class ProductBarcodeSchema(Schema):
    id = fields.Integer(dump_only=True)
    product_id = fields.String(dump_only=True)
    barcode = fields.String(required=True)
    active = fields.Boolean(load_default=True)
    is_primary = fields.Boolean(load_default=False)
    created_at = fields.DateTime(dump_only=True)


BarcodeEnvelope = wrap_schema_data(ProductBarcodeSchema)


def _barcode_product(product_id):
    product = Products.query.filter_by(id=product_id).with_for_update().populate_existing().first()
    if product is None:
        abort(404, message='Product not found')
    return product


def _write_barcode(product_id, values, existing=None):
    from sqlalchemy.exc import IntegrityError
    values = dict(values)
    barcode = str(values.get('barcode', getattr(existing, 'barcode', ''))).strip()
    if not barcode:
        abort(422, message='Barcode must not be blank')
    # A barcode that is another SKU makes scanning ambiguous even when the
    # barcode table's uniqueness constraint is satisfied.
    if barcode != product_id and db.session.get(Products, barcode) is not None:
        abort(409, message='Barcode is already a different product identifier')
    values['barcode'] = barcode
    if values.get('active', getattr(existing, 'active', True)) is False:
        values['is_primary'] = False
    if values.get('is_primary'):
        ProductBarcode.query.filter_by(product_id=product_id, is_primary=True).update({'is_primary': False})
    if existing is None:
        existing = ProductBarcode(product_id=product_id, **values)
        db.session.add(existing)
    else:
        for key, value in values.items():
            setattr(existing, key, value)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        abort(409, message='Barcode already exists')
    return {'data': existing}


@blp.route('/products/<string:product_id>/barcodes')
class ProductBarcodesView(MethodView):
    @require_session_or_api_key
    @blp.arguments(UOMPaginationParameters, location='query')
    @blp.response(200, wrap_schema_list(ProductBarcodeSchema))
    def get(self, params, product_id):
        Products.query.get_or_404(product_id)
        query = ProductBarcode.query.filter_by(product_id=product_id)
        if params.get('active') is not None:
            query = query.filter_by(active=params['active'])
        size, page = params['page_size'], params['page_number']
        total = query.count()
        return {'data': query.order_by(ProductBarcode.id).limit(size).offset((page - 1) * size).all(),
                'meta': {'page': {'number': page, 'size': size, 'total': total,
                                  'total_pages': (total + size - 1) // size}}}

    @require_operational_access('configurator', 'supervisor')
    @blp.arguments(ProductBarcodeSchema)
    @blp.response(201, BarcodeEnvelope)
    def post(self, data, product_id):
        """Add a barcode to a product."""
        _barcode_product(product_id)
        return _write_barcode(product_id, data)


@blp.route('/products/<string:product_id>/barcodes/<int:barcode_id>')
class ProductBarcodeView(MethodView):
    @require_operational_access('configurator', 'supervisor')
    @blp.arguments(ProductBarcodeSchema(partial=True))
    @blp.response(200, BarcodeEnvelope)
    def patch(self, data, product_id, barcode_id):
        """Change a product's barcode."""
        _barcode_product(product_id)
        row = ProductBarcode.query.filter_by(product_id=product_id, id=barcode_id).first_or_404()
        return _write_barcode(product_id, data, row)

    @require_operational_access('configurator', 'supervisor')
    @blp.response(204)
    def delete(self, product_id, barcode_id):
        """Remove a barcode from a product."""
        _barcode_product(product_id)
        row = ProductBarcode.query.filter_by(product_id=product_id, id=barcode_id).first_or_404()
        db.session.delete(row)
        db.session.commit()
