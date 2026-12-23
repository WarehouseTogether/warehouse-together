import marshmallow as ma
from marshmallow import ValidationError, fields, post_dump, validate, validates_schema
from flask import request, has_request_context
from marshmallow_sqlalchemy import SQLAlchemyAutoSchema
from .fields import WholeQuantity
from Web.models import InboundShipments, InboundShipmentLine, Receipts, InventoryLots, LocationLocks, ReceivingSlots


def _parse_include(default):
    if not has_request_context():
        return default
    include = request.args.get("include")
    if not include:
        return default
    return {item.strip() for item in include.split(",") if item.strip()}


def _effective_inventory_attributes(obj):
    lot = getattr(obj, "lot", None)
    if lot is not None:
        lot_attributes = getattr(lot, "attributes", None)
        if lot_attributes is not None:
            return dict(lot_attributes)
    return None


class InventoryTraceabilityMixin:
    def get_lot_code(self, obj):
        lot = getattr(obj, "lot", None)
        return getattr(lot, "lot_code", None)

    def get_attributes(self, obj):
        return _effective_inventory_attributes(obj)


class PaginationParameters(ma.Schema):
    """Common collection controls used by every public resource."""

    page_number = fields.Int(load_default=1, data_key="page[number]", validate=validate.Range(min=1))
    page_size = fields.Int(load_default=50, data_key="page[size]", validate=validate.Range(min=1, max=500))
    sort = fields.String()

class UOMPaginationParameters(PaginationParameters):
    page_number = fields.Int(load_default=1, data_key="page[number]", validate=validate.Range(min=1))
    page_size = fields.Int(load_default=50, data_key="page[size]", validate=validate.Range(min=1, max=500))
    active = fields.Boolean(data_key="filter[active]")
    sort = fields.String()

class UOMSchema(ma.Schema):
    code = fields.String(required=True, metadata={"example": "EA"})
    name = fields.String(required=True, metadata={"example": "Each"})
    active = fields.Boolean(metadata={"example": True})

    class Meta:
        example = {"code": "EA", "name": "Each", "active": True}

class ProductUOMSchema(ma.Schema):
    product_id = fields.String(dump_only=True, metadata={"example": "PROD-001"})
    uom_code = fields.String(required=True, metadata={"example": "CASE"})
    conversion_factor = fields.Decimal(required=True, as_string=True, metadata={"example": "12"})
    uom_name = fields.String(dump_only=True, attribute="uom.name", metadata={"example": "Case of 12"})

    class Meta:
        example = {
            "product_id": "PROD-001",
            "uom_code": "CASE",
            "conversion_factor": "12",
            "uom_name": "Case of 12"
        }


class ProductCreateUOMValueSchema(ma.Schema):
    name = fields.String(allow_none=True, metadata={"example": "Case of 12"})
    active = fields.Boolean(load_default=True, metadata={"example": True})
    conversion_factor = fields.Decimal(required=True, as_string=True, metadata={"example": "12"})

    class Meta:
        example = {"name": "Case of 12", "active": True, "conversion_factor": "12"}

class LocationPaginationParameters(PaginationParameters):
    page_number = fields.Int(load_default=1, data_key="page[number]", validate=validate.Range(min=1))
    page_size = fields.Int(load_default=50, data_key="page[size]", validate=validate.Range(min=1, max=500))
    zone_id = fields.String(data_key="filter[zone_id]")
    location_type_id = fields.String(data_key="filter[location_type_id]")
    sort = fields.String()
    include = fields.String()

class LocationTypePaginationParameters(PaginationParameters):
    page_number = fields.Int(load_default=1, data_key="page[number]", validate=validate.Range(min=1))
    page_size = fields.Int(load_default=50, data_key="page[size]", validate=validate.Range(min=1, max=500))
    sort = fields.String()

class ProductPaginationParameters(PaginationParameters):
    client_id = fields.String(data_key="filter[client_id]")
    code = fields.String(data_key="filter[code]")
    barcode = fields.String(data_key="filter[barcode]")
    active = fields.Boolean(data_key="filter[active]")

class OrderPaginationParameters(PaginationParameters):
    page_number = fields.Int(load_default=1, data_key="page[number]", validate=validate.Range(min=1))
    page_size = fields.Int(load_default=50, data_key="page[size]", validate=validate.Range(min=1, max=500))
    status = fields.String(data_key="filter[status]")
    client_id = fields.String(data_key="filter[client_id]")
    order_type = fields.String(data_key="filter[type]")
    reference = fields.String(data_key="filter[reference]")
    product_id = fields.String(data_key="filter[product_id]")
    created_from = fields.DateTime(data_key="filter[created_from]")
    created_to = fields.DateTime(data_key="filter[created_to]")

class InboundShipmentPaginationParameters(PaginationParameters):
    page_number = fields.Int(load_default=1, data_key="page[number]", validate=validate.Range(min=1))
    page_size = fields.Int(load_default=50, data_key="page[size]", validate=validate.Range(min=1, max=500))
    status = fields.String(data_key="filter[status]")
    client_id = fields.String(data_key="filter[client_id]")
    planned_from = fields.DateTime(data_key="filter[planned_from]")
    planned_to = fields.DateTime(data_key="filter[planned_to]")
    receiving_slot_id = fields.String(data_key="filter[receiving_slot_id]")
    container_number = fields.String(data_key="filter[container_number]")
    product_id = fields.String(data_key="filter[product_id]")
    owner_id = fields.String(data_key="filter[owner_id]")
    inbound_order_id = fields.String(data_key="filter[inbound_order_id]")

class ReceivingSlotPaginationParameters(PaginationParameters):
    page_number = fields.Int(load_default=1, data_key="page[number]", validate=validate.Range(min=1))
    page_size = fields.Int(load_default=200, data_key="page[size]", validate=validate.Range(min=1, max=500))
    active = fields.Boolean(data_key="filter[active]", load_default=True)
    sort = fields.String(load_default="sort_order")

class ContainerPaginationParameters(PaginationParameters):
    packed_from_container_id = fields.String(data_key="filter[packed_from_container_id]")
    page_number = fields.Int(load_default=1, data_key="page[number]", validate=validate.Range(min=1))
    page_size = fields.Int(load_default=50, data_key="page[size]", validate=validate.Range(min=1, max=500))
    type_id = fields.String(data_key="filter[type_id]")
    location_id = fields.String(data_key="filter[location_id]")
    parent_container_id = fields.String(data_key="filter[parent_container_id]")
    planned_outbound_shipment_id = fields.String(data_key="filter[planned_outbound_shipment_id]")
    sort = fields.String()
    include = fields.String()

class ContainerTypePaginationParameters(PaginationParameters):
    page_number = fields.Int(load_default=1, data_key="page[number]", validate=validate.Range(min=1))
    page_size = fields.Int(load_default=50, data_key="page[size]", validate=validate.Range(min=1, max=500))
    sort = fields.String()

class InventoryPaginationParameters(PaginationParameters):
    page_number = fields.Int(load_default=1, data_key="page[number]", validate=validate.Range(min=1))
    page_size = fields.Int(load_default=50, data_key="page[size]", validate=validate.Range(min=1, max=500))
    product_id = fields.String(data_key="filter[product_id]")
    condition_code = fields.String(data_key="filter[condition_code]")
    serial_number = fields.String(data_key="filter[serial_number]", metadata={"description": "Case-insensitive serial."})
    owner_id = fields.String(data_key="filter[owner_id]")
    location_id = fields.String(data_key="filter[location_id]")
    container_id = fields.String(data_key="filter[container_id]")
    receipt_id = fields.String(data_key="filter[receipt_id]")
    lot_id = fields.Int(data_key="filter[lot_id]")
    lot_code = fields.String(data_key="filter[lot_code]")
    qty_min = fields.Int(data_key="filter[qty_min]", validate=validate.Range(min=0))
    qty_max = fields.Int(data_key="filter[qty_max]", validate=validate.Range(min=0))
    expiry_date_from = fields.Date(data_key="filter[expiry_date_from]")
    expiry_date_to = fields.Date(data_key="filter[expiry_date_to]")
    last_moved_from = fields.DateTime(data_key="filter[last_moved_from]")
    last_moved_to = fields.DateTime(data_key="filter[last_moved_to]")
    has_container = fields.Boolean(data_key="filter[has_container]")
    attributes = fields.String(data_key="filter[attributes]")
    sort = fields.String()
    include = fields.String()

class EquipmentPaginationParameters(PaginationParameters):
    page_number = fields.Int(load_default=1, data_key="page[number]", validate=validate.Range(min=1))
    page_size = fields.Int(load_default=50, data_key="page[size]", validate=validate.Range(min=1, max=500))
    equipment_type_id = fields.String(data_key="filter[equipment_type_id]")
    location_id = fields.String(data_key="filter[location_id]")
    active = fields.Boolean(data_key="filter[active]")
    current_user_id = fields.Int(data_key="filter[current_user_id]")
    is_logged_on = fields.Boolean(data_key="filter[is_logged_on]")
    sort = fields.String()
    include = fields.String()

class EquipmentTypePaginationParameters(PaginationParameters):
    page_number = fields.Int(load_default=1, data_key="page[number]", validate=validate.Range(min=1))
    page_size = fields.Int(load_default=50, data_key="page[size]", validate=validate.Range(min=1, max=500))
    active = fields.Boolean(data_key="filter[active]")
    sort = fields.String()

