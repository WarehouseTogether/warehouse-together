"""What can be imported.

Each record type names its columns and saves through the same functions as the
screens and the API, so an import can never do what the rest of the system
would refuse. Kinds, choices and most checks come from the API's own schema.

To add one: subclass ``RecordType`` and list it in ``RECORD_TYPES``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field as dataclass_field
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Mapping, Optional, Tuple

import marshmallow as ma

from Web.database import db

LINE = "line."
YES_NO = {"yes": True, "y": True, "true": True, "1": True, "no": False, "n": False, "false": False, "0": False}
MONTHS = {name: index for index, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), start=1)}


@dataclass(frozen=True)
class Field:
    name: str
    label: str
    kind: str = "text"  # text, whole, number, yes_no, date
    required: bool = False
    choices: Tuple[str, ...] = ()
    help: str = ""
    also: Tuple[str, ...] = dataclass_field(default=())  # other headings recognised as this column

    @property
    def is_line(self) -> bool:
        return self.name.startswith(LINE)


def heading_key(text: Any) -> str:
    """Headings match whatever their case, spacing and punctuation."""
    return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())


def read_date(text: str, order: str) -> str:
    """ISO text for a date written the way ``order`` (DMY, MDY or YMD) says."""
    value = text.strip()
    match = re.match(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(.*)$", value)
    if match:
        year, month, day, rest = match.groups()
    else:
        match = re.match(r"^(\d{1,2})[-/. ]([A-Za-z]{3,9}|\d{1,2})[-/. ,]+(\d{4}|\d{2})(.*)$", value)
        if not match:
            raise ValueError(f"'{text}' is not a date")
        first, second, year, rest = match.groups()
        if second.isalpha():
            day, month = first, MONTHS.get(second[:3].lower(), 0)
        elif order == "YMD" and len(year) == 2:
            day, month, year = year, second, first
        else:
            day, month = (second, first) if order == "MDY" else (first, second)
    try:
        parsed = date(int(year) + (2000 if int(year) < 100 else 0), int(month), int(day))
    except ValueError:
        raise ValueError(f"'{text}' is not a date") from None
    rest = rest.strip().lstrip("T").strip()
    if not rest:
        return parsed.isoformat()
    clock = re.match(r"^(\d{1,2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?$", rest)
    if not clock or int(clock.group(1)) > 23 or int(clock.group(2)) > 59 or int(clock.group(3) or 0) > 59:
        raise ValueError(f"'{text}' is not a date and time")
    return f"{parsed.isoformat()}T{int(clock.group(1)):02}:{clock.group(2)}:{clock.group(3) or '00'}"


def read_value(field: Field, text: str, date_order: str = "DMY") -> Any:
    """The value a cell holds, or a ValueError worded for the person who made the file."""
    if field.kind == "yes_no":
        value = YES_NO.get(text.lower())
        if value is None:
            raise ValueError(f"'{text}' should be yes or no")
        return value
    if field.kind in ("whole", "number"):
        plain = text.replace(",", "") if re.match(r"^-?\d{1,3}(,\d{3})+(\.\d+)?$", text) else text
        try:
            number = Decimal(plain)
        except InvalidOperation:
            raise ValueError(f"'{text}' is not a number") from None
        if not number.is_finite():
            raise ValueError(f"'{text}' is not a number")
        if field.kind == "number":
            return format(number, "f")
        if number != number.to_integral_value():
            raise ValueError(f"'{text}' should be a whole number")
        return int(number)
    if field.kind == "date":
        return read_date(text, date_order)
    if field.choices:
        match = next((choice for choice in field.choices if choice.lower() == text.lower()), None)
        if match is None:
            raise ValueError(f"'{text}' should be one of {', '.join(field.choices)}")
        return match
    return text


def _schema_field(schema: ma.Schema, name: str) -> Tuple[str, Tuple[str, ...], bool]:
    source = schema.fields[name]
    kind = "text"
    for classes, code in (((ma.fields.Boolean,), "yes_no"), ((ma.fields.Integer,), "whole"),
                          ((ma.fields.Number,), "number"), ((ma.fields.DateTime,), "date")):
        if isinstance(source, classes):
            kind = code
            break
    choices = next((tuple(rule.choices) for rule in source.validators if isinstance(rule, ma.validate.OneOf)), ())
    return kind, choices, bool(source.required)


def columns_from(schema: ma.Schema, labels: Mapping[str, Any], prefix: str = "") -> List[Field]:
    """``labels``: field name -> label, or (label, {help, also, required})."""
    fields = []
    for name, entry in labels.items():
        label, extra = entry if isinstance(entry, tuple) else (entry, {})
        kind, choices, required = _schema_field(schema, name)
        fields.append(Field(prefix + name, label, kind, extra.get("required", required), choices,
                            extra.get("help", ""), tuple(extra.get("also", ()))))
    return fields


def _same(old: Any, new: Any) -> bool:
    if isinstance(old, datetime) and isinstance(new, datetime):
        old, new = ((value if value.tzinfo else value.replace(tzinfo=timezone.utc)) for value in (old, new))
        return old == new
    if isinstance(old, bool) or isinstance(new, bool):
        return bool(old) == bool(new)
    if isinstance(old, (int, float, Decimal)) and isinstance(new, (int, float, Decimal, str)):
        try:
            return Decimal(str(old)) == Decimal(str(new))
        except InvalidOperation:
            return False
    return (old if old is not None else "") == (new if new is not None else "")


class RecordType:
    code = ""
    label = ""  # plural, as in "Import orders"
    roles: Tuple[str, ...] = ("configurator", "supervisor")  # as the matching API
    key: Tuple[str, ...] = ("id",)
    modes: Tuple[str, ...] = ("ADD_UPDATE", "ADD", "UPDATE")
    note = ""

    def schema(self) -> ma.Schema:
        raise NotImplementedError

    def line_schema(self) -> Optional[ma.Schema]:
        return None

    def fields(self) -> List[Field]:
        raise NotImplementedError

    def complete(self, data: Dict[str, Any]) -> None:
        """Fill in what a file may leave out, before the record is checked."""

    def find(self, data: Mapping[str, Any]) -> Any:
        """The saved record this one would change, if there is one."""
        return None

    def create(self, data: Dict[str, Any], lines: List[Dict[str, Any]]) -> str:
        raise NotImplementedError

    def update(self, existing: Any, data: Dict[str, Any], lines: List[Dict[str, Any]]) -> str:
        """Save the differences and say what they were; "" when there were none."""
        raise NotImplementedError

    def has_lines(self) -> bool:
        return any(field.is_line for field in self.fields())

    def label_of(self, name: str) -> str:
        return next((field.label for field in self.fields() if field.name == name), name.replace("_", " "))

    def differences(self, existing: Any, data: Mapping[str, Any]) -> Dict[str, Any]:
        return {name: value for name, value in data.items() if not _same(getattr(existing, name, None), value)}

    def changes_text(self, changes: Mapping[str, Any]) -> str:
        return "Changes " + ", ".join(self.label_of(name).lower() for name in changes) if changes else ""


class Items(RecordType):
    code, label = "products", "Items"

    def schema(self):
        from Web.api.schemas import ProductSchema
        return ProductSchema()

    def fields(self):
        return columns_from(self.schema(), {
            "id": ("Item code", {"also": ("Item", "SKU", "Product", "Product code", "Product ID", "Stock code")}),
            "description": ("Description", {"also": ("Name", "Title", "Item name", "Product name")}),
            "client_id": ("Client", {"help": "Leave out when there is only one client."}),
        }) + [Field("barcode", "Barcode", help="Added to the item if it is not there already.", also=("EAN", "UPC", "GTIN"))] \
            + columns_from(self.schema(), {
                "active": "Active", "length": "Length", "width": "Width", "height": "Height", "weight": "Weight",
                "base_uom_code": ("Base unit", {"help": "The unit stock is counted in. EA if left blank; cannot change later."}),
                "default_uom": "Default unit", "default_inbound_uom": "Inbound unit", "default_pick_uom": "Pick unit",
                "lot_tracked": ("Track batches", {"also": ("Lot tracked",)}),
                "expiry_tracked": ("Track expiry", {"also": ("Expiry tracked",)}),
                "receipt_tracked": "Track receipts",
                "serial_capture": ("Serial numbers", {"help": "When serial numbers are scanned."}),
                "minimum_life_on_receipt": ("Minimum life on receipt", {"help": "Days."}),
            })

    def find(self, data):
        from Web.models import Products
        return db.session.get(Products, data["id"])

    def _barcode(self, product_id, barcode):
        from Web.api.products import _write_barcode
        from Web.models import ProductBarcode
        row = ProductBarcode.query.filter_by(barcode=barcode).first()
        if row is not None and row.product_id != product_id:
            raise ValueError(f"Barcode {barcode} already belongs to item {row.product_id}")
        if row is not None or barcode == product_id:
            return False
        first = ProductBarcode.query.filter_by(product_id=product_id, active=True).first() is None
        _write_barcode(product_id, {"barcode": barcode, "active": True, "is_primary": first})
        return True

    @staticmethod
    def _check_units(data):
        from Web.models import UOM
        for name in ("base_uom_code", "default_uom", "default_inbound_uom", "default_pick_uom"):
            if data.get(name):
                data[name] = data[name].upper()
                if db.session.get(UOM, data[name]) is None:
                    raise ValueError(f"Unit {data[name]} is not set up")

    def create(self, data, lines):
        from Web.api.products import create_product
        self._check_units(data)
        barcode = data.pop("barcode", None)
        product_id = data["id"]
        create_product(data)
        if barcode:
            self._barcode(product_id, barcode)
        return "New item"

    def update(self, existing, data, lines):
        from Web.api.products import update_product
        barcode, product_id = data.pop("barcode", None), existing.id
        self._check_units(data)
        changes = self.differences(existing, data)
        said = dict(changes)
        if changes:
            update_product(changes, product_id)
        if barcode and self._barcode(product_id, barcode):
            said["barcode"] = barcode
        return self.changes_text(said)


class ItemBarcodes(RecordType):
    code, label, key = "product_barcodes", "Item barcodes", ("barcode",)

    def schema(self):
        from Web.api.products import ProductBarcodeSchema
        return _with(ProductBarcodeSchema, product_id=ma.fields.String(required=True))

    def fields(self):
        return columns_from(self.schema(), {
            "product_id": ("Item code", {"also": ("Item", "SKU", "Product", "Product code")}),
            "barcode": ("Barcode", {"also": ("EAN", "UPC", "GTIN")}),
            "is_primary": "Main barcode", "active": "Active",
        })

    def find(self, data):
        from Web.models import ProductBarcode
        return ProductBarcode.query.filter_by(barcode=data["barcode"]).first()

    def create(self, data, lines):
        from Web.api.products import _barcode_product, _write_barcode
        product_id = data.pop("product_id")
        _barcode_product(product_id)
        _write_barcode(product_id, {"active": True, "is_primary": False, **data})
        return "New barcode"

    def update(self, existing, data, lines):
        from Web.api.products import _barcode_product, _write_barcode
        product_id = data.pop("product_id", existing.product_id)
        if product_id != existing.product_id:
            raise ValueError(f"This barcode already belongs to item {existing.product_id}")
        changes = self.differences(existing, data)
        if changes:
            _barcode_product(product_id)
            _write_barcode(product_id, changes, existing)
        return self.changes_text(changes)


class ItemPackSizes(RecordType):
    code, label, key = "product_pack_sizes", "Item pack sizes", ("product_id", "uom_code")

    def schema(self):
        from Web.api.schemas import ProductUOMSchema
        return _with(ProductUOMSchema, product_id=ma.fields.String(required=True))

    def fields(self):
        return columns_from(self.schema(), {
            "product_id": ("Item code", {"also": ("Item", "SKU", "Product", "Product code")}),
            "uom_code": ("Unit", {"help": "Such as CASE. It must already be set up.", "also": ("UOM", "Pack", "Pack type")}),
            "conversion_factor": ("Quantity in unit", {"also": ("Pack size", "Units per case", "Qty per case", "Case size")}),
        })

    def find(self, data):
        from Web.models import ProductUOM
        return db.session.get(ProductUOM, (data["product_id"], data["uom_code"].upper()))

    def create(self, data, lines):
        from Web.api.products import create_product_uom
        create_product_uom(data, data.pop("product_id"))
        return "New pack size"

    def update(self, existing, data, lines):
        from Web.api.products import update_product_uom
        changes = {key: value for key, value in self.differences(existing, data).items() if key == "conversion_factor"}
        if changes:
            update_product_uom(changes, existing.product_id, existing.uom_code)
        return self.changes_text(changes)


class WarehouseLocations(RecordType):
    code, label = "locations", "Locations"

    def schema(self):
        from Web.api.schemas import LocationSchema
        return LocationSchema()

    def fields(self):
        return columns_from(self.schema(), {
            "id": ("Location", {"also": ("Location ID", "Location code", "Bin")}),
            "zone_id": ("Zone", {"help": "It must already be set up."}),
            "location_type_id": ("Location type", {"help": "It must already be set up.", "also": ("Type",)}),
            "sort_sequence": ("Walk order", {"also": ("Sort sequence", "Pick sequence")}),
        })

    def find(self, data):
        from Web.models import Locations
        return db.session.get(Locations, data["id"])

    def create(self, data, lines):
        from Web.api.locations import create_location
        create_location(data)
        return "New location"

    def update(self, existing, data, lines):
        from Web.api.locations import update_location
        changes = self.differences(existing, data)
        if changes:
            update_location(changes, existing.id)
        return self.changes_text(changes)


class SupplierList(RecordType):
    code, label = "suppliers", "Suppliers"

    def schema(self):
        from Web.api.schemas import SupplierSchema
        return SupplierSchema()

    def fields(self):
        return columns_from(self.schema(), {
            "id": ("Supplier code", {"also": ("Supplier", "Supplier ID")}),
            "name": ("Name", {"also": ("Supplier name",)}),
            "client_id": ("Client", {"required": False, "help": "Leave out when there is only one client."}),
            "active": "Active",
        })

    def complete(self, data):
        from Web.engine.ownership import resolve_client
        data["client_id"] = resolve_client(client_id=data.get("client_id")).id

    def find(self, data):
        from Web.models import Suppliers
        return db.session.get(Suppliers, (data["client_id"], data["id"]))

    def create(self, data, lines):
        from Web.api.client_owner import create_supplier
        create_supplier(data)
        return "New supplier"

    def update(self, existing, data, lines):
        from Web.api.client_owner import update_supplier
        changes = self.differences(existing, data)
        if changes:
            update_supplier(changes, existing.client_id, existing.id)
        return self.changes_text(changes)


def _update_lines(existing_lines, lines, quantity, change, add) -> Tuple[int, int]:
    """Match file lines to saved ones by line reference, else by item. Lines not in the file stay."""
    changed = added = 0
    for line in lines:
        matches = [row for row in existing_lines if row.id == line["id"]] if line.get("id") else [
            row for row in existing_lines if row.product_id == line["product_id"]
            and line.get("owner_id") in (None, getattr(row, "owner_id", None))]
        if len(matches) > 1:
            raise ValueError(f"Item {line['product_id']} is on more than one line, so the file needs line references")
        if not matches:
            add(line)
            added += 1
        elif not _same(getattr(matches[0], quantity), line[quantity]) or matches[0].product_id != line["product_id"]:
            change(matches[0], {"product_id": line["product_id"], quantity: line[quantity]})
            changed += 1
    return changed, added


def _lines_text(header: str, changed: int, added: int) -> str:
    parts = [header] if header else []
    if changed:
        parts.append(f"{changed} line{'' if changed == 1 else 's'} changed")
    if added:
        parts.append(f"{added} line{'' if added == 1 else 's'} added")
    return "; ".join(parts)


class CustomerOrders(RecordType):
    code, label, roles = "orders", "Orders", ("supervisor",)
    note = "Put each order line on its own row and repeat the order number. The other order details only need to be on one of them."

    def schema(self):
        from Web.api.schemas import OrderWriteSchema
        return OrderWriteSchema(exclude=("lines", "expected_status"))

    def line_schema(self):
        from Web.api.schemas import OrderLineWriteSchema
        return OrderLineWriteSchema()

    def fields(self):
        return columns_from(self.schema(), {
            "id": ("Order number", {"also": ("Order", "Order ID", "Order no", "Order ref", "Sales order")}),
            "customer": ("Customer", {"required": True, "also": ("Customer name",)}),
            "ship_by_date": ("Ship by", {"also": ("Ship by date", "Ship date", "Due date", "Dispatch date", "Required date")}),
        }) + columns_from(self.line_schema(), {
            "product_id": ("Item code", {"also": ("Item", "SKU", "Product", "Product code", "Stock code")}),
            "ordered_quantity": ("Quantity", {"also": ("Qty", "Order quantity", "Ordered", "Qty ordered")}),
        }, LINE) + columns_from(self.schema(), {
            "customer_reference": ("Customer's reference", {"also": ("Customer reference", "Customer ref", "PO number", "Customer PO")}),
            "order_type": "Order type",
            "delivery_name": ("Deliver to", {"also": ("Delivery name", "Ship to", "Recipient")}),
            "delivery_address_1": ("Address line 1", {"also": ("Address 1", "Address", "Street")}),
            "delivery_address_2": ("Address line 2", {"also": ("Address 2",)}),
            "delivery_city": ("Town or city", {"also": ("Town", "City")}),
            "delivery_region": ("County or region", {"also": ("County", "Region", "State")}),
            "delivery_postcode": ("Postcode", {"also": ("Post code", "Zip", "Zip code")}),
            "delivery_country": ("Country code", {"help": "Two letters, such as GB.", "also": ("Country",)}),
            "delivery_phone": ("Phone", {"also": ("Telephone", "Mobile")}),
            "delivery_email": ("Email", {"also": ("Email address",)}),
            "delivery_instructions": ("Delivery instructions", {"also": ("Instructions", "Delivery notes")}),
            "client_id": ("Client", {"help": "Leave out when there is only one client."}),
        }) + columns_from(self.line_schema(), {
            "owner_id": ("Stock owner", {"help": "Leave out when the client has one owner.", "also": ("Owner",)}),
            "id": ("Line reference", {"required": False, "help": "Made up for you if left out."}),
        }, LINE)

    def find(self, data):
        from Web.models import Orders
        return db.session.get(Orders, data["id"])

    def create(self, data, lines):
        from Web.engine.orders.documents import create_order
        if not lines:
            raise ValueError("The order has no lines")
        create_order({**data, "lines": lines})
        return f"New order, {len(lines)} line{'' if len(lines) == 1 else 's'}"

    def update(self, existing, data, lines):
        from Web.engine.orders import documents
        order_id = existing.id
        changes = self.differences(existing, data)
        if changes:
            documents.update_order(order_id, changes)
        changed, added = _update_lines(
            list(existing.orderlines), lines, "ordered_quantity",
            lambda row, values: documents.update_line(order_id, row.id, values),
            lambda line: documents.create_line(order_id, line))
        return _lines_text(self.changes_text(changes), changed, added)


class PurchaseOrders(RecordType):
    code, label, roles = "inbound_orders", "Purchase orders", ("receiver", "supervisor")
    note = "Put each line on its own row and repeat the purchase order number."

    def schema(self):
        from Web.api.inbound_orders import InboundOrderSchema
        return InboundOrderSchema(exclude=("lines", "status", "creation_date", "closure_date", "type"))

    def line_schema(self):
        from Web.api.inbound_orders import InboundOrderLineSchema
        return _with(InboundOrderLineSchema, id=ma.fields.String())  # made up in create() when left out

    def fields(self):
        return columns_from(self.schema(), {
            "id": ("Purchase order", {"also": ("PO", "PO number", "Order number", "Purchase order number", "Order")}),
            "supplier": ("Supplier code", {"also": ("Supplier", "Vendor")}),
            "expected_arrival_date": ("Expected", {"also": ("Expected date", "Expected arrival", "Due date", "Delivery date")}),
        }) + columns_from(self.line_schema(), {
            "product_id": ("Item code", {"also": ("Item", "SKU", "Product", "Product code", "Stock code")}),
            "expected_quantity": ("Quantity", {"also": ("Qty", "Expected quantity", "Ordered", "Order quantity")}),
        }, LINE) + columns_from(self.schema(), {
            "client_id": ("Client", {"help": "Leave out when there is only one client."}),
            "owner_id": ("Stock owner", {"help": "Leave out when the client has one owner.", "also": ("Owner",)}),
        }) + columns_from(self.line_schema(), {
            "id": ("Line reference", {"required": False, "help": "Made up for you if left out."}),
        }, LINE)

    def find(self, data):
        from Web.models import InboundOrders
        return db.session.get(InboundOrders, data["id"])

    @staticmethod
    def _next_line_id(order_id, taken):
        number = len(taken) + 1
        while f"{order_id}-{number}" in taken:
            number += 1
        return f"{order_id}-{number}"

    def create(self, data, lines):
        from Web.api.inbound_orders import DEFAULT_INBOUND_ORDER_TYPE
        from Web.engine.ownership import resolve_client, resolve_owner
        from Web.engine.receiving.order_validation import create_order_with_lines
        if not lines:
            raise ValueError("The purchase order has no lines")
        client = resolve_client(client_id=data.get("client_id"))
        owner = resolve_owner(client_id=client.id, owner_id=data.get("owner_id"))
        taken = {line["id"] for line in lines if line.get("id")}
        for line in lines:
            if not line.get("id"):
                line["id"] = self._next_line_id(data["id"], taken)
                taken.add(line["id"])
        create_order_with_lines({**data, "lines": lines}, owner=owner, client=client,
                                order_type=DEFAULT_INBOUND_ORDER_TYPE)
        return f"New purchase order, {len(lines)} line{'' if len(lines) == 1 else 's'}"

    def update(self, existing, data, lines):
        from Web.api.inbound_orders import (
            DEFAULT_INBOUND_ORDER_TYPE, _resolve_inbound_order_scope, _resolve_inbound_order_scope_from_record,
        )
        from Web.engine.receiving import order_documents as documents
        if str(existing.type or DEFAULT_INBOUND_ORDER_TYPE).upper() != DEFAULT_INBOUND_ORDER_TYPE:
            raise ValueError(f"{existing.id} is not a purchase order")
        order_id = existing.id
        data.pop("client_id", None)
        changes = self.differences(existing, data)
        if changes:
            documents.update_order(documents.get_order(order_id, lock=True), changes,
                                   resolve_scope=_resolve_inbound_order_scope)
        taken = {row.id for row in existing.inbound_order_lines}

        def write(line, line_id=None):
            if line_id is None:
                line = {**line, "id": line.get("id") or self._next_line_id(order_id, taken)}
                taken.add(line["id"])
            documents.write_line(documents.get_order(order_id, lock=True), line, line_id=line_id,
                                 resolve_scope=_resolve_inbound_order_scope_from_record)

        changed, added = _update_lines(list(existing.inbound_order_lines), lines, "expected_quantity",
                                       lambda row, values: write(values, row.id), write)
        return _lines_text(self.changes_text(changes), changed, added)


class StockToAdd(RecordType):
    code, label, roles = "stock", "Stock to add", ("inventory_controller", "supervisor")
    key, modes = (), ("ADD",)
    note = "Every row adds stock, as an adjustment. Loading the same file twice adds it twice."

    def schema(self):
        class StockSchema(ma.Schema):
            product_id = ma.fields.String(required=True)
            location_id = ma.fields.String(required=True)
            quantity = ma.fields.Integer(required=True, validate=ma.validate.Range(min=1, error="Must be 1 or more"))
            container_id = ma.fields.String()
            lot_code = ma.fields.String()
            expiry_date = ma.fields.Date()
            condition_code = ma.fields.String()
            serial_number = ma.fields.String()
            owner_id = ma.fields.String()
            reason_code = ma.fields.String(required=True)
        return StockSchema()

    def fields(self):
        fields = columns_from(self.schema(), {
            "product_id": ("Item code", {"also": ("Item", "SKU", "Product", "Product code", "Stock code")}),
            "location_id": ("Location", {"also": ("Bin", "Location ID")}),
            "quantity": ("Quantity", {"also": ("Qty", "On hand", "Stock")}),
            "container_id": ("Container", {"also": ("LPN", "Pallet", "Licence plate")}),
            "lot_code": ("Batch", {"also": ("Lot", "Batch number", "Lot code")}),
            "expiry_date": ("Expiry date", {"also": ("Expiry", "Best before", "Use by")}),
            "condition_code": ("Condition", {"help": "GOOD if left blank."}),
            "serial_number": ("Serial number", {"help": "One serial number to a row, with quantity 1.", "also": ("Serial",)}),
            "owner_id": ("Stock owner", {"help": "Leave out when the client has one owner.", "also": ("Owner",)}),
            "reason_code": ("Reason", {"help": "A reason code for adding stock.", "also": ("Reason code",)}),
        })
        return [Field(f.name, f.label, "date", f.required, help=f.help, also=f.also) if f.name == "expiry_date" else f
                for f in fields]

    def create(self, data, lines):
        from Web.engine.inventory.service import adjust_inventory
        from Web.engine.ownership import resolve_owner
        from Web.models import Locations, Products
        product = db.session.get(Products, data["product_id"])
        if product is None:
            raise ValueError(f"Item {data['product_id']} not found")
        if db.session.get(Locations, data["location_id"]) is None:
            raise ValueError(f"Location {data['location_id']} not found")
        owner = resolve_owner(client_id=product.client_id, owner_id=data.pop("owner_id", None))
        quantity, serial = data.pop("quantity"), data.pop("serial_number", None)
        adjust_inventory(**data, owner_id=owner.id, quantity_change=quantity, reconciliation_mode="DIRECT",
                         serial_numbers=[serial] if serial else None, change_source="import")
        return f"Adds {quantity} to {data['location_id']}"


def _with(schema_class, **fields) -> ma.Schema:
    return type(schema_class.__name__ + "Import", (schema_class,), fields)()


RECORD_TYPES: Dict[str, RecordType] = {kind.code: kind for kind in (
    Items(), ItemBarcodes(), ItemPackSizes(), WarehouseLocations(), SupplierList(),
    CustomerOrders(), PurchaseOrders(), StockToAdd(),
)}


def record_type(code: Any) -> RecordType:
    kind = RECORD_TYPES.get(str(code or ""))
    if kind is None:
        raise ValueError("Choose what to import")
    return kind