class TaskHeaderPaginationParameters(PaginationParameters):
    wave_id = fields.Int(data_key="filter[wave_id]")
    page_number = fields.Int(load_default=1, data_key="page[number]", validate=validate.Range(min=1))
    page_size = fields.Int(load_default=50, data_key="page[size]", validate=validate.Range(min=1, max=500))
    status = fields.List(fields.String(), data_key="filter[status]")
    task_type = fields.List(fields.String(), data_key="filter[task_type]")
    task_subtype = fields.List(fields.String(), data_key="filter[task_subtype]")
    user_id = fields.Int(data_key="filter[user_id]")
    equipment_id = fields.String(data_key="filter[equipment_id]")
    container_id = fields.String(data_key="filter[container_id]")
    priority_min = fields.Int(data_key="filter[priority_min]")
    priority_max = fields.Int(data_key="filter[priority_max]")
    reference = fields.String(data_key="filter[reference]")
    reference_like = fields.String(data_key="filter[reference_like]")
    sort = fields.String()
    include = fields.String()

class TaskDetailPaginationParameters(PaginationParameters):
    page_number = fields.Int(load_default=1, data_key="page[number]", validate=validate.Range(min=1))
    page_size = fields.Int(load_default=50, data_key="page[size]", validate=validate.Range(min=1, max=500))
    task_header_id = fields.Int(data_key="filter[task_header_id]")
    status = fields.List(fields.String(), data_key="filter[status]")
    from_location_id = fields.String(data_key="filter[from_location_id]")
    to_location_id = fields.String(data_key="filter[to_location_id]")
    product_id = fields.String(data_key="filter[product_id]")
    user_id = fields.Int(data_key="filter[user_id]")
    equipment_id = fields.String(data_key="filter[equipment_id]")
    container_id = fields.String(data_key="filter[container_id]")
    sort = fields.String()

class TaskNextWorkParameters(ma.Schema):
    unit = fields.String(required=True, validate=validate.OneOf(["header", "detail"]))
    prefer = fields.String(load_default="in_progress", validate=validate.OneOf(["in_progress", "released"]))
    task_type = fields.List(fields.String(), data_key="filter[task_type]")
    task_subtype = fields.List(fields.String(), data_key="filter[task_subtype]")
    status = fields.List(fields.String(), data_key="filter[status]")
    user_id = fields.Int(data_key="filter[user_id]")
    equipment_id = fields.String(data_key="filter[equipment_id]")
    container_id = fields.String(data_key="filter[container_id]")
    area = fields.String(data_key="filter[area]")
    start_from_location_id = fields.String(data_key="filter[start_from_location_id]")
    order_by = fields.String()

class LocationTypeSchema(ma.Schema):
    id = fields.String(metadata={"example": "BIN"})
    name = fields.String(metadata={"example": "Standard Bin"})
    explode_container = fields.Boolean(metadata={"example": False})
    pick_from = fields.Boolean(metadata={"example": True})
    replenish_from = fields.Boolean(metadata={"example": True})
    ship_from = fields.Boolean(metadata={"example": True})
    merge_inventory_entries = fields.Boolean(metadata={"example": True})
    allow_negative_inventory = fields.Boolean(metadata={"example": False})

    class Meta:
        example = {
            "id": "BIN",
            "name": "Standard Bin",
            "explode_container": False,
            "pick_from": True,
            "replenish_from": True,
            "ship_from": True,
            "merge_inventory_entries": True,
            "allow_negative_inventory": False,
        }

class LocationSchema(ma.Schema):
    id = fields.String(required=True, metadata={"example": "A-01-01"})
    zone_id = fields.String(required=True, metadata={"example": "ZONE-1"})
    location_type_id = fields.String(required=True, metadata={"example": "BIN"})
    sort_sequence = fields.Integer(allow_none=True, metadata={"example": 100})
    location_lock_id = fields.Integer(allow_none=True, dump_only=True, metadata={"example": 101})
    type = fields.Nested(LocationTypeSchema, dump_only=True)
    location_lock = fields.Nested("LocationLockSchema", dump_only=True)
    area_ids = fields.List(fields.String(), dump_only=True)
    primary_area_id = fields.String(allow_none=True, dump_only=True)
    is_suspense = fields.Boolean(
        dump_only=True,
        metadata={
            "example": False,
            "description": "True for the configured inventory adjustment suspense location. Stock written "
                           "off there needs no serials, whatever the product's serial capture mode. "
                           "Returned by GET /api/locations and GET /api/locations/{id}.",
        },
    )

    @post_dump
    def apply_includes(self, data, **kwargs):
        include_set = _parse_include(set())
        if "type" not in include_set:
            data.pop("type", None)
        if "location_lock" not in include_set:
            data.pop("location_lock", None)
        if "areas" not in include_set:
            data.pop("area_ids", None)
            data.pop("primary_area_id", None)
        return data

    class Meta:
        example = {
            "id": "A-01-01",
            "zone_id": "ZONE-1",
            "location_type_id": "BIN",
            "sort_sequence": 100,
            "location_lock_id": None,
        }


class LocationLockSchema(ma.Schema):
    id = fields.Integer(dump_only=True, metadata={"example": 101})
    reason_code = fields.String(dump_only=True, metadata={"example": "DAMAGE"})
    comment = fields.String(dump_only=True, metadata={"example": "Recall quarantine"})
    reference = fields.String(allow_none=True, dump_only=True, metadata={"example": "LOCK-2026-001"})
    in_lock = fields.Boolean(dump_only=True, metadata={"example": False})
    out_lock = fields.Boolean(dump_only=True, metadata={"example": True})
    status = fields.String(dump_only=True, metadata={"example": "ACTIVE"})
    created_at = fields.DateTime(allow_none=True, dump_only=True)
    created_by_user_id = fields.Integer(allow_none=True, dump_only=True)
    created_by_username = fields.String(allow_none=True, dump_only=True)
    released_at = fields.DateTime(allow_none=True, dump_only=True)
    released_by_user_id = fields.Integer(allow_none=True, dump_only=True)
    released_by_username = fields.String(allow_none=True, dump_only=True)

    class Meta:
        model = LocationLocks
        example = {
            "id": 101,
            "reason_code": "DAMAGE",
            "comment": "Recall quarantine",
            "reference": "LOCK-2026-001",
            "in_lock": False,
            "out_lock": True,
            "status": "ACTIVE",
        }

class ContainerTypeSchema(ma.Schema):
    id = fields.String(metadata={"example": "TOTE"})
    name = fields.String(metadata={"example": "Standard Tote"})
    length = fields.Integer(metadata={"example": 600})
    width = fields.Integer(metadata={"example": 400})
    height = fields.Integer(metadata={"example": 300})
    cube = fields.Integer(metadata={"example": 72000000})

    class Meta:
        example = {
            "id": "TOTE",
            "name": "Standard Tote",
            "length": 600,
            "width": 400,
            "height": 300,
            "cube": 72000000
        }

class ContainerSchema(ma.Schema):
    packed_from_container_id = fields.String(dump_only=True, allow_none=True)
    packing_close = fields.Raw(dump_only=True, allow_none=True)
    id = fields.String(required=True, metadata={"example": "CONT-001"})
    type_id = fields.String(allow_none=True, metadata={"example": "TOTE"})
    location_id = fields.String(dump_only=True, metadata={"example": "A-01-01"})
    parent_container_id = fields.String(allow_none=True, metadata={"example": None})
    planned_outbound_shipment_id = fields.String(allow_none=True, dump_only=True)
    shipment_assignment_source = fields.String(allow_none=True, dump_only=True)
    shipment_assigned_at = fields.DateTime(allow_none=True, dump_only=True)
    version = fields.Integer(dump_only=True)
    is_empty = fields.Boolean(dump_only=True, metadata={"example": True})
    has_active_tasks = fields.Boolean(dump_only=True, metadata={"example": False})
    created_at = fields.DateTime(dump_only=True)
    updated_at = fields.DateTime(dump_only=True)
    type = fields.Nested(ContainerTypeSchema, dump_only=True)
    inventory_rows = fields.List(fields.Nested("InventoryInContainerSchema"), dump_only=True)
    allocation_summary = fields.Raw(dump_only=True)

    @post_dump
    def apply_includes(self, data, **kwargs):
        include_set = _parse_include({"inventory"})
        if "type" not in include_set:
            data.pop("type", None)
        if "inventory" not in include_set:
            data.pop("inventory_rows", None)
        if "allocation-summary" not in include_set:
            data.pop("allocation_summary", None)
        return data

    class Meta:
        example = {
            "id": "CONT-001",
            "type_id": "TOTE",
            "location_id": "A-01-01",
            "parent_container_id": None
        }

class UserSchema(ma.Schema):
    id = fields.Int(dump_only=True, metadata={"example": 1})
    username = fields.String(metadata={"example": "jdoe"})
    email = fields.String(metadata={"example": "jdoe@example.com"})

    class Meta:
        example = {"id": 1, "username": "jdoe", "email": "jdoe@example.com"}

class EquipmentTypeSchema(ma.Schema):
    id = fields.String(required=True, metadata={"example": "TROLLEY"})
    name = fields.String(metadata={"example": "Picking Trolley"})
    active = fields.Boolean(metadata={"example": True})

    class Meta:
        example = {"id": "TROLLEY", "name": "Picking Trolley", "active": True}

class EquipmentSchema(ma.Schema):
    id = fields.String(required=True, metadata={"example": "TROLLEY-01"})
    equipment_type_id = fields.String(required=True, metadata={"example": "TROLLEY"})
    location_id = fields.String(required=True, metadata={"example": "A-01-01"})
    active = fields.Boolean(metadata={"example": True})
    is_empty = fields.Boolean(dump_only=True, metadata={"example": True})
    current_user_id = fields.Int(allow_none=True, dump_only=True, metadata={"example": 1})
    logged_on_at = fields.DateTime(allow_none=True, dump_only=True)
    last_logged_off_at = fields.DateTime(allow_none=True, dump_only=True)
    created_at = fields.DateTime(dump_only=True)
    updated_at = fields.DateTime(dump_only=True)

    # Derived
    is_logged_on = fields.Method("get_is_logged_on", dump_only=True, metadata={"example": True})

    # Expansions
    type = fields.Nested(EquipmentTypeSchema, dump_only=True)
    location = fields.Nested(LocationSchema, dump_only=True)
    current_user = fields.Nested(UserSchema, dump_only=True)

    @post_dump
    def apply_includes(self, data, **kwargs):
        include_set = _parse_include(set())
        if "type" not in include_set:
            data.pop("type", None)
        if "location" not in include_set:
            data.pop("location", None)
        if "current_user" not in include_set:
            data.pop("current_user", None)
        return data

    class Meta:
        example = {
            "id": "TROLLEY-01",
            "equipment_type_id": "TROLLEY",
            "location_id": "A-01-01",
            "active": True,
            "current_user_id": 1,
            "is_logged_on": True
        }

    def get_is_logged_on(self, obj):
        return obj.current_user_id is not None


class ClientSchema(ma.Schema):
    id = fields.String(required=True, metadata={"example": "DEFAULT"})
    name = fields.String(required=True, metadata={"example": "Default Client"})
    active = fields.Boolean(load_default=True, metadata={"example": True})

    class Meta:
        example = {
            "id": "DEFAULT",
            "name": "Default Client",
            "active": True,
        }


class OwnerSchema(ma.Schema):
    id = fields.String(required=True, metadata={"example": "DEFAULT"})
    client_id = fields.String(required=True, metadata={"example": "DEFAULT"})
    name = fields.String(required=True, metadata={"example": "Default Owner"})
    active = fields.Boolean(load_default=True, metadata={"example": True})

    class Meta:
        example = {
            "id": "DEFAULT",
            "client_id": "DEFAULT",
            "name": "Default Owner",
            "active": True,
        }


class SupplierSchema(ma.Schema):
    id = fields.String(required=True, metadata={"example": "ACME"})
    client_id = fields.String(required=True, metadata={"example": "DEFAULT"})
    name = fields.String(required=True, metadata={"example": "Acme Supplies Ltd"})
    active = fields.Boolean(load_default=True, metadata={"example": True})

    class Meta:
        example = {
            "id": "ACME",
            "client_id": "DEFAULT",
            "name": "Acme Supplies Ltd",
            "active": True,
        }

class TaskDetailSchema(ma.Schema):
    wave_assignment_id = fields.Int(dump_only=True, allow_none=True)
    id = fields.Int(dump_only=True, metadata={"example": 1001})
    task_header_id = fields.Int(dump_only=True, metadata={"example": 5001})
    sequence = fields.Int(metadata={"example": 1})
    status = fields.String(metadata={"example": "IN_PROGRESS"})
    product_id = fields.String(metadata={"example": "PROD-001"})
    planned_quantity = fields.Decimal(as_string=True, metadata={"example": "10"})
    actual_quantity = fields.Decimal(as_string=True, allow_none=True, metadata={"example": "0"})
    allocation_id = fields.Int(allow_none=True, metadata={"example": 2001})
    effective_from_location_id = fields.Method("get_effective_from_location_id", allow_none=True)
    effective_from_container_id = fields.Method("get_effective_from_container_id", allow_none=True)
    source_inventory_id = fields.Method("get_source_inventory_id", allow_none=True)
    source_owner_id = fields.Method("get_source_owner_id", allow_none=True)
    source_lot_id = fields.Method("get_source_lot_id", allow_none=True)
    source_lot_code = fields.Method("get_source_lot_code", allow_none=True)
    source_expiry_date = fields.Method("get_source_expiry_date", allow_none=True)
    source_attributes = fields.Method("get_source_attributes", allow_none=True)
    from_location_id = fields.String(allow_none=True, metadata={"example": "A-01-01"})
    to_location_id = fields.String(allow_none=True, metadata={"example": "PACK-01"})
    from_container_id = fields.String(allow_none=True, metadata={"example": "CONT-001"})
    to_container_id = fields.String(allow_none=True, metadata={"example": None})
    orderline_id = fields.String(allow_none=True, metadata={"example": "OL-999"})
    reallocated_from_task_detail_id = fields.Int(
        allow_none=True,
        metadata={"description": "Original SHORT detail that caused this replacement PICK work."},
    )
    effective_from_sort_sequence = fields.Method(
        "get_effective_from_sort_sequence",
        allow_none=True,
    )

    def _get_allocation_inventory(self, obj):
        allocation = getattr(obj, "allocation", None)
        if allocation is None:
            return None
        return getattr(allocation, "inventory", None)

    def _use_live_allocation_source(self, obj):
        status = str(getattr(obj, "status", "") or "").strip().upper().replace(" ", "_")
        return status not in {"COMPLETE", "CANCELLED", "SHORT"}

    def _get_live_source_inventory(self, obj):
        inventory = self._get_allocation_inventory(obj)
        if inventory is not None and self._use_live_allocation_source(obj):
            return inventory
        return None

    def get_effective_from_location_id(self, obj):
        inventory = self._get_live_source_inventory(obj)
        if inventory is not None:
            return inventory.location_id
        return getattr(obj, "from_location_id", None)

    def get_effective_from_container_id(self, obj):
        inventory = self._get_live_source_inventory(obj)
        if inventory is not None:
            return inventory.container_id
        return getattr(obj, "from_container_id", None)

    def get_effective_from_sort_sequence(self, obj):
        inventory = self._get_live_source_inventory(obj)
        location = getattr(inventory, "location", None) if inventory is not None else None
        if location is None:
            location = getattr(obj, "from_location", None)
        return getattr(location, "sort_sequence", None) if location is not None else None

    def get_source_inventory_id(self, obj):
        inventory = self._get_live_source_inventory(obj)
        return getattr(inventory, "id", None) if inventory is not None else None

    def get_source_owner_id(self, obj):
        inventory = self._get_live_source_inventory(obj)
        return getattr(inventory, "owner_id", None) if inventory is not None else None

    def get_source_lot_id(self, obj):
        inventory = self._get_live_source_inventory(obj)
        return getattr(inventory, "lot_id", None) if inventory is not None else None

    def get_source_lot_code(self, obj):
        inventory = self._get_live_source_inventory(obj)
        lot = getattr(inventory, "lot", None) if inventory is not None else None
        return getattr(lot, "lot_code", None)

    def get_source_expiry_date(self, obj):
        inventory = self._get_live_source_inventory(obj)
        expiry_date = getattr(inventory, "expiry_date", None) if inventory is not None else None
        return expiry_date.isoformat() if hasattr(expiry_date, "isoformat") else expiry_date

    def get_source_attributes(self, obj):
        inventory = self._get_live_source_inventory(obj)
        lot = getattr(inventory, "lot", None) if inventory is not None else None
        attributes = getattr(lot, "attributes", None) if lot is not None else None
        return dict(attributes) if isinstance(attributes, dict) else None

    @post_dump
    def normalize_decimal_fields(self, data, **kwargs):
        """Normalize Decimal fields to remove trailing zeros."""
        def format_decimal(value):
            if value is None:
                return value
            from decimal import Decimal
            dec = Decimal(str(value))
            if dec == dec.to_integral_value():
                return str(int(dec))
            return format(dec.normalize(), "f").rstrip("0").rstrip(".")

        # Normalize planned_quantity
        if "planned_quantity" in data and data["planned_quantity"] is not None:
            # Convert to Decimal, normalize, then back to string
            data["planned_quantity"] = format_decimal(data["planned_quantity"])
        
        # Normalize actual_quantity
        if "actual_quantity" in data and data["actual_quantity"] is not None:
            data["actual_quantity"] = format_decimal(data["actual_quantity"])
        
        return data

    class Meta:
        example = {
            "id": 1001,
            "task_header_id": 5001,
            "sequence": 1,
            "status": "IN_PROGRESS",
            "product_id": "PROD-001",
            "planned_quantity": "10",
            "actual_quantity": "0",
            "from_location_id": "A-01-01",
            "to_location_id": "PACK-01"
        }


class TaskCommandDetailSchema(TaskDetailSchema):
    from_location_id = fields.Method(
        "get_from_location_id",
        allow_none=True,
        metadata={"example": "A-01-01"},
    )
    from_container_id = fields.Method(
        "get_from_container_id",
        allow_none=True,
        metadata={"example": "CONT-001"},
    )

    def _use_live_allocation_source(self, obj):
        status = str(getattr(obj, "status", "") or "").strip().upper().replace(" ", "_")
        return status not in {"COMPLETE", "CANCELLED", "SHORT"}

    def get_from_location_id(self, obj):
        inventory = self._get_allocation_inventory(obj)
        if inventory is not None and self._use_live_allocation_source(obj):
            return inventory.location_id
        return getattr(obj, "from_location_id", None)

    def get_from_container_id(self, obj):
        inventory = self._get_allocation_inventory(obj)
        if inventory is not None and self._use_live_allocation_source(obj):
            return inventory.container_id
        return getattr(obj, "from_container_id", None)

class TaskHeaderSchema(ma.Schema):
    wave_id = fields.Int(allow_none=True)
    id = fields.Int(dump_only=True, metadata={"example": 5001})
    task_type = fields.String(metadata={"example": "PICK"})
    task_subtype = fields.String(allow_none=True, metadata={"example": "CONTAINER_PICK"})
    reference = fields.String(allow_none=True, metadata={"example": "ORD-123"})
    status = fields.String(metadata={"example": "IN_PROGRESS"})
    priority = fields.Int(metadata={"example": 10})
    creation_date = fields.DateTime(dump_only=True, allow_none=True)
    notes = fields.String(allow_none=True, metadata={"example": "Rush order"})
    container_id = fields.String(allow_none=True, metadata={"example": None})
    user_id = fields.Int(allow_none=True, metadata={"example": 1})
    equipment_id = fields.String(allow_none=True, metadata={"example": "TROLLEY-01"})
    assigned_at = fields.DateTime(dump_only=True, allow_none=True)
    completed_at = fields.DateTime(dump_only=True, allow_none=True)

    # Expansion
    details = fields.List(fields.Nested(TaskDetailSchema), dump_only=True)

    class Meta:
        example = {
            "id": 5001,
            "task_type": "PICK",
            "reference": "ORD-123",
            "status": "IN_PROGRESS",
            "priority": 10,
            "user_id": 1,
            "equipment_id": "TROLLEY-01"
        }

class TaskClaimSchema(ma.Schema):
    task_ids = fields.List(fields.Int(), required=True, validate=validate.Length(min=1))
    user_id = fields.Int()
    equipment_id = fields.String()
    container_id = fields.String()
    set_status = fields.String(load_default="IN_PROGRESS")

class TaskReleaseSchema(ma.Schema):
    task_ids = fields.List(fields.Int(), required=True, validate=validate.Length(min=1))
    status = fields.String(load_default="RELEASED")
    clear = fields.List(fields.String(), load_default=[])
    reason = fields.String()
    force = fields.Boolean(load_default=False)

class TaskStepCompleteSchema(ma.Schema):
    user_id = fields.Int(required=True, metadata={"description": "User completing the step."})
    actual_qty = fields.Decimal(required=True, as_string=True, metadata={"description": "Actual quantity completed."})
    expected_actual_quantity = fields.Decimal(
        required=False, as_string=True, validate=validate.Range(min=0),
        metadata={"description": "Previously completed quantity from the task detail. Defaults to zero for the first scan; send the refreshed value for each subsequent scan to prevent duplicate movements."},
    )
    from_location_id = fields.String(metadata={"description": "Optional scan validation for from location."})
    scanned_product_id = fields.String(metadata={"description": "Optional scan validation for product."})
    to_container_id = fields.String(metadata={"description": "Destination container for move-type tasks (optional for non-move)."})
    to_location_id = fields.String(metadata={"description": "Required for move-type tasks (PICK, REPLENISHMENT, MOVE)."})
    reason_code = fields.String(metadata={"description": "Optional reason for exceptions like short picks."})
    generate_cycle_count_on_shortage = fields.Boolean(
        load_default=False,
        metadata={
            "description": "When true and a pick is short, also raise a committing COUNT task for the shorted pick location. Catalog reasons must belong to SHORT_PICK; legacy SHORT text is also accepted."
        },
    )
    reallocate_short = fields.Boolean(
        load_default=False,
        metadata={
            "description": "When true and a pick is short, reallocate the full shortage and keep the new PICK work with the current picker."
        },
    )
    reallocate_short_area_id = fields.String(
        allow_none=True,
        metadata={
            "description": "Optional Area gate for inline short reallocation. The normal allocation policy is unchanged, but every selected location must belong to a zone mapped to this Area; blank applies no Area gate."
        },
    )
    accept_short_as_fulfilment = fields.Boolean(
        load_default=False,
        metadata={
            "description": "When true, reduce the orderline fulfilment target by the accepted pick shortage instead of requeueing it."
        },
    )

class TaskBatchCompleteSchema(TaskStepCompleteSchema):
    task_detail_ids = fields.List(fields.Int(), required=True, validate=validate.Length(min=1))

class TaskCreateContainerSchema(ma.Schema):
    id = fields.String(allow_none=True, metadata={"description": "Provided container/LPN identifier."})
    generate = fields.Boolean(load_default=False, metadata={"description": "Generate a container ID from a configured sequence."})
    sequence_code = fields.String(allow_none=True, metadata={"description": "Sequence code used when generate=true."})
    type_id = fields.String(allow_none=True, metadata={"description": "Optional container type for newly-created container rows."})
    planned_outbound_shipment_id = fields.String(
        allow_none=True,
        metadata={"description": "Optional explicit shipment plan copied from the order during clustering."},
    )

class TaskCreateDetailSchema(ma.Schema):
    wave_assignment_id = fields.Int(allow_none=True)
    sequence = fields.Int(allow_none=True, metadata={"description": "Optional sequence order; auto-assigned if omitted."})
    status = fields.String(load_default="PLANNED")
    product_id = fields.String(allow_none=True)
    planned_quantity = fields.Decimal(as_string=True, allow_none=True)
    actual_quantity = fields.Decimal(as_string=True, allow_none=True)
    allocation_id = fields.Int(allow_none=True, metadata={"description": "Optional allocation linkage for pick tasks."})
    from_location_id = fields.String(allow_none=True)
    to_location_id = fields.String(allow_none=True)
    from_container_id = fields.String(allow_none=True)
    to_container_id = fields.String(allow_none=True)
    orderline_id = fields.String(allow_none=True)

class TaskCreateHeaderSchema(ma.Schema):
    wave_id = fields.Int(allow_none=True)
    task_type = fields.String(required=True)
    task_subtype = fields.String(allow_none=True)
    reference = fields.String(allow_none=True)
    status = fields.String(load_default="PLANNED")
    priority = fields.Int(load_default=50)
    notes = fields.String(allow_none=True)
    container_id = fields.String(allow_none=True)
    container = fields.Nested(TaskCreateContainerSchema, allow_none=True)
    user_id = fields.Int(allow_none=True)
    equipment_id = fields.String(allow_none=True)
    details = fields.List(fields.Nested(TaskCreateDetailSchema), required=True, validate=validate.Length(min=1))

class ProductSchema(ma.Schema):
    active = fields.Boolean()
    id = fields.String(required=True, metadata={"example": "PROD-001"})
    client_id = fields.String(required=False, allow_none=True, metadata={"example": "DEFAULT"})
    description = fields.String(required=True, metadata={"example": "Blue Widget"})
    length = fields.Integer(validate=validate.Range(min=0), allow_none=True, metadata={"example": 10})
    width = fields.Integer(validate=validate.Range(min=0), allow_none=True, metadata={"example": 10})
    height = fields.Integer(validate=validate.Range(min=0), allow_none=True, metadata={"example": 10})
    cube = fields.Integer(dump_only=True, allow_none=True, metadata={"example": 1000})
    weight = fields.Integer(validate=validate.Range(min=0), allow_none=True, metadata={"example": 500})
    base_uom_code = fields.String(dump_default="EA", metadata={"example": "EA"})
    default_uom = fields.String(dump_default="EA", metadata={"example": "EA"})
    default_inbound_uom = fields.String(dump_default="EA", metadata={"example": "CASE"})
    default_pick_uom = fields.String(dump_default="EA", metadata={"example": "EA"})
    lot_tracked = fields.Boolean(load_default=False, metadata={"example": True})
    expiry_tracked = fields.Boolean(load_default=False, metadata={"example": True})
    receipt_tracked = fields.Boolean(load_default=False, metadata={"example": False})
    serial_capture = fields.String(
        validate=validate.OneOf(["NONE", "IN", "OUT", "IN_OUT", "FULL"]),
        metadata={
            "example": "NONE",
            "description": "When serials are scanned: NONE, IN (receipt), OUT (pack), IN_OUT "
                           "(receipt, pack, write-off and found stock) or FULL (every unit in stock).",
        },
    )
    minimum_life_on_receipt = fields.Integer(allow_none=True, metadata={"example": 21})
    attribute_group_id = fields.Integer(allow_none=True, metadata={"example": 1})
    traceability = fields.Method("get_traceability", dump_only=True)

    @post_dump
    def apply_optional_fields(self, data, **kwargs):
        if data.get("traceability") is None:
            data.pop("traceability", None)
        return data

    def get_traceability(self, obj):
        include_set = _parse_include(set())
        if "traceability" not in include_set:
            return None

        lot_tracked = bool(getattr(obj, "lot_tracked", False))
        traceability = {
            "lot_tracked": lot_tracked,
            "expiry_tracked": bool(getattr(obj, "expiry_tracked", False)),
            "receipt_tracked": bool(getattr(obj, "receipt_tracked", False)),
            "minimum_life_on_receipt": getattr(obj, "minimum_life_on_receipt", None),
            "lot_attributes": [],
        }

        if not lot_tracked:
            return traceability

        attribute_group = getattr(obj, "attribute_group", None)
        if attribute_group is None:
            return traceability

        group_attributes = list(getattr(attribute_group, "group_attributes", []) or [])
        group_attributes.sort(
            key=lambda row: (
                int(getattr(row, "display_order", 0) or 0),
                str(getattr(row, "attribute_id", "") or ""),
            )
        )

        for group_attribute in group_attributes:
            if not (bool(getattr(group_attribute, "capture_on_receipt", False)) or bool(getattr(group_attribute, "required_on_receipt", False))):
                continue

            attribute = getattr(group_attribute, "attribute", None)
            if attribute is None or getattr(attribute, "active", True) is False:
                continue

            traceability["lot_attributes"].append(
                {
                    "id": attribute.id,
                    "name": getattr(attribute, "name", None) or attribute.id,
                    "data_type": getattr(attribute, "data_type", "text") or "text",
                    "required_on_receipt": bool(getattr(group_attribute, "required_on_receipt", False)),
                    "capture_on_receipt": bool(getattr(group_attribute, "capture_on_receipt", False)),
                    "display_order": int(getattr(group_attribute, "display_order", 0) or 0),
                    "config": getattr(attribute, "config", None) or {},
                }
            )

        return traceability

    class Meta:
        example = {
            "id": "PROD-001",
            "client_id": "DEFAULT",
            "description": "Blue Widget",
            "length": 10,
            "width": 10,
            "height": 10,
            "cube": 1000,
            "weight": 500,
            "base_uom_code": "EA",
            "default_uom": "EA",
            "default_inbound_uom": "CASE",
            "default_pick_uom": "EA",
            "lot_tracked": True,
            "expiry_tracked": True,
            "receipt_tracked": False,
            "minimum_life_on_receipt": 21,
            "attribute_group_id": 1,
            "traceability": {
                "lot_tracked": True,
                "expiry_tracked": True,
                "receipt_tracked": False,
                "minimum_life_on_receipt": 21,
                "lot_attributes": [
                    {
                        "id": "supplier_batch",
                        "name": "Supplier Batch",
                        "data_type": "text",
                        "required_on_receipt": True,
                        "capture_on_receipt": True,
                        "display_order": 0,
                        "config": {},
                    }
                ],
            },
        }


class ProductCreateSchema(ProductSchema):
    uoms = fields.Dict(
        keys=fields.String(metadata={"example": "CASE"}),
        values=fields.Nested(ProductCreateUOMValueSchema),
        load_default=None,
        metadata={
            "example": {
                "EA": {"name": "Each", "conversion_factor": "1"},
                "CASE": {"name": "Case of 12", "conversion_factor": "12"},
            }
        },
    )

    class Meta(ProductSchema.Meta):
        example = {
            **ProductSchema.Meta.example,
            "uoms": {
                "EA": {"name": "Each", "conversion_factor": "1"},
                "CASE": {"name": "Case of 12", "conversion_factor": "12"},
            },
        }

class OrderlineSchema(ma.Schema):
    id = fields.String(dump_only=True, metadata={"example": "OL-001"})
    order_id = fields.String(dump_only=True, metadata={"example": "ORD-123"})
    orderid = fields.String(attribute="order_id", dump_only=True, metadata={"example": "ORD-123"})
    product_id = fields.String(dump_only=True, metadata={"example": "PROD-001"})
    owner_id = fields.String(metadata={"example": "DEFAULT"})
    product = fields.Nested(ProductSchema)
    ordered_quantity = fields.Integer(metadata={"example": 5})
    fulfilment_quantity = fields.Integer(metadata={"example": 4})
    is_shipped = fields.Boolean(allow_none=True)

    class Meta:
        example = {
            "id": "OL-001",
            "orderid": "ORD-123",
            "product_id": "PROD-001",
            "owner_id": "DEFAULT",
            "product": {"id": "PROD-001", "description": "Blue Widget"},
            "ordered_quantity": 5,
            "fulfilment_quantity": 4
        }

class OrderSchema(ma.Schema):
    alias = fields.String(allow_none=True)
    status = fields.String(dump_only=True)
    order_type = fields.String(allow_none=True)
    creation_date = fields.DateTime(dump_only=True)
    ship_by_date = fields.DateTime(allow_none=True)
    cancelled_at = fields.DateTime(allow_none=True, dump_only=True)
    id = fields.String(dump_only=True, metadata={"example": "ORD-123"})
    client_id = fields.String(metadata={"example": "DEFAULT"})
    carrier_service_id = fields.Integer(allow_none=True, metadata={"example": 1})
    customer = fields.String(metadata={"example": "Acme Corp"})
    order_date = fields.DateTime()
    shipping_address = fields.String(metadata={"example": "123 Industrial Way"})
    customer_reference = fields.String(allow_none=True)
    delivery_name = fields.String(allow_none=True)
    delivery_address_1 = fields.String(allow_none=True)
    delivery_address_2 = fields.String(allow_none=True)
    delivery_city = fields.String(allow_none=True)
    delivery_region = fields.String(allow_none=True)
    delivery_postcode = fields.String(allow_none=True)
    delivery_country = fields.String(allow_none=True)
    delivery_phone = fields.String(allow_none=True)
    delivery_email = fields.String(allow_none=True)
    delivery_instructions = fields.String(allow_none=True)
    held_at = fields.DateTime(allow_none=True, dump_only=True)
    held_by = fields.String(allow_none=True, dump_only=True)
    hold_reason = fields.String(allow_none=True, dump_only=True)
    cancel_reason = fields.String(allow_none=True, dump_only=True)
    planned_outbound_shipment_id = fields.String(allow_none=True, dump_only=True)
    shipment_assignment_source = fields.String(allow_none=True, dump_only=True)
    shipment_assigned_at = fields.DateTime(allow_none=True, dump_only=True)
    orderlines = fields.Nested(OrderlineSchema, many=True)

    class Meta:
        example = {
            "id": "ORD-123",
            "client_id": "DEFAULT",
            "carrier_service_id": 1,
            "customer": "Acme Corp",
            "order_date": "2023-10-27T10:00:00",
            "shipping_address": "123 Industrial Way",
            "orderlines": [{
                "product": {"id": "PROD-001"},
                "ordered_quantity": 5,
                "fulfilment_quantity": 5,
            }]
        }

class InventorySchema(InventoryTraceabilityMixin, ma.Schema):
    condition_code = fields.String()
    serial_number = fields.String(allow_none=True, dump_only=True, metadata={"example": None})
    id = fields.Integer(metadata={"example": 10001})
    product_id = fields.String(metadata={"example": "PROD-001"})
    owner_id = fields.String(metadata={"example": "DEFAULT"})
    location = fields.String(metadata={"example": "A-01-01"})
    quantity = fields.Integer(metadata={"example": 50})
    lot_id = fields.Integer(allow_none=True, metadata={"example": 501})
    lot_code = fields.Method("get_lot_code", dump_only=True)
    expiry_date = fields.Date(allow_none=True, metadata={"example": "2026-05-20"})
    attributes = fields.Method("get_attributes", dump_only=True, metadata={"example": {"batch": "B1"}})
    product = fields.Nested(ProductSchema)

    class Meta:
        example = {
            "id": 10001,
            "product_id": "PROD-001",
            "owner_id": "DEFAULT",
            "location": "A-01-01",
            "quantity": 50,
            "lot_id": 501,
            "lot_code": "LOT-APR-001",
            "expiry_date": "2026-05-20",
            "attributes": {"batch": "B1"},
        }

class AllocationSchema(ma.Schema):
    id = fields.Integer(metadata={"example": 20001})
    orderline_id = fields.String(metadata={"example": "OL-001"})
    inventory_id = fields.Integer(metadata={"example": 10001})
    quantity = fields.Integer(metadata={"example": 5})
    orderline = fields.Nested(OrderlineSchema)
    inventory_item = fields.Nested(InventorySchema)

    class Meta:
        example = {
            "id": 20001,
            "orderline_id": "OL-001",
            "inventory_id": 10001,
            "quantity": 5
        }

class InboundShipmentLineSchema(SQLAlchemyAutoSchema):
    owner_id = fields.String()
    product = fields.Nested(ProductSchema, dump_only=True)
    received_quantity = fields.Method("get_received_quantity", dump_only=True)
    remaining_quantity = fields.Method("get_remaining_quantity", dump_only=True)
    purchase_order_line_id = fields.Function(
        lambda obj: getattr(obj, "inbound_order_line_id", None),
        dump_only=True,
    )

    def get_received_quantity(self, obj):
        return sum(int(receipt.quantity or 0) for receipt in (getattr(obj, "receipts", None) or []))

    def get_remaining_quantity(self, obj):
        expected = int(getattr(obj, "expected_quantity", 0) or 0)
        return max(expected - self.get_received_quantity(obj), 0)

    class Meta:
        model = InboundShipmentLine
        include_fk = True
        load_instance = True
        example = {
            "id": 1,
            "shipment_id": 101,
            "product_id": "PROD-001",
            "quantity": 100,
            "status": "OPEN"
        }

class InboundShipmentSchema(SQLAlchemyAutoSchema):
    client_id = fields.String()
    receiving_slot_id = fields.String(allow_none=True)

    class Meta:
        model = InboundShipments
        load_instance = True
        example = {
            "id": 101,
            "client_id": "DEFAULT",
            "reference": "ASN-2023-001",
            "supplier_id": "SUPP-A",
            "status": "OPEN",
            "planned_start_at": "2026-05-12T08:00:00+00:00",
            "planned_end_at": "2026-05-12T09:00:00+00:00",
            "receiving_slot_id": "DOOR-01",
            "indicative_quantity": 18,
            "lines": [
                {"product_id": "PROD-001", "quantity": 100}
            ]
        }
    lines = fields.Nested(InboundShipmentLineSchema, many=True)
    receiving_slot = fields.Nested(lambda: ReceivingSlotSchema(), allow_none=True, dump_only=True)

class ReceivingSlotSchema(SQLAlchemyAutoSchema):
    class Meta:
        model = ReceivingSlots
        load_instance = True
        example = {
            "id": "DOOR-01",
            "name": "Door 01",
            "active": True,
            "sort_order": 10,
        }

class ReceiptSchema(SQLAlchemyAutoSchema):
    # Auto schemas leave out foreign keys, so the ones integrations need are listed.
    owner_id = fields.String()
    product_id = fields.String()
    purchase_order_line_id = fields.Function(
        lambda obj: getattr(obj, "inbound_order_line_id", None),
        dump_only=True,
    )

    class Meta:
        model = Receipts
        load_instance = True
        example = {
            "id": "REC-001",
            "owner_id": "DEFAULT",
            "shipment_id": 101,
            "product_id": "PROD-001",
            "quantity": 100,
            "location_id": "RECEIVING-01",
            "received_date": "2023-10-27T10:00:00"
        }

class OutboundShipmentPaginationParameters(PaginationParameters):
    page_number = fields.Int(load_default=1, data_key="page[number]", validate=validate.Range(min=1))
    page_size = fields.Int(load_default=50, data_key="page[size]", validate=validate.Range(min=1, max=500))
    status = fields.String(data_key="filter[status]")
    reference = fields.String(data_key="filter[reference]")
    container_id = fields.String(data_key="filter[container_id]")
    order_id = fields.String(data_key="filter[order_id]")
    owner_id = fields.String(data_key="filter[owner_id]")
    tracking_reference = fields.String(data_key="filter[tracking_reference]")
    journey_id = fields.String(data_key="filter[journey_id]")
    consignment_reference = fields.String(data_key="filter[consignment_reference]")
    shipped_from = fields.DateTime(data_key="filter[shipped_from]")
    shipped_to = fields.DateTime(data_key="filter[shipped_to]")
    include = fields.String()


class OutboundShipmentLineSchema(ma.Schema):
    id = fields.String(metadata={"example": "6b3258ef-cf98-44fe-8272-e2c98f1028d8"})
    outbound_shipment_id = fields.String(metadata={"example": "SHP-UUID"})
    allocation_id = fields.Int(
        metadata={
            "example": 20001,
            "description": "Snapshot of the allocation id used when the shipment line was created.",
        }
    )
    orderline_id = fields.String(metadata={"example": "OL-001"})
    quantity = fields.Int(metadata={"example": 5})
    status = fields.String(metadata={"example": "OPEN"})
    created_at = fields.DateTime(allow_none=True)
    shipped_at = fields.DateTime(allow_none=True)
    source_inventory_id_snapshot = fields.Int(allow_none=True, metadata={"example": 10001})
    source_location_id_snapshot = fields.String(allow_none=True, metadata={"example": "A-01-01"})
    source_container_id_snapshot = fields.String(allow_none=True, metadata={"example": "PALLET-001"})
    root_container_id_snapshot = fields.String(allow_none=True, metadata={"example": "PALLET-001"})
    order_id_snapshot = fields.String(allow_none=True, metadata={"example": "ORD-001"})
    product_id_snapshot = fields.String(allow_none=True, metadata={"example": "PROD-001"})
    receipt_id_snapshot = fields.String(allow_none=True, metadata={"example": "REC-001"})
    lot_id_snapshot = fields.Int(allow_none=True, metadata={"example": 501})
    lot_code_snapshot = fields.String(allow_none=True, metadata={"example": "LOT-APR-001"})
    expiry_date_snapshot = fields.Date(allow_none=True, metadata={"example": "2026-05-20"})
    serial_number_snapshot = fields.String(
        allow_none=True, metadata={"example": "SN0001", "description": "Serial shipped, as scanned."},
    )
    attributes_snapshot = fields.Dict(allow_none=True, metadata={"example": {"batch": "B1"}})
    owner_id_snapshot = fields.String(metadata={"example": "DEFAULT"})

    class Meta:
        example = {
            "id": "6b3258ef-cf98-44fe-8272-e2c98f1028d8",
            "outbound_shipment_id": "7c6fc3a0-0867-4ae8-93ae-f876db687c7e",
            "allocation_id": 20001,
            "orderline_id": "OL-001",
            "quantity": 5,
            "status": "OPEN",
            "source_inventory_id_snapshot": 10001,
            "source_location_id_snapshot": "A-01-01",
            "source_container_id_snapshot": "PALLET-001",
            "root_container_id_snapshot": "PALLET-001",
            "order_id_snapshot": "ORD-001",
            "product_id_snapshot": "PROD-001",
            "receipt_id_snapshot": "REC-001",
            "lot_id_snapshot": 501,
            "lot_code_snapshot": "LOT-APR-001",
            "expiry_date_snapshot": "2026-05-20",
            "owner_id_snapshot": "DEFAULT",
        }


class OutboundShipmentSchema(ma.Schema):
    id = fields.String(metadata={"example": "7c6fc3a0-0867-4ae8-93ae-f876db687c7e"})
    reference = fields.String(metadata={"example": "SHIP-1001"})
    type = fields.String(allow_none=True, metadata={"example": "ORDER"})
    status = fields.String(metadata={"example": "OPEN"})
    carrier = fields.String(allow_none=True, metadata={"example": "DHL"})
    service_level = fields.String(allow_none=True, metadata={"example": "NEXT_DAY"})
    tracking_reference = fields.String(allow_none=True, metadata={"example": "TRACK-123"})
    notes = fields.String(allow_none=True, metadata={"example": "Dispatch with paperwork"})
    journey_id = fields.String(allow_none=True)
    consignment_reference = fields.String(allow_none=True)
    delivery_sequence = fields.Integer(allow_none=True)
    consignee_name = fields.String(allow_none=True)
    delivery_address = fields.String(allow_none=True)
    delivery_window_start = fields.DateTime(allow_none=True)
    delivery_window_end = fields.DateTime(allow_none=True)
    planned_at = fields.DateTime(allow_none=True, dump_only=True)
    released_at = fields.DateTime(allow_none=True, dump_only=True)
    version = fields.Integer(dump_only=True)
    created_at = fields.DateTime(allow_none=True)
    updated_at = fields.DateTime(allow_none=True)
    shipped_at = fields.DateTime(allow_none=True)
    lines = fields.List(fields.Nested(OutboundShipmentLineSchema), dump_only=True)

    class Meta:
        example = {
            "id": "7c6fc3a0-0867-4ae8-93ae-f876db687c7e",
            "reference": "SHIP-1001",
            "type": "ORDER",
            "status": "OPEN",
            "carrier": "DHL",
            "service_level": "NEXT_DAY",
            "tracking_reference": "TRACK-123",
        }


class OutboundShipmentCreateSchema(ma.Schema):
    reference = fields.String(required=True, validate=validate.Length(min=1, max=255))
    type = fields.String(allow_none=True)
    carrier = fields.String(allow_none=True)
    service_level = fields.String(allow_none=True)
    tracking_reference = fields.String(allow_none=True)
    notes = fields.String(allow_none=True)
    journey_id = fields.String(allow_none=True)
    consignment_reference = fields.String(allow_none=True)
    delivery_sequence = fields.Integer(allow_none=True, validate=validate.Range(min=1))
    consignee_name = fields.String(allow_none=True)
    delivery_address = fields.String(allow_none=True)
    delivery_window_start = fields.DateTime(allow_none=True)
    delivery_window_end = fields.DateTime(allow_none=True)


class OutboundShipmentUpdateSchema(ma.Schema):
    reference = fields.String(validate=validate.Length(min=1, max=255))
    type = fields.String(allow_none=True)
    status = fields.String(validate=validate.OneOf(["OPEN", "CANCELLED"]))
    carrier = fields.String(allow_none=True)
    service_level = fields.String(allow_none=True)
    tracking_reference = fields.String(allow_none=True)
    notes = fields.String(allow_none=True)
    journey_id = fields.String(allow_none=True)
    consignment_reference = fields.String(allow_none=True)
    delivery_sequence = fields.Integer(allow_none=True, validate=validate.Range(min=1))
    consignee_name = fields.String(allow_none=True)
    delivery_address = fields.String(allow_none=True)
    delivery_window_start = fields.DateTime(allow_none=True)
    delivery_window_end = fields.DateTime(allow_none=True)
    expected_version = fields.Integer(load_only=True, validate=validate.Range(min=1))


class OutboundShipmentAssignmentSchema(ma.Schema):
    action = fields.String(required=True, validate=validate.OneOf(["ASSIGN", "UNASSIGN"]))
    order_ids = fields.List(fields.String(), load_default=[])
    container_ids = fields.List(fields.String(), load_default=[])
    source = fields.String(allow_none=True)
    allow_reassignment = fields.Boolean(load_default=False)
    expected_version = fields.Integer(load_only=True, validate=validate.Range(min=1))


class OutboundShipmentAddLinesSchema(ma.Schema):
    container_ids = fields.List(
        fields.String(validate=validate.Length(min=1, max=255)),
        required=True,
        validate=validate.Length(min=1),
    )
    strict = fields.Boolean(load_default=True)


class OutboundShipmentShipSchema(ma.Schema):
    tracking_reference = fields.String(allow_none=True)
    shipped_at = fields.DateTime(allow_none=True)


class JourneyPaginationParameters(PaginationParameters):
    page_number = fields.Int(load_default=1, data_key="page[number]", validate=validate.Range(min=1))
    page_size = fields.Int(load_default=50, data_key="page[size]", validate=validate.Range(min=1, max=500))
    status = fields.String(data_key="filter[status]")
    reference = fields.String(data_key="filter[reference]")
    dock_location_id = fields.String(data_key="filter[dock_location_id]")
    planned_from = fields.DateTime(data_key="filter[planned_from]")
    planned_to = fields.DateTime(data_key="filter[planned_to]")
    sort = fields.String(load_default="planned_departure")


class JourneySchema(ma.Schema):
    id = fields.String()
    reference = fields.String()
    status = fields.String()
    planned_departure = fields.DateTime(allow_none=True)
    carrier = fields.String(allow_none=True)
    vehicle_reference = fields.String(allow_none=True)
    trailer_reference = fields.String(allow_none=True)
    dock_location_id = fields.String(allow_none=True)
    dock_assignment_status = fields.String()
    dock_assignment_source = fields.String(allow_none=True)
    dock_assigned_at = fields.DateTime(allow_none=True)
    version = fields.Integer()
    created_at = fields.DateTime(allow_none=True)
    updated_at = fields.DateTime(allow_none=True)
    released_at = fields.DateTime(allow_none=True)
    loading_started_at = fields.DateTime(allow_none=True)
    loaded_at = fields.DateTime(allow_none=True)
    dispatched_at = fields.DateTime(allow_none=True)
    cancelled_at = fields.DateTime(allow_none=True)
    shipment_count = fields.Integer(dump_only=True)
    planned_container_count = fields.Integer(dump_only=True)
    loaded_container_count = fields.Integer(dump_only=True)
    missing_container_count = fields.Integer(dump_only=True)
    next_delivery_sequence = fields.Integer(allow_none=True, dump_only=True)
    shipments = fields.List(fields.Raw(), dump_only=True)
    transition = fields.String(dump_only=True)
    left_off_container_ids = fields.List(fields.String(), dump_only=True)


class JourneyCreateSchema(ma.Schema):
    reference = fields.String(required=True, validate=validate.Length(min=1, max=255))
    planned_departure = fields.DateTime(allow_none=True)
    carrier = fields.String(allow_none=True)
    vehicle_reference = fields.String(allow_none=True)
    trailer_reference = fields.String(allow_none=True)
    dock_location_id = fields.String(allow_none=True)
    dock_assignment_status = fields.String(
        allow_none=True,
        validate=validate.OneOf(["UNASSIGNED", "PROVISIONAL", "CONFIRMED"]),
    )
    dock_assignment_source = fields.String(allow_none=True)


class JourneyUpdateSchema(ma.Schema):
    reference = fields.String(validate=validate.Length(min=1, max=255))
    planned_departure = fields.DateTime(allow_none=True)
    carrier = fields.String(allow_none=True)
    vehicle_reference = fields.String(allow_none=True)
    trailer_reference = fields.String(allow_none=True)
    dock_location_id = fields.String(allow_none=True)
    dock_assignment_status = fields.String(
        validate=validate.OneOf(["UNASSIGNED", "PROVISIONAL", "CONFIRMED"]),
    )
    dock_assignment_source = fields.String(allow_none=True)
    expected_version = fields.Integer(load_only=True, validate=validate.Range(min=1))


class JourneyTransitionSchema(ma.Schema):
    action = fields.String(
        required=True,
        validate=validate.OneOf(
            ["RELEASE", "START_LOADING", "CLOSE_LOADING", "REOPEN_LOADING", "DISPATCH", "CANCEL"]
        ),
    )
    allow_left_offs = fields.Boolean(load_default=False)
    expected_version = fields.Integer(allow_none=True, validate=validate.Range(min=1))


class JourneyContainerMovementSchema(ma.Schema):
    action = fields.String(required=True, validate=validate.OneOf(["LOAD", "UNLOAD"]))
    container_id = fields.String(required=True, validate=validate.Length(min=1, max=255))
    to_location_id = fields.String(allow_none=True)
    reason_code = fields.String(allow_none=True)
    allow_sequence_override = fields.Boolean(load_default=False)
    strict_selection = fields.Boolean(load_default=False)
    source = fields.String(allow_none=True)

def wrap_schema_data(schema_cls):
    """Factory to create a DataEnvelopeSchema for a specific schema class."""
    name = f"{schema_cls.__name__}Envelope"
    return type(name, (ma.Schema,), {
        "data": fields.Nested(schema_cls)
    })

def wrap_schema_list(schema_cls):
    """Factory to create a ListEnvelopeSchema for a specific schema class."""
    name = f"{schema_cls.__name__}ListEnvelope"
    return type(name, (ma.Schema,), {
        "data": fields.List(fields.Nested(schema_cls)),
        "meta": fields.Dict()
    })

class InventoryInContainerSchema(InventoryTraceabilityMixin, ma.Schema):
    condition_code = fields.String()
    serial_number = fields.String(allow_none=True, dump_only=True, metadata={"example": None})
    id = fields.Integer(metadata={"example": 10001})
    product_id = fields.String(metadata={"example": "PROD-001"})
    owner_id = fields.String(metadata={"example": "DEFAULT"})
    location_id = fields.String(metadata={"example": "A-01-01"})
    container_id = fields.String(allow_none=True, metadata={"example": "CONT-001"})
    receipt_id = fields.String(allow_none=True, metadata={"example": "REC-001"})
    lot_id = fields.Integer(allow_none=True, metadata={"example": 501})
    lot_code = fields.Method("get_lot_code", dump_only=True)
    expiry_date = fields.Date(allow_none=True, metadata={"example": "2026-05-20"})
    quantity = fields.Integer(metadata={"example": 10})
    attributes = fields.Method("get_attributes", dump_only=True, metadata={"example": {"batch": "B1"}})
    last_moved = fields.DateTime(allow_none=True)
    creation_date = fields.DateTime(allow_none=True)

    class Meta:
        example = {
            "id": 10001,
            "product_id": "PROD-001",
            "owner_id": "DEFAULT",
            "location_id": "A-01-01",
            "container_id": "CONT-001",
            "lot_id": 501,
            "lot_code": "LOT-APR-001",
            "expiry_date": "2026-05-20",
            "quantity": 10,
        }

class AllocationBriefSchema(ma.Schema):
    """Lightweight allocation schema for embedding in inventory rows."""
    id = fields.Integer(metadata={"example": 20001})
    orderline_id = fields.String(metadata={"example": "OL-001"})
    order_id = fields.Method("get_order_id", dump_only=True, metadata={"example": "ORD-001"})
    product_id = fields.Method("get_product_id", dump_only=True, metadata={"example": "PROD-001"})
    quantity = fields.Integer(metadata={"example": 5})
    status = fields.String(metadata={"example": "ALLOCATED"})
    orderline = fields.Nested(OrderlineSchema, dump_only=True)

    def get_order_id(self, obj):
        orderline = getattr(obj, "orderline", None)
        return getattr(orderline, "order_id", None)

    def get_product_id(self, obj):
        orderline = getattr(obj, "orderline", None)
        return getattr(orderline, "product_id", None)

class InventoryRowSchema(InventoryTraceabilityMixin, ma.Schema):
    id = fields.Integer(metadata={"example": 10001})
    product_id = fields.String(metadata={"example": "PROD-001"})
    owner_id = fields.String(metadata={"example": "DEFAULT"})
    location_id = fields.String(metadata={"example": "A-01-01"})
    container_id = fields.String(allow_none=True, metadata={"example": "CONT-001"})
    receipt_id = fields.String(allow_none=True, metadata={"example": "REC-001"})
    lot_id = fields.Integer(allow_none=True, metadata={"example": 501})
    lot_code = fields.Method("get_lot_code", dump_only=True)
    expiry_date = fields.Date(allow_none=True, metadata={"example": "2026-05-20"})
    condition_code = fields.String()
    serial_number = fields.String(
        allow_none=True, dump_only=True,
        metadata={"example": None, "description": "Serial on a quantity-1 line, as scanned."},
    )
    quantity = fields.Integer(metadata={"example": 50})
    allocated_quantity = fields.Integer(dump_only=True, metadata={"example": 10})
    held_quantity = fields.Integer(dump_only=True, metadata={
        "example": 0,
        "description": "Units held after a short pick, pending a count: still in the location, not allocatable.",
    })
    unallocated_quantity = fields.Integer(dump_only=True, metadata={"example": 40})
    attributes = fields.Method("get_attributes", dump_only=True, metadata={"example": {"batch": "B1"}})
    last_moved = fields.DateTime(allow_none=True)
    creation_date = fields.DateTime(allow_none=True)
    product = fields.Nested(ProductSchema, dump_only=True)
    location = fields.Nested(LocationSchema, dump_only=True)
    container = fields.Nested(ContainerSchema, dump_only=True)
    receipt = fields.Nested(ReceiptSchema, dump_only=True)
    allocations = fields.Nested(AllocationBriefSchema, many=True, dump_only=True)

    class Meta:
        example = {
            "id": 10001,
            "product_id": "PROD-001",
            "owner_id": "DEFAULT",
            "location_id": "A-01-01",
            "lot_id": 501,
            "lot_code": "LOT-APR-001",
            "expiry_date": "2026-05-20",
            "quantity": 50,
            "allocated_quantity": 10,
            "unallocated_quantity": 40,
        }


class InventoryLotSchema(SQLAlchemyAutoSchema):
    class Meta:
        model = InventoryLots
        include_fk = True
        load_instance = True
        example = {
            "id": 501,
            "owner_id": "DEFAULT",
            "product_id": "PROD-001",
            "lot_code": "LOT-APR-001",
            "attributes": {"supplier_batch": "SUP-7781"},
        }

# ==================== Sequence Schemas ====================

class SequencePaginationParameters(ma.Schema):
    page_number = fields.Int(load_default=1, data_key="page[number]", validate=validate.Range(min=1))
    page_size = fields.Int(load_default=50, data_key="page[size]", validate=validate.Range(min=1, max=500))
    active = fields.Boolean(data_key="filter[active]")
    q = fields.String(data_key="filter[q]")  # search query
    sort = fields.String()

class SequenceSchema(ma.Schema):
    id = fields.Int(dump_only=True, metadata={"example": 1})
    code = fields.String(required=True, validate=validate.Length(min=1, max=100),
                        metadata={"example": "PackageNumbers"})
    db_schema = fields.String(load_default="engine", metadata={"example": "engine"})
    db_sequence_name = fields.String(dump_only=True, metadata={"example": "seq_packagenumbers"})
    description = fields.String(allow_none=True, metadata={"example": "Carton/package IDs"})
    is_active = fields.Boolean(load_default=True, metadata={"example": True})

    # Sequence parameters
    start_value = fields.Int(required=True, validate=validate.Range(min=1),
                            metadata={"example": 1})
    increment_by = fields.Int(load_default=1, validate=validate.Range(min=-2147483647, max=2147483647),
                             metadata={"example": 1})
    min_value = fields.Int(allow_none=True, metadata={"example": 1})
    max_value = fields.Int(allow_none=True, metadata={"example": None})
    cycle = fields.Boolean(load_default=False, metadata={"example": False})

    # Formatting fields
    prefix = fields.String(load_default="", metadata={"example": "PKG-"})
    suffix = fields.String(load_default="", metadata={"example": ""})
    pad_width = fields.Int(load_default=0, validate=validate.Range(min=0),
                          metadata={"example": 8})
    pad_char = fields.String(load_default="0", validate=validate.Length(equal=1),
                            metadata={"example": "0"})

    # Audit
    created_at = fields.String(dump_only=True)
    updated_at = fields.String(dump_only=True)

    class Meta:
        example = {
            "code": "PackageNumbers",
            "description": "Carton/package IDs",
            "start_value": 1,
            "increment_by": 1,
            "min_value": 1,
            "prefix": "PKG-",
            "pad_width": 8
        }

class SequenceStateSchema(ma.Schema):
    """Schema for sequence runtime state (includes current value)"""
    code = fields.String(metadata={"example": "PackageNumbers"})
    db_schema = fields.String(metadata={"example": "engine"})
    db_sequence_name = fields.String(metadata={"example": "seq_packagenumbers"})
    is_active = fields.Boolean(metadata={"example": True})
    start_value = fields.Int(metadata={"example": 1})
    increment_by = fields.Int(metadata={"example": 1})
    min_value = fields.Int(allow_none=True, metadata={"example": 1})
    max_value = fields.Int(allow_none=True, metadata={"example": None})
    cycle = fields.Boolean(metadata={"example": False})
    prefix = fields.String(metadata={"example": "PKG-"})
    suffix = fields.String(metadata={"example": ""})
    pad_width = fields.Int(metadata={"example": 8})
    pad_char = fields.String(metadata={"example": "0"})
    last_value = fields.Int(allow_none=True, metadata={"example": 1042})
    is_called = fields.Boolean(metadata={"example": True})

class SequenceNextRequestSchema(ma.Schema):
    count = fields.Int(load_default=1, validate=validate.Range(min=1, max=1000),
                      metadata={"example": 3})
    format = fields.Boolean(load_default=False, metadata={"example": True})

class SequenceNextResponseSchema(ma.Schema):
    code = fields.String(metadata={"example": "PackageNumbers"})
    count = fields.Int(metadata={"example": 3})
    values = fields.List(fields.Int(), metadata={"example": [1043, 1044, 1045]})
    formatted = fields.List(fields.String(), allow_none=True,
                           metadata={"example": ["PKG-00001043", "PKG-00001044", "PKG-00001045"]})

class SequenceSetValueSchema(ma.Schema):
    value = fields.Int(required=True, validate=validate.Range(min=1),
                      metadata={"example": 5000})
    is_called = fields.Boolean(load_default=True, metadata={"example": True})

class SequenceRestartSchema(ma.Schema):
    start_value = fields.Int(required=True, validate=validate.Range(min=1),
                            metadata={"example": 1})

class SequenceUpdateSchema(ma.Schema):
    """Schema for updating sequence config (subset of fields allowed)"""
    description = fields.String(allow_none=True)
    is_active = fields.Boolean()
    increment_by = fields.Int(validate=validate.Range(min=-2147483647, max=2147483647))
    min_value = fields.Int(allow_none=True)
    max_value = fields.Int(allow_none=True)
    cycle = fields.Boolean()
    prefix = fields.String()
    suffix = fields.String()
    pad_width = fields.Int(validate=validate.Range(min=0))
    pad_char = fields.String(validate=validate.Length(equal=1))


class PrinterPaginationParameters(ma.Schema):
    page_number = fields.Int(load_default=1, data_key="page[number]", validate=validate.Range(min=1))
    page_size = fields.Int(load_default=50, data_key="page[size]", validate=validate.Range(min=1, max=500))
    active = fields.Boolean(data_key="filter[active]", missing=True)
    kind = fields.String(data_key="filter[kind]", validate=validate.OneOf(["label", "document"]))
    q = fields.String(data_key="filter[q]")
    sort = fields.String()


class PrintablePaginationParameters(ma.Schema):
    page_number = fields.Int(load_default=1, data_key="page[number]", validate=validate.Range(min=1))
    page_size = fields.Int(load_default=50, data_key="page[size]", validate=validate.Range(min=1, max=500))
    active = fields.Boolean(data_key="filter[active]", missing=True)
    printable_type = fields.String(
        data_key="filter[type]",
        validate=validate.OneOf(["label", "report"]),
    )
    q = fields.String(data_key="filter[q]")
    sort = fields.String()


class PrinterSummarySchema(ma.Schema):
    id = fields.Int(metadata={"example": 1})
    code = fields.String(metadata={"example": "LABEL01"})
    name = fields.String(metadata={"example": "Packing Bench Zebra"})
    description = fields.String(allow_none=True, metadata={"example": "Main label printer"})
    kind = fields.String(metadata={"example": "label"})
    connection_type = fields.String(metadata={"example": "network"})
    driver = fields.String(metadata={"example": "zpl"})
    dpi = fields.Int(allow_none=True, metadata={"example": 203})
    media_width_mm = fields.Float(allow_none=True, metadata={"example": 100.0})
    media_height_mm = fields.Float(allow_none=True, metadata={"example": 150.0})
    is_active = fields.Boolean(metadata={"example": True})


class PrintableParameterSchema(ma.Schema):
    type = fields.String(allow_none=True, metadata={"example": "string"})
    description = fields.String(allow_none=True, metadata={"example": "Carton identifier"})
    default = fields.Raw(allow_none=True, metadata={"example": None})


class PrintableLabelMediaSchema(ma.Schema):
    width_mm = fields.Float(allow_none=True, metadata={"example": 100.0})
    height_mm = fields.Float(allow_none=True, metadata={"example": 150.0})
    dpmm = fields.Int(allow_none=True, metadata={"example": 8})
    orientation = fields.String(allow_none=True, metadata={"example": "portrait"})


class PrintableLabelPrintingSchema(ma.Schema):
    printer_code = fields.String(allow_none=True, metadata={"example": "LABEL01"})
    copies = fields.Int(allow_none=True, metadata={"example": 1})


class PrintableLabelMetadataSchema(ma.Schema):
    media = fields.Nested(PrintableLabelMediaSchema, allow_none=True)
    printing = fields.Nested(PrintableLabelPrintingSchema, allow_none=True)


class PrintableReportMetadataSchema(ma.Schema):
    has_template_html = fields.Boolean(metadata={"example": True})


class PrintablePageSchema(ma.Schema):
    page_name = fields.String(metadata={"example": "carton_label"})
    page_alias = fields.String(allow_none=True, metadata={"example": "Carton Label"})
    type = fields.String(metadata={"example": "label"})
    title = fields.String(metadata={"example": "Carton Label"})
    parameters = fields.Dict(
        keys=fields.String(),
        values=fields.Nested(PrintableParameterSchema),
        metadata={
            "example": {
                "carton_id": {
                    "type": "string",
                    "description": "Carton identifier",
                    "default": None,
                }
            }
        },
    )
    label = fields.Nested(PrintableLabelMetadataSchema, allow_none=True)
    report = fields.Nested(PrintableReportMetadataSchema, allow_none=True)


class PrintPageRequestSchema(ma.Schema):
    params = fields.Dict(keys=fields.String(), values=fields.Raw(), load_default=dict)
    printer_id = WholeQuantity(allow_none=True, load_default=None)
    printer_code = fields.String(allow_none=True, load_default=None)
    copies = WholeQuantity(load_default=1, validate=validate.Range(min=1))
    priority = WholeQuantity(load_default=0)

    @validates_schema
    def validate_printer_selector(self, data, **kwargs):
        has_printer_id = data.get("printer_id") is not None
        has_printer_code = bool((data.get("printer_code") or "").strip())
        if has_printer_id == has_printer_code:
            raise ValidationError(
                "Exactly one of printer_id or printer_code is required",
                field_name="printer_id",
            )


class DocumentDateTime(fields.DateTime):
    """Accept date controls as midnight UTC and optional cleared form values."""
    def _deserialize(self, value, attr, data, **kwargs):
        import re
        if value == '' and self.allow_none:
            return None
        if isinstance(value, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            value += 'T00:00:00+00:00'
        return super()._deserialize(value, attr, data, **kwargs)


class PositiveWholeNumber(fields.Integer):
    """Accept HTML numeric strings without truncating fractional quantities."""
    def _deserialize(self, value, attr, data, **kwargs):
        from decimal import Decimal, InvalidOperation
        try:
            number = Decimal(str(value))
            if isinstance(value, bool) or not number.is_finite() or number != number.to_integral_value():
                raise ValueError()
        except (InvalidOperation, ValueError):
            raise ma.ValidationError('Must be a whole number.')
        return super()._deserialize(value, attr, data, **kwargs)


class OrderLineWriteSchema(ma.Schema):
    """Demand entry only: allocated, picked and shipped quantities are engine owned."""
    id = fields.String(validate=validate.Length(min=1, max=255))
    alias = fields.String(allow_none=True)
    product_id = fields.String(required=True, validate=validate.Length(min=1))
    owner_id = fields.String(allow_none=True)
    ordered_quantity = PositiveWholeNumber(required=True, validate=validate.Range(min=1))


class OrderReasonSchema(ma.Schema):
    reason = fields.String(allow_none=True, validate=validate.Length(max=500))


class OrderWriteSchema(ma.Schema):
    id = fields.String(required=True, validate=validate.Length(min=1, max=255))
    alias = fields.String(allow_none=True)
    client_id = fields.String(allow_none=True)
    carrier_service_id = fields.Integer(allow_none=True, validate=validate.Range(min=1))
    customer = fields.String(allow_none=True)
    shipping_address = fields.String(allow_none=True)
    customer_reference = fields.String(allow_none=True, validate=validate.Length(max=200))
    delivery_name = fields.String(allow_none=True, validate=validate.Length(max=200))
    delivery_address_1 = fields.String(allow_none=True, validate=validate.Length(max=200))
    delivery_address_2 = fields.String(allow_none=True, validate=validate.Length(max=200))
    delivery_city = fields.String(allow_none=True, validate=validate.Length(max=200))
    delivery_region = fields.String(allow_none=True, validate=validate.Length(max=200))
    delivery_postcode = fields.String(allow_none=True, validate=validate.Length(max=200))
    delivery_country = fields.String(allow_none=True, validate=validate.Length(max=200))
    delivery_phone = fields.String(allow_none=True, validate=validate.Length(max=200))
    delivery_email = fields.String(allow_none=True, validate=validate.Length(max=200))
    delivery_instructions = fields.String(allow_none=True, validate=validate.Length(max=1000))
    order_type = fields.String(allow_none=True)
    ship_by_date = DocumentDateTime(allow_none=True)
    lines = fields.List(fields.Nested(OrderLineWriteSchema), validate=validate.Length(max=500))
    expected_status = fields.String(load_only=True)
