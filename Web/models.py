from Web.database import db
from flask_security import UserMixin, RoleMixin
from sqlalchemy.orm import relationship, backref, column_property, synonym
from sqlalchemy.ext.mutable import MutableDict
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy import Boolean, DateTime, Column, Integer, \
                    String, ForeignKey, ForeignKeyConstraint, Text, JSON, BigInteger, UniqueConstraint, CheckConstraint, Index, func, Numeric, select, Computed, Date, text
from datetime import datetime, timezone
from sqlalchemy import Column, String, DateTime
from sqlalchemy import event as _condition_event
from sqlalchemy.engine import Engine
import re
import textwrap
import enum # Add import for enum

# Schema definitions for database organization
# - 'engine': Platform/configuration tables (pages, processes, automations, settings)
# - 'wms': Business/operational tables (products, orders, inventory, tasks)
# - None (public): Shared auth tables (user, role)
SCHEMA_ENGINE = 'engine'
SCHEMA_WMS = 'wms'


def utc_now():
    return datetime.now(timezone.utc)

class QueueStatus(enum.Enum): # Copied from allocate_orders.py
    UNPROCESSED = "U"  # to do, including retries after lock contention
    PROCESSING = "P"
    COMPLETED = "C"
    FAILED = "F"       # not enough stock: waits for a change that could let it succeed
    ERROR = "E"        # a rule, template or data problem a person has to fix
    HELD = "H"         # deallocated by a supervisor: waits until someone releases it


# Rows that still represent open demand; at most one per order line and wave
# assignment (see the unique indexes on AllocationQueue).
ACTIVE_QUEUE_STATUSES = (QueueStatus.UNPROCESSED, QueueStatus.PROCESSING, QueueStatus.FAILED)
# Rows that hold their line (or replenishment) until a person retries,
# releases or dismisses them: nothing opens another request beside them.
HOLDING_QUEUE_STATUSES = (QueueStatus.ERROR, QueueStatus.HELD)

class RolesUsers(db.Model):
    __tablename__ = 'roles_users'
    id = Column(Integer(), primary_key=True)
    user_id = Column('user_id', Integer(), ForeignKey('user.id'))
    role_id = Column('role_id', Integer(), ForeignKey('role.id'))

class Role(db.Model, RoleMixin):
    __tablename__ = 'role'
    id = Column(Integer(), primary_key=True)
    name = Column(String(80), unique=True)
    description = Column(String(255))

    @property
    def display_name(self):
        from Web.permissions import role_display_name
        return role_display_name(self.name)

class User(db.Model, UserMixin):
    __tablename__ = 'user'
    id = Column(Integer, primary_key=True)
    email = Column(String(255), unique=True)
    username = Column(String(255), unique=True, nullable=True)
    password = Column(String(255), nullable=False)
    last_login_at = Column(DateTime(timezone=True))
    current_login_at = Column(DateTime(timezone=True))
    last_login_ip = Column(String(100))
    current_login_ip = Column(String(100))
    login_count = Column(Integer)
    active = Column(Boolean())
    force_password_change = Column(Boolean, nullable=False, default=False, server_default=text("false"))
    fs_uniquifier = Column(String(64), unique=True, nullable=False)
    confirmed_at = Column(DateTime(timezone=True))
    handset_token = Column(String(255))
    default_page = Column(String(255))
    roles = relationship('Role', secondary='roles_users',
                         backref=backref('users', lazy='dynamic'))

class UOM(db.Model):
    __tablename__ = "uoms"
    __table_args__ = {'schema': SCHEMA_WMS}
    code = Column(Text, primary_key=True)     # e.g. "EA", "CASE"
    name = Column(Text, nullable=False)       # e.g. "Each", "Case"
    active = Column(Boolean, default=True)


class ReasonCode(db.Model):
    __tablename__ = "reason_codes"
    __table_args__ = {'schema': SCHEMA_WMS}
    code = Column(String(100), primary_key=True)
    description = Column(String(255), nullable=False)
    active = Column(Boolean, nullable=False, default=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)

    type_links = relationship("ReasonCodeTypeLink", back_populates="reason_code_record")


class ReasonCodeType(db.Model):
    __tablename__ = "reason_code_types"
    __table_args__ = {'schema': SCHEMA_WMS}
    code = Column(String(100), primary_key=True)
    description = Column(String(255), nullable=False)
    active = Column(Boolean, nullable=False, default=True)
    sort_order = Column(Integer, nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)

    reason_code_links = relationship("ReasonCodeTypeLink", back_populates="type_record")


class ReasonCodeTypeLink(db.Model):
    __tablename__ = "reason_code_type_links"
    __table_args__ = {'schema': SCHEMA_WMS}
    reason_code = Column(String(100), ForeignKey(f"{SCHEMA_WMS}.reason_codes.code"), primary_key=True)
    type_code = Column(String(100), ForeignKey(f"{SCHEMA_WMS}.reason_code_types.code"), primary_key=True)
    active = Column(Boolean, nullable=False, default=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)

    reason_code_record = relationship("ReasonCode", back_populates="type_links")
    type_record = relationship("ReasonCodeType", back_populates="reason_code_links")


class LocationLocks(db.Model):
    __tablename__ = "location_locks"
    __table_args__ = (
        CheckConstraint(
            "in_lock OR out_lock",
            name="ck_location_locks_has_direction",
        ),
        CheckConstraint("status IN ('ACTIVE', 'RELEASED')", name="ck_location_locks_status"),
        {"schema": SCHEMA_WMS},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    reason_code = Column(String(100), ForeignKey(f"{SCHEMA_WMS}.reason_codes.code"), nullable=False)
    comment = Column(Text, nullable=False)
    reference = Column(String(255), nullable=True)
    in_lock = Column(Boolean, nullable=False, default=False)
    out_lock = Column(Boolean, nullable=False, default=False)
    status = Column(String(20), nullable=False, default="ACTIVE")
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
    created_by_user_id = Column(Integer, ForeignKey("user.id"), nullable=True)
    created_by_username = Column(String(255), nullable=True)
    released_at = Column(DateTime(timezone=True), nullable=True)
    released_by_user_id = Column(Integer, ForeignKey("user.id"), nullable=True)
    released_by_username = Column(String(255), nullable=True)

    reason = relationship("ReasonCode")
    created_by_user = relationship("User", foreign_keys=[created_by_user_id])
    released_by_user = relationship("User", foreign_keys=[released_by_user_id])


class Clients(db.Model):
    __tablename__ = "clients"
    __table_args__ = {'schema': SCHEMA_WMS}

    id = Column(Text, primary_key=True)
    name = Column(Text, nullable=False)
    active = Column(Boolean, nullable=False, default=True)


class Owners(db.Model):
    __tablename__ = "owners"
    __table_args__ = {'schema': SCHEMA_WMS}

    id = Column(Text, primary_key=True)
    client_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.clients.id'), nullable=False, index=True)
    name = Column(Text, nullable=False)
    active = Column(Boolean, nullable=False, default=True)

    client = relationship("Clients", backref="owners")


class Suppliers(db.Model):
    """Suppliers a client buys from. Each client keeps its own list, so codes
    are unique per client; inbound_orders.supplier holds the supplier id."""
    __tablename__ = "suppliers"
    __table_args__ = {'schema': SCHEMA_WMS}

    client_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.clients.id'), primary_key=True)
    id = Column(Text, primary_key=True)
    name = Column(Text, nullable=False)
    active = Column(Boolean, nullable=False, default=True)

    client = relationship("Clients", backref="suppliers")


class Carriers(db.Model):
    __tablename__ = "carriers"
    __table_args__ = {'schema': SCHEMA_WMS}

    code = Column(String(50), primary_key=True)
    name = Column(String(100), nullable=False)
    adapter_key = Column(String(50), nullable=False)
    active = Column(Boolean, nullable=False, default=True)


class CarrierAccounts(db.Model):
    __tablename__ = "carrier_accounts"
    __table_args__ = (
        UniqueConstraint("client_id", "id", name="uq_wms_carrier_accounts_client_id_id"),
        UniqueConstraint("client_id", "name", name="uq_wms_carrier_accounts_client_name"),
        db.Index("ix_wms_carrier_accounts_client_id", "client_id"),
        db.Index("ix_wms_carrier_accounts_carrier_code", "carrier_code"),
        {'schema': SCHEMA_WMS},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    client_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.clients.id'), nullable=False)
    carrier_code = Column(String(50), ForeignKey(f'{SCHEMA_WMS}.carriers.code'), nullable=False)
    name = Column(String(100), nullable=False)
    config = Column(MutableDict.as_mutable(JSONB), nullable=False, default=dict)
    active = Column(Boolean, nullable=False, default=True)

    client = relationship("Clients", backref="carrier_accounts")
    carrier = relationship("Carriers", backref="accounts")


class CarrierServices(db.Model):
    __tablename__ = "carrier_services"
    __table_args__ = (
        ForeignKeyConstraint(
            ["client_id", "carrier_account_id"],
            [f"{SCHEMA_WMS}.carrier_accounts.client_id", f"{SCHEMA_WMS}.carrier_accounts.id"],
            name="fk_wms_carrier_services_client_account",
        ),
        UniqueConstraint("client_id", "id", name="uq_wms_carrier_services_client_id_id"),
        UniqueConstraint("client_id", "code", name="uq_wms_carrier_services_client_code"),
        db.Index("ix_wms_carrier_services_client_id", "client_id"),
        db.Index("ix_wms_carrier_services_account_id", "carrier_account_id"),
        {'schema': SCHEMA_WMS},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    client_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.clients.id'), nullable=False)
    carrier_account_id = Column(BigInteger, nullable=False)
    code = Column(String(100), nullable=False)
    name = Column(String(100), nullable=False)
    carrier_service_code = Column(String(100), nullable=True)
    config = Column(MutableDict.as_mutable(JSONB), nullable=False, default=dict)
    active = Column(Boolean, nullable=False, default=True)

    client = relationship("Clients", backref="carrier_services", overlaps="carrier_account,services")
    carrier_account = relationship(
        "CarrierAccounts",
        backref=backref("services", overlaps="carrier_services,client"),
        overlaps="carrier_services,client",
    )


class Products(db.Model):
    __tablename__ = 'products'
    __table_args__ = (
        ForeignKeyConstraint(
            ['id', 'default_uom'],
            [f'{SCHEMA_WMS}.product_uoms.product_id', f'{SCHEMA_WMS}.product_uoms.uom_code'],
            name='fk_wms_products_default_uom',
            deferrable=True,
            initially='DEFERRED',
        ),
        ForeignKeyConstraint(
            ['id', 'default_inbound_uom'],
            [f'{SCHEMA_WMS}.product_uoms.product_id', f'{SCHEMA_WMS}.product_uoms.uom_code'],
            name='fk_wms_products_default_inbound_uom',
            deferrable=True,
            initially='DEFERRED',
        ),
        ForeignKeyConstraint(
            ['id', 'default_pick_uom'],
            [f'{SCHEMA_WMS}.product_uoms.product_id', f'{SCHEMA_WMS}.product_uoms.uom_code'],
            name='fk_wms_products_default_pick_uom',
            deferrable=True,
            initially='DEFERRED',
        ),
        CheckConstraint(
            "serial_capture IN ('NONE', 'IN', 'OUT', 'IN_OUT', 'FULL')",
            name='ck_products_serial_capture',
        ),
        {'schema': SCHEMA_WMS},
    )
    id = Column(Text, primary_key=True)
    client_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.clients.id'), nullable=False, index=True)
    description = Column(Text)
    length = Column(Integer)
    width = Column(Integer)
    height = Column(Integer)
    cube = Column(BigInteger, Computed("width::bigint * length::bigint * height::bigint", persisted=True))
    weight = Column(BigInteger)
    attribute_group_id = Column(Integer, ForeignKey(f'{SCHEMA_WMS}.product_attribute_group.id'))
    attribute_group = relationship("ProductAttributeGroup", back_populates="products")
    lot_tracked = Column(Boolean, nullable=False, default=False)
    expiry_tracked = Column(Boolean, nullable=False, default=False)
    receipt_tracked = Column(Boolean, nullable=False, default=False)
    minimum_life_on_receipt = Column(Integer, nullable=True)
    active = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    # When processes ask for serials; a line's own serial_number decides its handling.
    serial_capture = Column(String(10), nullable=False, default='NONE', server_default='NONE')
    # Set by a database trigger whenever serial_capture changes, by any writer.
    serial_capture_changed_at = Column(DateTime(timezone=True), nullable=True)
    # Set by the same trigger when the mode leaves FULL; the scheduled serial sweep
    # (Web.engine.inventory.serial_mode_sweep) clears loose serials, then resets it.
    serial_clear_requested_at = Column(DateTime(timezone=True), nullable=True)
    
    # UOM support
    base_uom_code = Column(Text, ForeignKey(f"{SCHEMA_WMS}.uoms.code"), nullable=False, default="EA")
    default_uom = Column(Text, nullable=False, default="EA")
    default_inbound_uom = Column(Text, nullable=False, default="EA")
    default_pick_uom = Column(Text, nullable=False, default="EA")
    base_uom = relationship("UOM")
    client = relationship("Clients", backref="products")

class ProductUOM(db.Model):
    __tablename__ = "product_uoms"
    __table_args__ = {'schema': SCHEMA_WMS}
    product_id = Column(Text, ForeignKey(f"{SCHEMA_WMS}.products.id"), primary_key=True)
    uom_code = Column(Text, ForeignKey(f"{SCHEMA_WMS}.uoms.code"), primary_key=True)
    conversion_factor = Column(Numeric(18, 6), nullable=False)  # base_qty = qty * conversion_factor
    
    product = relationship("Products", backref="uom_mappings", foreign_keys=[product_id])
    uom = relationship("UOM")

class ProductBarcode(db.Model):
    __tablename__ = "product_barcodes"
    __table_args__ = (
        UniqueConstraint("barcode", name="uq_product_barcodes_barcode"),
        {"schema": SCHEMA_WMS},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    product_id = Column(
        Text,
        ForeignKey(f"{SCHEMA_WMS}.products.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    barcode = Column(Text, nullable=False, index=True)

    is_primary = Column(Boolean, nullable=False, default=False)
    active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), default=utc_now)

    product = relationship("Products", backref=backref("barcodes", cascade="all, delete-orphan"))

class ProductAttributeGroup(db.Model):
    __tablename__ = 'product_attribute_group'
    __table_args__ = {'schema': SCHEMA_WMS}
    id = Column(Integer, primary_key=True, autoincrement=True)  # Integer type
    name = Column(Text, unique=True)
    products = relationship("Products", back_populates="attribute_group")
    group_attributes = relationship(
        "GroupAttributes",
        back_populates="group",
        cascade="all, delete-orphan",
        order_by="GroupAttributes.display_order",
    )

class GroupAttributes(db.Model):
    __tablename__ = 'group_attributes'
    __table_args__ = {'schema': SCHEMA_WMS}
    group_id = Column(Integer, ForeignKey(f'{SCHEMA_WMS}.product_attribute_group.id'), primary_key=True)
    attribute_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.attributes.id'), primary_key=True)
    capture_on_receipt = Column(Boolean, nullable=False, default=False)
    required_on_receipt = Column(Boolean, nullable=False, default=False)
    display_order = Column(Integer, nullable=False, default=0)
    group = relationship("ProductAttributeGroup", back_populates="group_attributes")
    attribute = relationship("InventoryAttributes", back_populates="group_links")

class InventoryAttributes(db.Model):
    __tablename__ = 'attributes'
    __table_args__ = {'schema': SCHEMA_WMS}
    id = Column(Text, primary_key=True)
    name = Column(Text, nullable=False)
    data_type = Column(Text, nullable=False, default="text")
    config = Column(MutableDict.as_mutable(JSONB), nullable=False, default=dict)
    active = Column(Boolean, nullable=False, default=True)
    group_links = relationship("GroupAttributes", back_populates="attribute")

class Orders(db.Model):
    __tablename__ = "orders"
    __table_args__ = (
        ForeignKeyConstraint(
            ["client_id", "carrier_service_id"],
            [f"{SCHEMA_WMS}.carrier_services.client_id", f"{SCHEMA_WMS}.carrier_services.id"],
            name="fk_wms_orders_client_carrier_service",
        ),
        db.Index("ix_wms_orders_status_creation_date", "status", "creation_date"),
        db.Index("ix_wms_orders_ship_by_date", "ship_by_date"),
        db.Index("ix_wms_orders_open_id", "id", postgresql_where=text("cancelled_at IS NULL")),
        db.Index("ix_wms_orders_held", "id", postgresql_where=text("held_at IS NOT NULL")),
        CheckConstraint("delivery_country ~ '^[A-Z]{2}$'", name="ck_orders_delivery_country"),
        {'schema': SCHEMA_WMS},
    )
    id = Column(String, unique=True, primary_key=True)
    alias = Column(String) # Host ID / parent code that tracks regardless of line splitting etc.
    client_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.clients.id'), nullable=False, index=True)
    carrier_service_id = Column(BigInteger, nullable=True, index=True)
    planned_outbound_shipment_id = Column(
        String,
        ForeignKey(f'{SCHEMA_WMS}.outbound_shipments.id', ondelete='SET NULL'),
        nullable=True,
        index=True,
    )
    shipment_assignment_source = Column(String(100), nullable=True)
    shipment_assigned_at = Column(DateTime(timezone=True), nullable=True)
    customer = Column(String)
    customer_reference = Column(Text)
    # One readable line. Built from the delivery fields below when those are given.
    shipping_address = Column(String)
    delivery_name = Column(Text)
    delivery_address_1 = Column(Text)
    delivery_address_2 = Column(Text)
    delivery_city = Column(Text)
    delivery_region = Column(Text)
    delivery_postcode = Column(Text)
    delivery_country = Column(Text)
    delivery_phone = Column(Text)
    delivery_email = Column(Text)
    delivery_instructions = Column(Text)
    orderlines = relationship("Orderlines", backref="order", cascade="all, delete, delete-orphan")  # Relationship with OrderLines
    order_type = Column(Text)
    creation_date = db.Column(
        db.DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    ship_by_date = Column(DateTime(timezone=True))
    # NOTE: status is a derived label maintained by engine.lifecycle.service. The
    # cancelled_at flag below is the only field meant to be written manually to
    # influence lifecycle progression.
    status = Column(String, nullable=False, default="NEW")
    cancelled_at = Column(DateTime(timezone=True), nullable=True)
    cancel_reason = Column(Text)
    # A held order takes no new work and cannot ship. See engine.orders.holds.
    held_at = Column(DateTime(timezone=True), nullable=True)
    held_by = Column(Text)
    hold_reason = Column(Text)
    client = relationship("Clients", backref="orders")
    carrier_service = relationship(
        "CarrierServices",
        backref=backref("orders", overlaps="client,orders"),
        overlaps="client,orders",
    )
    planned_outbound_shipment = relationship(
        "OutboundShipments",
        foreign_keys=[planned_outbound_shipment_id],
        back_populates="planned_orders",
    )

class Orderlines(db.Model):
    __tablename__ = 'orderlines'
    __table_args__ = (
        CheckConstraint(
            'ordered_quantity >= 0',
            name='ck_orderlines_ordered_quantity_nonnegative',
        ),
        CheckConstraint(
            'fulfilment_quantity >= 0',
            name='ck_orderlines_fulfilment_quantity_nonnegative',
        ),
        db.Index('ix_wms_orderlines_order_id', 'order_id'),
        db.Index('ix_wms_orderlines_product_id', 'product_id'),
        {'schema': SCHEMA_WMS},
    )
    id = Column(String, primary_key=True)
    alias = Column(String) # Host ID / parent code that tracks regardless of line splitting etc.
    order_id = Column(String, ForeignKey(f'{SCHEMA_WMS}.orders.id', ondelete='CASCADE'))  # We assume that the orders table's id is BigInteger
    product_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.products.id'), nullable=False)
    owner_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.owners.id'), nullable=False, index=True)
    ordered_quantity = Column(Integer, nullable=False)
    fulfilment_quantity = Column(Integer, nullable=False)
    product = relationship('Products')
    owner = relationship('Owners')
    is_shipped = Column(Boolean)


class OrderlineQuantityAdjustments(db.Model):
    wave_assignment_id = Column(BigInteger, ForeignKey(f'{SCHEMA_WMS}.wave_orderlines.id'), nullable=True, index=True)
    __tablename__ = 'orderline_quantity_adjustments'
    __table_args__ = (
        CheckConstraint(
            'previous_fulfilment_quantity >= 0',
            name='ck_orderline_quantity_adjustments_previous_nonnegative',
        ),
        CheckConstraint(
            'new_fulfilment_quantity >= 0',
            name='ck_orderline_quantity_adjustments_new_nonnegative',
        ),
        {'schema': SCHEMA_WMS},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    orderline_id = Column(
        String,
        ForeignKey(f'{SCHEMA_WMS}.orderlines.id', ondelete='CASCADE'),
        nullable=False,
        index=True,
    )
    previous_fulfilment_quantity = Column(Integer, nullable=False)
    new_fulfilment_quantity = Column(Integer, nullable=False)
    reason = Column(String(255), nullable=False)
    changed_by_user_id = Column(Integer, ForeignKey('user.id'), nullable=True)
    changed_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)

    orderline = relationship(
        'Orderlines',
        backref=backref('quantity_adjustments', cascade='all, delete-orphan'),
    )
    changed_by_user = relationship('User')

class Journeys(db.Model):
    __tablename__ = 'journeys'
    __table_args__ = (
        CheckConstraint(
            "status IN ('PLANNED', 'RELEASED', 'LOADING', 'LOADED', 'DISPATCHED', 'CANCELLED')",
            name='ck_journeys_status',
        ),
        CheckConstraint(
            "dock_assignment_status IN ('UNASSIGNED', 'PROVISIONAL', 'CONFIRMED')",
            name='ck_journeys_dock_assignment_status',
        ),
        CheckConstraint('version > 0', name='ck_journeys_version_positive'),
        {'schema': SCHEMA_WMS},
    )

    id = Column(String, primary_key=True)
    reference = Column(String, unique=True, nullable=False)
    status = Column(String, nullable=False, default='PLANNED', index=True)
    planned_departure = Column(DateTime(timezone=True), nullable=True, index=True)
    carrier = Column(String, nullable=True)
    vehicle_reference = Column(String, nullable=True)
    trailer_reference = Column(String, nullable=True)
    dock_location_id = Column(
        Text,
        ForeignKey(f'{SCHEMA_WMS}.locations.id', ondelete='SET NULL'),
        nullable=True,
        index=True,
    )
    dock_assignment_status = Column(String, nullable=False, default='UNASSIGNED')
    dock_assignment_source = Column(String(100), nullable=True)
    dock_assigned_at = Column(DateTime(timezone=True), nullable=True)
    version = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = Column(DateTime(timezone=True), nullable=True, onupdate=utc_now)
    released_at = Column(DateTime(timezone=True), nullable=True)
    loading_started_at = Column(DateTime(timezone=True), nullable=True)
    loaded_at = Column(DateTime(timezone=True), nullable=True)
    dispatched_at = Column(DateTime(timezone=True), nullable=True)
    cancelled_at = Column(DateTime(timezone=True), nullable=True)

    dock_location = relationship('Locations', foreign_keys=[dock_location_id])
    shipments = relationship('OutboundShipments', back_populates='journey')


class OutboundShipments(db.Model):
    __tablename__ = 'outbound_shipments'
    __table_args__ = (
        CheckConstraint(
            'delivery_sequence IS NULL OR delivery_sequence > 0',
            name='ck_outbound_shipments_delivery_sequence_positive',
        ),
        CheckConstraint(
            'delivery_window_end IS NULL OR delivery_window_start IS NULL OR delivery_window_end >= delivery_window_start',
            name='ck_outbound_shipments_delivery_window_order',
        ),
        CheckConstraint('version > 0', name='ck_outbound_shipments_version_positive'),
        {'schema': SCHEMA_WMS},
    )
    id = Column(String, unique=True, primary_key=True)
    reference = Column(String, unique=True, nullable=False)
    type = Column(String, nullable=True)
    status = Column(String, nullable=False, default='OPEN', index=True)
    carrier = Column(String, nullable=True)
    service_level = Column(String, nullable=True)
    tracking_reference = Column(String, nullable=True)
    notes = Column(Text, nullable=True)
    journey_id = Column(
        String,
        ForeignKey(f'{SCHEMA_WMS}.journeys.id', ondelete='SET NULL'),
        nullable=True,
        index=True,
    )
    consignment_reference = Column(String, nullable=True, index=True)
    delivery_sequence = Column(Integer, nullable=True)
    consignee_name = Column(String, nullable=True)
    delivery_address = Column(Text, nullable=True)
    delivery_window_start = Column(DateTime(timezone=True), nullable=True)
    delivery_window_end = Column(DateTime(timezone=True), nullable=True)
    planned_at = Column(DateTime(timezone=True), nullable=True)
    released_at = Column(DateTime(timezone=True), nullable=True)
    version = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at = Column(DateTime(timezone=True), onupdate=utc_now)
    shipped_at = Column(DateTime(timezone=True), nullable=True)
    lines = relationship(
        "OutboundShipmentLines",
        backref="outbound_shipment",
        cascade="all, delete, delete-orphan",
    )
    journey = relationship('Journeys', back_populates='shipments')
    planned_orders = relationship(
        'Orders',
        foreign_keys='Orders.planned_outbound_shipment_id',
        back_populates='planned_outbound_shipment',
    )
    planned_containers = relationship(
        'Containers',
        foreign_keys='Containers.planned_outbound_shipment_id',
        back_populates='planned_outbound_shipment',
    )

## Outbound shipments must correspond to an order allocation - otherwise they are not a shipment (they are an adjustment)
class OutboundShipmentLines(db.Model):
    __tablename__ = 'outbound_shipment_lines'
    wave_assignment_id = Column(BigInteger, ForeignKey(f'{SCHEMA_WMS}.wave_orderlines.id'), nullable=True, index=True)
    __table_args__ = (
        UniqueConstraint('allocation_id', name='uq_outbound_shipment_lines_allocation_id'),
        CheckConstraint(
            r"serial_number_snapshot IS NULL OR serial_number_snapshot ~ '^[\x20-\x7e]+$'",
            name='ck_outbound_shipment_lines_serial_ascii',
        ),
        db.Index('ix_outbound_shipment_lines_shipment_status', 'outbound_shipment_id', 'status'),
        db.Index('ix_wms_outbound_shipment_lines_orderline_id', 'orderline_id'),
        {'schema': SCHEMA_WMS},
    )
    id = Column(String, primary_key=True)
    outbound_shipment_id = Column(
        String,
        ForeignKey(f'{SCHEMA_WMS}.outbound_shipments.id', ondelete='CASCADE'),
        nullable=False,
    )
    allocation_id = Column(BigInteger, nullable=False)
    orderline_id = Column(String, ForeignKey(f'{SCHEMA_WMS}.orderlines.id'), nullable=False)
    orderline = relationship('Orderlines')
    quantity = Column(Integer, nullable=False)
    status = Column(String, nullable=False, default='OPEN')
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    shipped_at = Column(DateTime(timezone=True), nullable=True)
    source_inventory_id_snapshot = Column(BigInteger, nullable=True)
    source_location_id_snapshot = Column(String, nullable=True)
    source_container_id_snapshot = Column(String, nullable=True)
    root_container_id_snapshot = Column(String, nullable=True)
    order_id_snapshot = Column(String, nullable=True)
    product_id_snapshot = Column(Text, nullable=True)
    receipt_id_snapshot = Column(Text, nullable=True)
    lot_id_snapshot = Column(BigInteger, nullable=True)
    lot_code_snapshot = Column(Text, nullable=True)
    expiry_date_snapshot = Column(Date, nullable=True)
    condition_code_snapshot = Column(String(30), nullable=True)
    serial_number_snapshot = Column(Text, nullable=True)  # As scanned; one serial per line.
    attributes_snapshot = Column(JSON, nullable=True)
    owner_id_snapshot = Column(Text, ForeignKey(f'{SCHEMA_WMS}.owners.id'), nullable=False, index=True)
    owner = relationship('Owners')


Index(
    'ix_outbound_shipment_lines_serial_number_snapshot',
    OutboundShipmentLines.product_id_snapshot,
    func.upper(OutboundShipmentLines.serial_number_snapshot),
    postgresql_where=OutboundShipmentLines.serial_number_snapshot.isnot(None),
)

# An inbound shipment, along with the lines describes the contents of a vehicle incoming.
# This could be a delivery from a supplier, a transfer, or product returned from customers.
# Can be linked to a PO. 
class InboundShipments(db.Model):
    __tablename__ = "inbound_shipments"
    __table_args__ = {'schema': SCHEMA_WMS}
    id = Column(String, unique=True, primary_key=True)
    reference = Column(String, unique=True) # User recognisable unique name
    client_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.clients.id'), nullable=False, index=True)
    type = Column(String) # Delivery, Return or Transfer?
    status = Column(String, default="OPEN")
    planned_start_at = Column(DateTime(timezone=True), nullable=True, index=True)
    planned_end_at = Column(DateTime(timezone=True), nullable=True)
    receiving_slot_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.receiving_slots.id'), nullable=True, index=True)
    indicative_quantity = Column(Integer, nullable=True)
    lines = db.relationship('InboundShipmentLine', backref='inbound_shipment')
    client = relationship("Clients", backref="inbound_shipments")
    receiving_slot = relationship("ReceivingSlots", back_populates="inbound_shipments")

class InboundShipmentLine(db.Model):
    __tablename__ = "inbound_shipment_lines"
    __table_args__ = (
        db.Index("ix_inbound_shipment_lines_container_status", "container_number", "status"),
        CheckConstraint(
            "status IN ('OPEN', 'PARTIALLY_RECEIVED', 'CLOSED', 'CANCELLED')", name="ck_inbound_shipment_lines_status"
        ),
        {'schema': SCHEMA_WMS},
    )
    id = Column(String, unique=True, primary_key=True)
    product_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.products.id'), nullable=False)
    inbound_shipment_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.inbound_shipments.id'), nullable=False)
    owner_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.owners.id'), nullable=False, index=True)
    expected_quantity = Column(Integer)
    container_number = Column(Text, nullable=True)
    status = Column(String, nullable=False, default="OPEN", server_default="OPEN")
    expected_attributes = Column(MutableDict.as_mutable(JSONB), nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    inbound_order_line_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.inbound_orderlines.id'), nullable=True)
    purchase_order_line_id = synonym("inbound_order_line_id")
    product = relationship("Products", backref="inbound_shipments")
    owner = relationship("Owners")

# An inbound order describes expected inbound stock. Purchase orders, transfer
# orders, and customer returns can share this table via the type column.
    
class InboundOrders(db.Model):
    __tablename__ = "inbound_orders"
    __table_args__ = {'schema': SCHEMA_WMS}
    id = Column(String, unique=True, primary_key=True)
    owner_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.owners.id'), nullable=False, index=True)
    type = Column(String, default="PURCHASE_ORDER", server_default="PURCHASE_ORDER", nullable=False)
    status = Column(String)
    supplier = Column(String, nullable=True)
    expected_arrival_date = Column(DateTime(timezone=True), nullable=True)
    creation_date = Column(DateTime(timezone=True), default=utc_now)
    closure_date = Column(DateTime(timezone=True), nullable=True)
    owner = relationship("Owners", backref="inbound_orders")

class InboundOrderLines(db.Model):
    __tablename__ = "inbound_orderlines"
    __table_args__ = {'schema': SCHEMA_WMS}
    id = Column(String, unique=True, primary_key=True)
    inbound_order_id = Column(String, ForeignKey(f'{SCHEMA_WMS}.inbound_orders.id'), nullable=False)
    purchase_order_id = synonym("inbound_order_id")
    product_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.products.id'), nullable=False)
    expected_quantity = Column(Integer)
    product = relationship("Products", backref="inbound_order_lines")
    inbound_order = relationship("InboundOrders", backref="inbound_order_lines")
    purchase_order = synonym("inbound_order")
    status = Column(String)

PurchaseOrders = InboundOrders
PurchaseOrderLines = InboundOrderLines


class ReceivingSlots(db.Model):
    __tablename__ = "receiving_slots"
    __table_args__ = {'schema': SCHEMA_WMS}
    id = Column(Text, primary_key=True)
    name = Column(String(255), nullable=False)
    active = Column(Boolean, nullable=False, default=True)
    sort_order = Column(Integer, nullable=False, default=0)
    inbound_shipments = relationship("InboundShipments", back_populates="receiving_slot")

# This is a reciept - a record of all the quantities recieved
class ReceiptRequests(db.Model):
    """Durable receipt results, committed atomically with the stock changes."""

    __tablename__ = "receipt_requests"
    __table_args__ = {'schema': SCHEMA_WMS}
    actor = Column(String(255), primary_key=True)
    request_key = Column(String(128), primary_key=True)
    payload_hash = Column(String(64), nullable=False)
    response = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class Receipts(db.Model):
    __tablename__= "inbound_receipts"
    __table_args__ = (
        db.Index("ix_inbound_receipts_receipt_type", "receipt_type"),
        CheckConstraint(
            "receipt_type IN ('PO', 'SHIPMENT', 'ASN', 'BLIND', 'PRODUCTION')", name="ck_inbound_receipts_receipt_type"
        ),
        {'schema': SCHEMA_WMS},
    )
    id = Column(String, unique=True, primary_key=True)
    status = Column(String, default='OPEN', nullable=False)
    received_date = Column(DateTime(timezone=True))
    product_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.products.id'), nullable=False)
    owner_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.owners.id'), nullable=False, index=True)
    quantity = Column(Integer)
    receipt_type = Column(String, nullable=False, default="BLIND", server_default="BLIND")
    received_attributes = Column(MutableDict.as_mutable(JSONB), nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    inbound_shipment_line_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.inbound_shipment_lines.id'), nullable=True)    
    inbound_shipment = relationship("InboundShipmentLine", backref="receipts")
    inbound_order_line_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.inbound_orderlines.id'), nullable=True)
    purchase_order_line_id = synonym("inbound_order_line_id")
    inbound_order_line = relationship("InboundOrderLines", backref="receipts")
    purchase_order_line = synonym("inbound_order_line")
    owner = relationship("Owners")


# received_attributes['serial_keys'] holds upper-cased serials for matching.
Index(
    'ix_inbound_receipts_serial_keys',
    Receipts.received_attributes.op('->')(text("'serial_keys'")),
    postgresql_using='gin',
    postgresql_where=Receipts.received_attributes.has_key('serial_keys'),
)


class InventoryLots(db.Model):
    __tablename__ = 'inventory_lots'
    __table_args__ = (
        UniqueConstraint('owner_id', 'product_id', 'lot_code', name='uq_inventory_lots_owner_product_lot_code'),
        {'schema': SCHEMA_WMS},
    )
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    owner_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.owners.id'), nullable=False, index=True)
    product_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.products.id'), nullable=False, index=True)
    lot_code = Column(Text, nullable=False)
    attributes = Column(MutableDict.as_mutable(JSONB), nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)
    owner = relationship("Owners", backref=backref("inventory_lots", lazy="dynamic"))
    product = relationship("Products", backref=backref("lots", lazy="dynamic"))
    inventory_rows = relationship("Inventory", back_populates="lot")

class ConditionCode(db.Model):
    __tablename__ = 'condition_codes'
    __table_args__ = (
        CheckConstraint("code ~ '^[A-Z0-9_]+$'", name='ck_condition_codes_code'),
        CheckConstraint("length(btrim(description)) > 0", name='ck_condition_codes_description'),
        {'schema': SCHEMA_WMS},
    )
    code = Column(String(30), primary_key=True)
    description = Column(Text, nullable=False)
    allocatable = Column(Boolean, nullable=False, default=False, server_default=text('false'))
    active = Column(Boolean, nullable=False, default=True, server_default=text('true'))


class Inventory(db.Model):
    __tablename__ = 'inventory'
    __table_args__ = (
        db.Index('ix_wms_inventory_product_owner', 'product_id', 'owner_id'),
        CheckConstraint(
            'serial_number IS NULL OR (length(btrim(serial_number)) BETWEEN 1 AND 50)',
            name='ck_inventory_serial_number',
        ),
        # Zero is allowed briefly before an emptied serial line is deleted.
        CheckConstraint(
            'serial_number IS NULL OR quantity BETWEEN 0 AND 1',
            name='ck_inventory_serial_quantity',
        ),
        # Printable ASCII keeps upper() matching identical in Python and PostgreSQL.
        CheckConstraint(
            r"serial_number IS NULL OR serial_number ~ '^[\x20-\x7e]+$'",
            name='ck_inventory_serial_number_ascii',
        ),
        {'schema': SCHEMA_WMS},
    )
    id = Column(BigInteger, primary_key=True)
    product_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.products.id'))  # Added this line
    owner_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.owners.id'), nullable=False, index=True)
    # Indexed (ix_wms_inventory_location_id, migration 20261108_120001): stock locks by location.
    location_id = Column(String, ForeignKey(f'{SCHEMA_WMS}.locations.id'), index=True)
    quantity = Column(BigInteger)
    lot_id = Column(BigInteger, ForeignKey(f'{SCHEMA_WMS}.inventory_lots.id'), nullable=True, index=True)
    expiry_date = Column(Date, nullable=True)
    container_id = Column(String, ForeignKey(f'{SCHEMA_WMS}.containers.id'), nullable=True, index=True)  # New FK to containers registry
    receipt_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.inbound_receipts.id'))
    last_moved = Column(DateTime(timezone=True))
    creation_date = Column(DateTime(timezone=True))
    condition_code = Column(String(30), ForeignKey(
        f'{SCHEMA_WMS}.condition_codes.code', onupdate='RESTRICT', ondelete='RESTRICT',
        name='fk_inventory_condition_code'), nullable=False, default='GOOD', server_default='GOOD', index=True)
    condition = relationship("ConditionCode")
    # A serialised unit is a quantity-1 line carrying its serial as scanned.
    serial_number = Column(Text, nullable=True)
    product = relationship("Products", backref="inventory")
    owner = relationship("Owners", backref="inventory")
    receipt = relationship("Receipts", backref="inventory")
    container = relationship("Containers", backref="inventory_rows")  # Relationship to new Containers table
    lot = relationship("InventoryLots", back_populates="inventory_rows")
    # Last move time


# A serial can be on hand once per product, ignoring case.
Index(
    'uq_inventory_product_serial',
    Inventory.product_id,
    func.upper(Inventory.serial_number),
    unique=True,
    postgresql_where=Inventory.serial_number.isnot(None),
)


class InventoryTransactionLog(db.Model):
    __tablename__ = 'inventory_transaction_log'
    __table_args__ = (
        CheckConstraint(
            "event_type IN ('INSERT', 'UPDATE', 'DELETE')",
            name='ck_inventory_transaction_log_event_type',
        ),
        db.Index('ix_inventory_transaction_log_transaction_id', 'transaction_id'),
        db.Index('ix_inventory_transaction_log_inventory_id', 'inventory_id'),
        db.Index('ix_inventory_transaction_log_changed_at', 'changed_at'),
        db.Index('ix_inventory_transaction_log_changed_by_user_id', 'changed_by_user_id'),
        db.Index('ix_inventory_transaction_log_request_id', 'request_id'),
        # Allocation retry sweep: changes to a product since a time (migration 20261121_130001).
        db.Index('ix_inventory_transaction_log_to_product_changed_at', 'to_product_id', 'changed_at'),
        {'schema': SCHEMA_WMS},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    transaction_id = Column(BigInteger, nullable=False)
    changed_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    event_type = Column(String(10), nullable=False)
    inventory_id = Column(BigInteger, nullable=False)
    completion_id = Column(BigInteger, ForeignKey('wms.work_order_completions.id'), nullable=True, index=True)

    change_type = Column(String(50), nullable=True)
    reason_code = Column(String(100), ForeignKey(f'{SCHEMA_WMS}.reason_codes.code'), nullable=True)
    changed_by_user_id = Column(BigInteger, nullable=True)
    changed_by_username = Column(String(255), nullable=True)
    change_source = Column(String(100), nullable=True)

    db_username = Column(String(255), nullable=True)
    application_name = Column(String(255), nullable=True)
    request_id = Column(String(255), nullable=True)

    from_product_id = Column(Text, nullable=True)
    to_product_id = Column(Text, nullable=True)
    from_location_id = Column(String, nullable=True)
    to_location_id = Column(String, nullable=True)
    from_container_id = Column(String, nullable=True)
    to_container_id = Column(String, nullable=True)
    from_receipt_id = Column(Text, nullable=True)
    to_receipt_id = Column(Text, nullable=True)

    from_quantity = Column(BigInteger, nullable=True)
    to_quantity = Column(BigInteger, nullable=True)
    quantity_change = Column(
        BigInteger,
        Computed("COALESCE(to_quantity, 0) - COALESCE(from_quantity, 0)", persisted=True),
    )

    old_row = Column(JSONB, nullable=True)
    new_row = Column(JSONB, nullable=True)
    # Set by the audit trigger functions: COALESCE(NEW.serial_number, OLD.serial_number)
    # of the inventory row (migration 20261108_120001). A plain column, so adding it
    # never rewrites the log; rows written before serial tracking are NULL.
    serial_number = Column(Text, nullable=True)


Index(
    'ix_inventory_transaction_log_serial_number',
    # Inserts fill to_product_id, deletes from_product_id, updates both.
    func.coalesce(InventoryTransactionLog.to_product_id, InventoryTransactionLog.from_product_id),
    func.upper(InventoryTransactionLog.serial_number),
    postgresql_where=InventoryTransactionLog.serial_number.isnot(None),
)


class CountSubmission(db.Model):
    """Durable result of a count, including a count of an empty location."""

    __tablename__ = "count_submissions"
    __table_args__ = (
        Index("ix_count_submissions_location_counted_at", "location_id", "counted_at"),
        {"schema": SCHEMA_WMS},
    )
    id = Column(String(36), primary_key=True)
    task_header_id = Column(BigInteger, ForeignKey(f"{SCHEMA_WMS}.task_header.id"), nullable=True)
    location_id = Column(Text, ForeignKey(f"{SCHEMA_WMS}.locations.id"), nullable=False)
    counted_by_user_id = Column(Integer, ForeignKey("user.id"), nullable=False)
    counted_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
    count_mode = Column(String(20), nullable=True)
    posted = Column(Boolean, nullable=True)
    result = Column(JSONB, nullable=False)


class CountResult(db.Model):
    __tablename__ = "count_results"
    __table_args__ = (
        db.Index("ix_count_results_submission_id", "submission_id"),
        db.Index("ix_count_results_task_header_id", "task_header_id"),
        db.Index("ix_count_results_location_counted_at", "location_id", "counted_at"),
        {"schema": SCHEMA_WMS},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    submission_id = Column(String(36), nullable=False)
    task_header_id = Column(BigInteger, ForeignKey(f"{SCHEMA_WMS}.task_header.id"), nullable=True)
    location_id = Column(Text, ForeignKey(f"{SCHEMA_WMS}.locations.id"), nullable=False)
    product_id = Column(Text, ForeignKey(f"{SCHEMA_WMS}.products.id"), nullable=False)
    owner_id = Column(Text, ForeignKey(f"{SCHEMA_WMS}.owners.id"), nullable=False)
    container_id = Column(String, ForeignKey(f"{SCHEMA_WMS}.containers.id"), nullable=True)
    receipt_id = Column(Text, ForeignKey(f"{SCHEMA_WMS}.inbound_receipts.id"), nullable=True)
    lot_code = Column(Text, nullable=True)
    expiry_date = Column(Date, nullable=True)
    condition_code = Column(String(30), nullable=True)  # NULL means historical/unknown.
    serial_number = Column(Text, nullable=True)  # NULL for the quantity part of a count.
    counted_quantity = Column(BigInteger, nullable=False)
    expected_quantity = Column(BigInteger, nullable=False)
    variance_quantity = Column(BigInteger, nullable=False)
    counted_by_user_id = Column(Integer, ForeignKey("user.id"), nullable=False)
    counted_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)

    task_header = relationship("TaskHeader", backref="count_results")
    location = relationship("Locations")
    product = relationship("Products")
    owner = relationship("Owners")
    container = relationship("Containers")
    receipt = relationship("Receipts")
    counted_by_user = relationship("User")

class Locations(db.Model):
    __tablename__ = 'locations'
    __table_args__ = (
        db.Index("ix_locations_location_lock_id", "location_lock_id"),
        CheckConstraint("length IS NULL OR length > 0", name="ck_locations_length_positive"),
        CheckConstraint("width IS NULL OR width > 0", name="ck_locations_width_positive"),
        CheckConstraint("height IS NULL OR height > 0", name="ck_locations_height_positive"),
        {'schema': SCHEMA_WMS},
    )
    id = Column(Text, primary_key=True)
    zone_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.zones.id'))
    zone = relationship("Zones", backref="locations")
    location_type_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.location_types.id'), nullable=False)
    location_type = relationship("LocationTypes", backref="locations")
    sort_sequence = Column(Integer)
    # Metres; x/y are the floor plane and z is elevation at the minimum corner.
    x = Column(Numeric(12, 3), nullable=True)
    y = Column(Numeric(12, 3), nullable=True)
    z = Column(Numeric(12, 3), nullable=True)
    length = Column(Numeric(12, 3), nullable=True)
    width = Column(Numeric(12, 3), nullable=True)
    height = Column(Numeric(12, 3), nullable=True)
    location_lock_id = Column(BigInteger, ForeignKey(f"{SCHEMA_WMS}.location_locks.id"), nullable=True)
    location_lock = relationship("LocationLocks", backref="locations")
    inventory = relationship("Inventory", backref="location")

class ContainerTypes(db.Model):
    __tablename__ = 'container_types'
    __table_args__ = {'schema': SCHEMA_WMS}
    id = Column(Text, primary_key=True)  # e.g. 'PALLET', 'TOTE_60L'
    name = Column(String, nullable=True)  # Human-readable name
    length = Column(Integer, nullable=True)
    width = Column(Integer, nullable=True)
    height = Column(Integer, nullable=True)
    cube = Column(BigInteger, nullable=True)  # Can be set manually or auto-calculated
    
    def calculate_cube(self):
        """Calculate and set cube from dimensions if all dimensions are present."""
        if self.length is not None and self.width is not None and self.height is not None:
            self.cube = self.length * self.width * self.height
        return self.cube
    
    @property
    def calculated_cube(self):
        """Get the cube value, calculating it from dimensions if not explicitly set."""
        if self.cube is not None:
            return self.cube
        if self.length is not None and self.width is not None and self.height is not None:
            return self.length * self.width * self.height
        return None

class Containers(db.Model):
    __tablename__ = 'containers'
    
    id = Column(String, primary_key=True)  # LPN / scanned ID
    packed_from_container_id = Column(Text, nullable=True, index=True)
    packing_close = Column(JSONB, nullable=True)
    type_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.container_types.id'), nullable=True, index=True)
    type = relationship('ContainerTypes', backref='containers')
    
    # Placement & nesting (location is derived from inventory)
    inventory_location_id = column_property(
        select(func.min(Inventory.location_id))
        .where(Inventory.container_id == id)
        .correlate_except(Inventory)
        .scalar_subquery()
    )
    inventory_location_count = column_property(
        select(func.count(func.distinct(Inventory.location_id)))
        .where(Inventory.container_id == id)
        .correlate_except(Inventory)
        .scalar_subquery()
    )
    
    parent_container_id = Column(String, ForeignKey(f'{SCHEMA_WMS}.containers.id'), nullable=True, index=True)
    parent = relationship('Containers', remote_side=[id], backref='children')
    planned_outbound_shipment_id = Column(
        String,
        ForeignKey(f'{SCHEMA_WMS}.outbound_shipments.id', ondelete='SET NULL'),
        nullable=True,
        index=True,
    )
    shipment_assignment_source = Column(String(100), nullable=True)
    shipment_assigned_at = Column(DateTime(timezone=True), nullable=True)
    version = Column(Integer, nullable=False, default=1)
    planned_outbound_shipment = relationship(
        'OutboundShipments',
        foreign_keys=[planned_outbound_shipment_id],
        back_populates='planned_containers',
    )
    
    created_at = Column(DateTime(timezone=True), default=utc_now)
    updated_at = Column(DateTime(timezone=True), onupdate=utc_now)
    
    __table_args__ = (
        CheckConstraint('parent_container_id IS NULL OR parent_container_id <> id',
                        name='ck_container_no_self_parent'),
        {'schema': SCHEMA_WMS}
    )

    @property
    def location_id(self):
        # If inventory is split across locations, return None to flag inconsistency.
        if self.inventory_location_count and self.inventory_location_count > 1:
            return None
        return self.inventory_location_id

    @property
    def is_empty(self):
        has_inventory = Inventory.query.filter_by(container_id=self.id).count() > 0
        has_children = Containers.query.filter_by(parent_container_id=self.id).count() > 0
        return not (has_inventory or has_children)

    @property
    def has_active_tasks(self):
        return TaskHeader.query.filter(
            TaskHeader.container_id == self.id,
            TaskHeader.status.in_(["ASSIGNED", "IN_PROGRESS", "IN PROGRESS"]),
        ).first() is not None

class LocationTypes(db.Model):
    __tablename__ = 'location_types'
    __table_args__ = {'schema': SCHEMA_WMS}
    id = Column(Text, primary_key=True)
    name = Column(String)
    explode_container = Column(Boolean, default = False) # If this is set, container will be lost when placed into location
    pick_from = Column(Boolean, default = True)
    replenish_from = Column(Boolean, default = True)
    ship_from = Column(Boolean, default = False, nullable=False)
    merge_inventory_entries = Column(Boolean, default = True) # If this is set, inventory entries will be merged if placed inside where possible
    allow_negative_inventory = Column(Boolean, default = False, nullable=False)

class Zones(db.Model):
    __tablename__ = 'zones'
    __table_args__ = {'schema': SCHEMA_WMS}
    id = Column(Text, primary_key=True)
    description = Column(Text)

class Areas(db.Model):
    __tablename__ = 'areas'
    __table_args__ = {'schema': SCHEMA_WMS}
    id = Column(Text, primary_key=True)
    name = Column(Text)

class AreaZones(db.Model):
    __tablename__ = 'area_zones'
    __table_args__ = {'schema': SCHEMA_WMS}
    area_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.areas.id'), primary_key=True)
    zone_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.zones.id'), primary_key=True)
    area = relationship("Areas", backref="area_zones")
    zone = relationship("Zones", backref="area_zones")

class EquipmentTypes(db.Model):
    __tablename__ = 'equipment_types'
    __table_args__ = {'schema': SCHEMA_WMS}
    id = Column(Text, primary_key=True) # immutable code e.g. FORKLIFT, TROLLEY
    name = Column(String, nullable=True)
    active = Column(Boolean, default=True)

class Equipment(db.Model):
    __tablename__ = 'equipment'
    __table_args__ = {'schema': SCHEMA_WMS}
    id = Column(Text, primary_key=True) # immutable scannable ID e.g. TROLLEY01
    equipment_type_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.equipment_types.id'), nullable=False)
    location_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.locations.id'), nullable=False)
    active = Column(Boolean, default=True)
    
    # Login state
    current_user_id = Column(Integer, ForeignKey('user.id'), nullable=True)
    logged_on_at = Column(DateTime(timezone=True), nullable=True)
    last_logged_off_at = Column(DateTime(timezone=True), nullable=True)
    
    # Timestamps
    created_at = Column(DateTime(timezone=True), default=utc_now)
    updated_at = Column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)
    
    # Relationships
    type = relationship("EquipmentTypes", backref="equipment")
    location = relationship("Locations", backref="equipment")
    current_user = relationship("User", backref="current_equipment")

    @property
    def is_empty(self):
        return Inventory.query.filter_by(container_id=self.id).count() == 0
    
class ReplenishmentTriggerLevels(db.Model):
    __tablename__ = 'replenishment_trigger_levels'
    id = Column(Integer, primary_key=True, autoincrement=True)
    location_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.locations.id'))
    item_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.products.id'))
    owner_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.owners.id'), nullable=True, index=True)
    min = Column(Integer, nullable=False, default=0)
    max = Column(Integer, nullable=False, default=10)
    owner = relationship("Owners")
    __table_args__ = (
        UniqueConstraint('location_id', 'item_id', 'owner_id', name='_location_item_owner_uc'),
        CheckConstraint('min <= max', name='ck_trigger_min_less_than_max'),
        CheckConstraint('min >= 0', name='ck_trigger_min_non_negative'),
        CheckConstraint('max >= 0', name='ck_trigger_max_non_negative'),
        {'schema': SCHEMA_WMS}
    )

class AllocationTemplates(db.Model):
    __tablename__ = 'allocation_templates'
    __table_args__ = {'schema': SCHEMA_ENGINE}
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    code = Column(Text, nullable=False, unique=True)
    description = Column(Text, nullable=True)
    usage_type = Column(Text, nullable=False, default='ANY')
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    sequences = relationship("AllocationTemplateSequences", backref="template", cascade="all, delete-orphan")

    def __repr__(self):
        return f'<AllocationTemplates {self.code}>'

    def to_dict(self, include_sequences: bool = True):
        payload = {
            'id': self.id,
            'code': self.code,
            'description': self.description,
            'usage_type': self.usage_type,
            'is_active': self.is_active,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
        }
        if include_sequences:
            payload['sequences'] = [
                step.to_dict()
                for step in sorted(self.sequences, key=lambda sequence_step: sequence_step.sequence)
            ]
        return payload

class AllocationTemplateSequences(db.Model):
    __tablename__ = 'allocation_template_sequences'
    __table_args__ = (
        UniqueConstraint('allocation_template_id', 'sequence', name='uq_allocation_template_sequences_template_sequence'),
        CheckConstraint('sequence > 0', name='ck_allocation_template_sequences_sequence_positive'),
        CheckConstraint(
            "progression_mode IN ('CONTINUE_IF_REMAINING', 'CONTINUE_IF_NO_MATCH', 'STOP_ON_MATCH')",
            name='ck_allocation_template_sequences_progression_mode'
        ),
        {'schema': SCHEMA_ENGINE}
    )
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    allocation_template_id = db.Column(
        BigInteger,
        ForeignKey(f"{SCHEMA_ENGINE}.allocation_templates.id", ondelete='CASCADE'),
        nullable=False,
    )
    sequence = Column(Integer, nullable=False)
    step_name = Column(Text, nullable=True)
    allocation_search_rule_id = Column(
        BigInteger,
        ForeignKey(f'{SCHEMA_ENGINE}.allocation_search_rules.id'),
        nullable=False,
    )
    progression_mode = Column(Text, nullable=False, default='CONTINUE_IF_REMAINING')
    must_fully_allocate = Column(Boolean, nullable=False, default=False)
    allocation_search_rule = relationship("AllocationSearchRules")

    def to_dict(self):
        rule = self.allocation_search_rule
        return {
            'id': self.id,
            'allocation_template_id': self.allocation_template_id,
            'sequence': self.sequence,
            'step_name': self.step_name,
            'allocation_search_rule_id': self.allocation_search_rule_id,
            'allocation_search_rule_code': rule.code if rule else None,
            'allocation_search_rule_description': rule.description if rule else None,
            'progression_mode': self.progression_mode,
            'must_fully_allocate': self.must_fully_allocate,
        }


class Allocations(db.Model):
    """One row per inventory reservation.
    Status is ALLOCATED, COMMITTED, RELEASED or CANCELLED
        ALLOCATED = Default and stock reserved for an order, still where it was reserved
        COMMITTED = Picked or packed: the units belong to the order and only
                    pick, pack and ship work may change the reservation
        RELEASED =  Was allocated, now deallocated but for re-allocation
        CANCELLED = Was allocated, now deallocated but not for re-allocation
    Successful shipment deletes the allocation row; outbound_shipment_lines becomes
    the durable outbound allocation history.
    """
    __tablename__ = 'allocations'
    wave_assignment_id = Column(BigInteger, ForeignKey(f'{SCHEMA_WMS}.wave_orderlines.id'), nullable=True, index=True)
    __table_args__ = (
        # Every inventory delete's FK check looks up allocations by inventory_id,
        # whatever the status (migration 20261108_120001).
        db.Index('ix_wms_allocations_inventory_id', 'inventory_id'),
        db.Index(
            'ix_wms_allocations_active_inventory_id',
            'inventory_id',
            postgresql_where=text("status IN ('ALLOCATED', 'COMMITTED')"),
        ),
        db.Index(
            'ix_wms_allocations_active_orderline_id',
            'orderline_id',
            postgresql_where=text("status IN ('ALLOCATED', 'COMMITTED')"),
        ),
        # SHIPPED is legacy only: shipping now deletes the allocation row.
        CheckConstraint(
            "status IN ('ALLOCATED', 'COMMITTED', 'RELEASED', 'CANCELLED', 'SHIPPED')",
            name='ck_allocations_status',
        ),
        # Order and replenishment allocations always point at the queue row
        # that made them; it holds the rules a release reopens it with
        # (migration 20261121_120001). Short-pick holds have no order line.
        CheckConstraint(
            "allocation_queue_id IS NOT NULL "
            "OR (orderline_id IS NULL AND upper(coalesce(allocation_type, '')) <> 'REPLENISHMENT')",
            name='ck_allocations_queue_link',
        ),
        {'schema': SCHEMA_WMS},
    )
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    allocation_type = Column(String, nullable=True)
    inventory_id = Column(BigInteger, ForeignKey(f'{SCHEMA_WMS}.inventory.id'), nullable=False)
    inventory = relationship('Inventory', backref='allocations')
    quantity = Column(Integer, nullable=False)
    # Deprecated: COMMITTED status replaced it (migration 20261113_120001).
    # Unused by the application; a later release drops the column.
    picked_at = Column(DateTime(timezone=True), nullable=True)
    allocation_date = Column(DateTime(timezone=True), default=utc_now)
    status = Column(String, nullable=False, default='ALLOCATED')
    created_by = Column(Integer, ForeignKey('user.id'), nullable=True)
    created_by_user = relationship('User', backref='created_allocations')
    last_updated = Column(DateTime(timezone=True), onupdate=utc_now)
    move_type = Column(String, nullable=True)
    allocation_queue_id = Column(BigInteger, ForeignKey(f'{SCHEMA_WMS}.allocation_queue.id'), nullable=True)
    allocation_queue = relationship('AllocationQueue', backref='allocations')
    orderline_id = Column(String, ForeignKey(f'{SCHEMA_WMS}.orderlines.id'), nullable=True)
    orderline = relationship('Orderlines', backref='allocations')

class AllocationQueue(db.Model):
    """
    One request per assignment, unassigned order line, or replenishment demand.
        UNPROCESSED = unprocessed, PROCESSING = processing, COMPLETED = closed.
    """
    __tablename__ = "allocation_queue"

    wave_assignment_id = Column(BigInteger, ForeignKey(f'{SCHEMA_WMS}.wave_orderlines.id'), nullable=True, index=True)
    id            = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    product_id = db.Column(db.Text, db.ForeignKey(f'{SCHEMA_WMS}.products.id'), nullable=False)
    owner_id = db.Column(db.Text, db.ForeignKey(f'{SCHEMA_WMS}.owners.id'), nullable=False, index=True)
    requested_quantity = db.Column(db.Integer, nullable=False)
    to_location_id = Column(Text, ForeignKey(f'{SCHEMA_WMS}.locations.id'), nullable=True) # For replenishment allocations mostly
    allocation_template_id = db.Column(BigInteger, db.ForeignKey(f"{SCHEMA_ENGINE}.allocation_templates.id"))
    allocation_template = relationship("AllocationTemplates")
    allocation_type = db.Column(db.Text, nullable=True)
    priority      = db.Column(db.SmallInteger, default=30)
    status        = db.Column(db.Enum(QueueStatus, name="allocation_queue_status_enum", native_enum=False), default=QueueStatus.UNPROCESSED, index=True)
    created_at    = db.Column(db.DateTime(timezone=True), default=utc_now)
    attempt_count = db.Column(db.Integer, nullable=False, default=0, server_default=text("0"))
    last_attempt_at = db.Column(db.DateTime(timezone=True), nullable=True)
    log           = db.Column(db.Text, nullable=True)
    orderline_id  = db.Column(db.String, db.ForeignKey(f'{SCHEMA_WMS}.orderlines.id'), nullable=True)
    orderline     = db.relationship("Orderlines", backref="allocation_queue_rows")
    owner         = db.relationship("Owners")
    __table_args__ = (
        db.Index('ix_allocation_queue_status_priority', 'status', 'priority'),
        # Serves the allocator's order: priority, new demand before retries, age.
        db.Index(
            'ix_wms_allocation_queue_pending_priority_created',
            'priority',
            text('(attempt_count > 0)'),
            'created_at',
            postgresql_where=text(
                "orderline_id IS NOT NULL AND status = 'UNPROCESSED'"
            ),
        ),
        db.Index(
            'uq_wms_allocation_queue_active_orderline',
            'orderline_id',
            unique=True,
            postgresql_where=text(
                "orderline_id IS NOT NULL AND wave_assignment_id IS NULL AND status IN ('UNPROCESSED', 'PROCESSING', 'FAILED')"
            ),
        ),
        db.Index(
            'uq_wms_allocation_queue_active_assignment',
            'wave_assignment_id', unique=True,
            postgresql_where=text(
                "wave_assignment_id IS NOT NULL AND status IN ('UNPROCESSED', 'PROCESSING', 'FAILED')"
            ),
        ),
        db.Index(
            'uq_wms_allocation_queue_active_replenishment_demand',
            'product_id',
            'owner_id',
            'to_location_id',
            unique=True,
            postgresql_where=text(
                "orderline_id IS NULL AND allocation_type = 'REPLENISHMENT' "
                "AND status IN ('UNPROCESSED', 'PROCESSING', 'FAILED')"
            ),
        ),
        {'schema': SCHEMA_WMS}
    )


class WaveStrategies(db.Model):
    """Defines how a wave is actioned (execution); wave profiles define selection only."""
    __tablename__ = 'wave_strategies'
    __table_args__ = {'schema': SCHEMA_WMS}
    id = Column(String(100), primary_key=True)
    description = Column(Text)
    active = Column(Boolean, default=True)
    created_by = Column(Integer, ForeignKey('user.id'))
    created_at = Column(DateTime(timezone=True), default=utc_now)
    updated_at = Column(DateTime(timezone=True), onupdate=utc_now)

    creator = relationship('User', backref='wave_strategies')


class WaveProfiles(db.Model):
    __tablename__ = 'wave_profiles'
    __table_args__ = {'schema': SCHEMA_WMS}
    id = Column(String(100), primary_key=True)
    name = Column(String(255))
    description = Column(Text)
    # SELECT over wave_candidates returning orderline_id and optional quantity.
    # Omitting quantity selects each matching line's full available balance.
    filter_sql = Column(Text)
    active = Column(Boolean, default=True)
    wave_strategy_id = Column(String(100), ForeignKey(f'{SCHEMA_WMS}.wave_strategies.id'), nullable=False)
    # Steps new waves take by themselves (Web.engine.waves.automation).
    auto_allocate = Column(Boolean, nullable=False, default=False, server_default=text('false'))
    auto_cluster = Column(Boolean, nullable=False, default=False, server_default=text('false'))
    auto_release = Column(Boolean, nullable=False, default=False, server_default=text('false'))
    created_by = Column(Integer, ForeignKey('user.id'))
    created_at = Column(DateTime(timezone=True), default=utc_now)
    updated_at = Column(DateTime(timezone=True), onupdate=utc_now)

    wave_strategy = relationship('WaveStrategies', backref='wave_profiles')
    creator = relationship('User', backref='wave_profiles')


class Waves(db.Model):
    __tablename__ = 'waves'
    __table_args__ = (
        Index('uq_waves_name_ci', text('lower(btrim(name))'), unique=True),
        {'schema': SCHEMA_WMS},
    )
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    name = Column(Text)
    # NOTE: status is a derived label maintained by engine.lifecycle.service. It is
    # cached on the row so it can be filtered/sorted/displayed cheaply, but the
    # source of truth is the operational state (allocations, tasks, shipments) plus
    # the explicit released_at / cancelled_at / clustering_requested_at flags below.
    status = Column(String, default='CREATED', index=True)
    priority = Column(Integer, default=0)
    # Copied from the profile at creation: queue orders for allocation when they are
    # added, then request clustering and release as soon as the wave allows it.
    auto_allocate = Column(Boolean, default=False)
    auto_cluster = Column(Boolean, nullable=False, default=False, server_default=text('false'))
    auto_release = Column(Boolean, nullable=False, default=False, server_default=text('false'))
    wave_profile_id = Column(String(100), ForeignKey(f'{SCHEMA_WMS}.wave_profiles.id'), nullable=True)
    wave_strategy_id = Column(String(100), ForeignKey(f'{SCHEMA_WMS}.wave_strategies.id'), nullable=False)  # Snapshot at creation
    created_by = Column(Integer, ForeignKey('user.id'))
    created_at = Column(DateTime(timezone=True), default=utc_now)
    updated_at = Column(DateTime(timezone=True), onupdate=utc_now)
    released_at = Column(DateTime(timezone=True), nullable=True)
    cancelled_at = Column(DateTime(timezone=True), nullable=True)
    clustering_requested_at = Column(DateTime(timezone=True), nullable=True)
    closed_at = Column(DateTime(timezone=True), nullable=True)
    close_reason = Column(Text, nullable=True)

    wave_profile = relationship('WaveProfiles', backref='waves')
    wave_strategy = relationship('WaveStrategies', backref='waves')
    creator = relationship('User', backref='waves')

class WaveOrderlines(db.Model):
    """The quantity of an order line committed to one wave."""
    __tablename__ = 'wave_orderlines'
    __table_args__ = (
        UniqueConstraint('wave_id', 'orderline_id', name='uq_wave_orderlines_wave_line'),
        CheckConstraint('quantity >= 0', name='ck_wave_assignment_nonnegative'),
        db.Index('ix_wave_orderlines_orderline_id', 'orderline_id'),
        {'schema': SCHEMA_WMS},
    )
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    wave_id = Column(BigInteger, ForeignKey(f'{SCHEMA_WMS}.waves.id'), nullable=False)
    orderline_id = Column(String, ForeignKey(f'{SCHEMA_WMS}.orderlines.id'), nullable=False)
    quantity = Column(Integer, nullable=False)
    version = Column(Integer, nullable=False, default=1, server_default=text('1'))
    settled_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    wave = relationship('Waves', backref='assignments')
    orderline = relationship('Orderlines', backref='wave_assignments')

class PageFolders(db.Model):
    __tablename__ = 'page_folders'
    __table_args__ = {'schema': SCHEMA_ENGINE}
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    name = Column(String, unique=True)
    weight = Column(BigInteger, default=99)
    icon = Column(String, default="mdi-checkbox-blank-circle-outline")
    parent_id = Column(BigInteger, ForeignKey(f'{SCHEMA_ENGINE}.page_folders.id'), nullable=True)
    parent = relationship('PageFolders', remote_side=[id], backref=backref('children', lazy='dynamic'))

class Pages(db.Model):
    __tablename__ = 'pages'
    __table_args__ = {'schema': SCHEMA_ENGINE}
    id = Column(BigInteger, primary_key=True)
    name = Column(String, unique=True)
    alias = Column(String)
    weight = Column(BigInteger, default=99)
    folder_id = Column(BigInteger, ForeignKey(f'{SCHEMA_ENGINE}.page_folders.id'))
    active = Column(Boolean, default=True)
    type = Column(Text, default="Classic")
    visible_on_menu = Column(Boolean, default=True)
    roles = relationship('Role', secondary=f'{SCHEMA_ENGINE}.page_permissions',
                         backref=backref('pages', lazy='dynamic'))
    
class PageVersions(db.Model):
    __tablename__ = 'page_versions'
    __table_args__ = (
        db.Index(
            'uq_engine_page_versions_live_page',
            'page_id',
            unique=True,
            postgresql_where=text('live_version IS TRUE'),
        ),
        {'schema': SCHEMA_ENGINE},
    )
    id = Column(BigInteger, primary_key=True)
    page_id = Column(BigInteger, ForeignKey(f'{SCHEMA_ENGINE}.pages.id'))
    version = Column(Text)
    data = Column(JSON)
    live_version = Column(Boolean)


class PageViews(db.Model):
    __tablename__ = 'page_views'
    __table_args__ = (
        CheckConstraint("scope IN ('GLOBAL', 'USER')", name='ck_page_views_scope'),
        CheckConstraint(
            "(scope = 'GLOBAL' AND owner_user_id IS NULL) OR (scope = 'USER' AND owner_user_id IS NOT NULL)",
            name='ck_page_views_scope_owner',
        ),
        {'schema': SCHEMA_ENGINE},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    page_id = Column(BigInteger, ForeignKey(f'{SCHEMA_ENGINE}.pages.id'), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    scope = Column(String(16), nullable=False, default='USER')
    owner_user_id = Column(Integer, ForeignKey('user.id'), nullable=True, index=True)
    is_default = Column(Boolean, nullable=False, default=False)
    state_json = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)

    page = relationship('Pages', backref=backref('views', lazy='dynamic'))
    owner = relationship('User', backref=backref('page_views', lazy='dynamic'))


class PagePermissions(db.Model):
    __tablename__ = 'page_permissions'
    __table_args__ = {'schema': SCHEMA_ENGINE}
    id = Column(BigInteger, primary_key=True)
    page_id = Column(BigInteger, ForeignKey(f'{SCHEMA_ENGINE}.pages.id'))
    role_id = Column(Integer(), ForeignKey('role.id'))

class HandsetProcessCategory(db.Model):
    __tablename__ = 'handset_process_categories'
    __table_args__ = {'schema': SCHEMA_ENGINE}
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    name = Column(String, nullable=False, unique=True)
    sort_order = Column(Integer, default=0)


class HandsetProcesses(db.Model):
    __tablename__ = 'handset_processes'
    __table_args__ = {'schema': SCHEMA_ENGINE}
    id = Column(BigInteger, primary_key=True)
    name = Column(String)
    default_menu_path = Column('handset_path', String)
    handset_path = synonym('default_menu_path')
    description = Column(String)
    script_location = Column(String)
    active = Column(Boolean)
    settings = Column(JSON)
    is_template = Column(Boolean, default=False)
    category = Column(String, index=True)
    
    # Stable identifier for process composition (e.g. "inbound.receivePO")
    process_key = Column(String, unique=True, nullable=True, index=True)
    
    # If True, process is callable but hidden from handset menu
    is_library = Column(Boolean, default=False)


class HandsetProcessInstalls(db.Model):
    """
    A concrete "installed" handset menu item (button) which points at a process definition.
    This allows the same process definition to be installed multiple times with different
    menu paths, display names, and settings.
    """
    __tablename__ = 'handset_process_installs'
    __table_args__ = {'schema': SCHEMA_ENGINE}

    id = Column(BigInteger, primary_key=True, autoincrement=True)

    # FK to the process definition
    process_id = Column(
        BigInteger,
        ForeignKey(f'{SCHEMA_ENGINE}.handset_processes.id'),
        nullable=False,
        index=True
    )

    # Menu placement & label
    menu_path = Column(String, nullable=True, index=True)
    display_name = Column(String, nullable=False)
    sort_order = Column(Integer, default=0)

    # Install state
    active = Column(Boolean, default=True)

    # Per-install settings (same shape as legacy process.settings)
    settings = Column(JSON, nullable=True)

    # Relationships
    process = relationship('HandsetProcesses', backref=backref('installs', lazy='dynamic'))
    roles = relationship(
        'Role',
        secondary=f'{SCHEMA_ENGINE}.roles_handset_process_installs',
        backref=backref('handset_process_installs', lazy='dynamic')
    )


class HandsetProcessInstallRoles(db.Model):
    __tablename__ = 'roles_handset_process_installs'
    __table_args__ = {'schema': SCHEMA_ENGINE}

    id = Column(Integer(), primary_key=True)
    install_id = Column(
        'install_id',
        Integer(),
        ForeignKey(f'{SCHEMA_ENGINE}.handset_process_installs.id')
    )
    role_id = Column('role_id', Integer(), ForeignKey('role.id'))


class AutomationTriggers(db.Model):
    __tablename__ = 'automation_triggers'
    __table_args__ = {'schema': SCHEMA_ENGINE}
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    table = Column(String)
    trigger_function_start = Column(String)
    trigger_function_end = Column(String)
    trigger_function_parameters = Column(String)
    name = Column(String)
    description = Column(String)
    display_weight = Column(String)
    trigger_name = Column(String, unique=True)
    table_name = Column(String)
    timing = Column(String, default="AFTER")
    events = Column(String, default="INSERT,UPDATE")
    enabled = Column(Boolean, default=False)
    updated_at = Column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)

class AutomationFunctions(db.Model):
    __tablename__ = 'automation_functions'
    __table_args__ = {'schema': SCHEMA_ENGINE}
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    name = Column(String)
    function_name = Column(String, unique=True)
    description = Column(String)
    trigger_id = Column(BigInteger, ForeignKey(f'{SCHEMA_ENGINE}.automation_triggers.id'))
    trigger = relationship('AutomationTriggers', backref='automation_functions')
    gpt_prompt = Column(String)
    gpt_response_description = Column(String)
    gpt_status = Column(String, default='None')
    sql = Column(String)
    status = Column(String)
    active = Column(Boolean, default=False)
    library = Column(Boolean, default=False)
    display_sequence = Column(Integer)

class EnvironmentSyncProfile(db.Model):
    __tablename__ = 'environment_sync_profiles'
    __table_args__ = {'schema': SCHEMA_ENGINE}
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(255), nullable=False, unique=True)
    profile_json = db.Column(db.JSON, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utc_now)
    updated_at = db.Column(db.DateTime(timezone=True), default=utc_now, onupdate=utc_now)
    
    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'profile_json': self.profile_json,
            'created_at': self.created_at.isoformat(),
            'updated_at': self.updated_at.isoformat()
        }

# --- Task Management Models ---
from datetime import datetime
from sqlalchemy import Column, Integer, String, Text, Boolean, DateTime, ForeignKey, Numeric, BigInteger
from sqlalchemy.orm import relationship

class TaskHeader(db.Model):
    __tablename__ = "task_header"

    wave_id = Column(BigInteger, ForeignKey(f'{SCHEMA_WMS}.waves.id'), nullable=True, index=True)

    id              = db.Column(db.BigInteger, primary_key=True, autoincrement=True)

    # --- classification ------------------------------------------------------
    task_type       = db.Column(db.String(20),  nullable=False)     # PICK, REPLEN, COUNT …
    reference       = db.Column(db.Text)
    task_subtype    = db.Column(db.String(50), nullable=True)       # e.g. ORDER_PICK, CONTAINER_PICK

    # --- status & timing -----------------------------------------------------
    status          = db.Column(db.String(15),  nullable=False, default="PLANNED")
    priority        = db.Column(db.SmallInteger, default=50)

    creation_date   = db.Column(db.DateTime(timezone=True), default=utc_now)
    notes           = db.Column(db.Text)
    
    # --- Container assignment for clustered picking ---
    container_id    = db.Column(db.String, db.ForeignKey(f'{SCHEMA_WMS}.containers.id'), nullable=True)  # Physical container LPN for this task
    container       = relationship("Containers", backref="task_headers")

    # --- Add the user_id column ---
    user_id         = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True) # Added nullable=True for tasks potentially not assigned
    equipment_id    = db.Column(db.Text, db.ForeignKey(f'{SCHEMA_WMS}.equipment.id'), nullable=True) # Link to the trolley/equipment used
    assigned_at     = db.Column(db.DateTime(timezone=True), nullable=True) # Optional: Track assignment time
    completed_at    = db.Column(db.DateTime(timezone=True), nullable=True) # Optional: Track completion time

    # Optional: Relationship back to User and Equipment models
    user = relationship("User", backref="assigned_tasks")
    equipment = relationship("Equipment", backref="task_headers")
    # --- End of additions ---

    __table_args__ = (
        db.Index('ix_task_header_status_priority', 'status', 'priority'),
        db.Index('ix_task_header_equipment_id', 'equipment_id'),
        db.Index('ix_task_header_user_id', 'user_id'),
        db.Index('ix_task_header_container_id', 'container_id'),
        CheckConstraint(
            "status <> 'COMPLETE' OR completed_at IS NOT NULL",
            name='ck_task_header_complete_requires_completed_at',
        ),
        {'schema': SCHEMA_WMS}
    )

    # Relationship to details
    details = relationship("TaskDetail", backref="header", cascade="all, delete-orphan")

    def __repr__(self):
        return f'<TaskHeader {self.id} ({self.task_type})>'


class TaskDetail(db.Model):
    __tablename__ = "task_detail"

    wave_assignment_id = Column(BigInteger, ForeignKey(f'{SCHEMA_WMS}.wave_orderlines.id'), nullable=True, index=True)
    id                 = db.Column(db.BigInteger, primary_key=True, autoincrement=True)
    task_header_id     = db.Column(
                             db.BigInteger,
                             db.ForeignKey(f'{SCHEMA_WMS}.task_header.id'),
                             nullable=False
                         )

    sequence           = db.Column(db.Integer)            # travel path order
    status             = db.Column(db.String(15), default="PLANNED")   # renamed from step_status

    # --- WHAT is moving ------------------------------------------------------
    product_id         = db.Column(db.Text,    db.ForeignKey(f'{SCHEMA_WMS}.products.id'))
    planned_quantity   = db.Column(db.Numeric(12, 4))
    actual_quantity    = db.Column(db.Numeric(12, 4))
    allocation_id      = db.Column(db.BigInteger, db.ForeignKey(f'{SCHEMA_WMS}.allocations.id'))
        # PO lineage can be traced via allocation → inventory → receipt → PO line.

    # --- WHERE from / to -----------------------------------------------------
    from_location_id   = db.Column(db.Text, db.ForeignKey(f'{SCHEMA_WMS}.locations.id'))
    to_location_id     = db.Column(db.Text, db.ForeignKey(f'{SCHEMA_WMS}.locations.id'))
    from_container_id  = db.Column(db.String, db.ForeignKey(f'{SCHEMA_WMS}.containers.id'), nullable=True)
    to_container_id    = db.Column(db.String, db.ForeignKey(f'{SCHEMA_WMS}.containers.id'), nullable=True)

    orderline_id       = db.Column(db.String, db.ForeignKey(f'{SCHEMA_WMS}.orderlines.id'))
    reallocated_from_task_detail_id = db.Column(
        db.BigInteger,
        db.ForeignKey(f'{SCHEMA_WMS}.task_detail.id'),
        nullable=True,
        index=True,
    )

    # Relationships (optional but helpful)
    product = relationship("Products")
    allocation = relationship("Allocations")
    from_location = relationship("Locations", foreign_keys=[from_location_id])
    to_location = relationship("Locations", foreign_keys=[to_location_id])
    from_container = relationship("Containers", foreign_keys=[from_container_id])
    to_container = relationship("Containers", foreign_keys=[to_container_id])
    orderline = relationship("Orderlines")
    reallocated_from = relationship(
        "TaskDetail",
        remote_side=[id],
        foreign_keys=[reallocated_from_task_detail_id],
        backref="reallocation_details",
    )

    __table_args__ = (
        db.UniqueConstraint('task_header_id', 'sequence', name='uq_task_header_seq'),
        db.Index('ix_wms_task_detail_allocation_id', 'allocation_id'),
        db.Index('ix_wms_task_detail_orderline_id', 'orderline_id'),
        CheckConstraint(
            "status <> 'COMPLETE' OR actual_quantity IS NOT NULL",
            name='ck_task_detail_complete_requires_actual_quantity',
        ),
        {'schema': SCHEMA_WMS}
    )

    def __repr__(self):
        return f'<TaskDetail {self.id} (Header: {self.task_header_id}, Seq: {self.sequence})>'

class GlobalSettings(db.Model):
    __tablename__ = 'global_settings'
    __table_args__ = {'schema': SCHEMA_ENGINE}
    id = Column(Integer, primary_key=True)
    key = Column(String(100), nullable=False, unique=True)  # Configuration key (e.g., 'openai_api_key')
    value = Column(Text, nullable=True)  # Configuration value
    description = Column(Text, nullable=True)  # Description of what this configuration does
    created_at = Column(DateTime(timezone=True), default=utc_now)
    updated_at = Column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)
    
    def __repr__(self):
        return f'<GlobalSettings {self.key}>'

class AgentLog(db.Model):
    """One step of an agent conversation: a model call with its lookups, or a change the user approved."""

    __tablename__ = 'agent_log'
    __table_args__ = (
        Index('ix_agent_log_conversation', 'conversation_id', 'id'),
        Index('ix_agent_log_started_at', 'started_at'),
        {'schema': SCHEMA_ENGINE},
    )
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    conversation_id = Column(String(64), nullable=False)
    run_id = Column(String(64))
    page_name = Column(Text, nullable=False)
    # The agent that asked, when it was not a person.
    asked_by = Column(Text)
    # Not a foreign key, so an account can still be deleted.
    user_id = Column(BigInteger, nullable=False)
    event = Column(String(20), nullable=False)
    # A row is written before the model is called, so a step that never came back stays WORKING.
    status = Column(String(20), nullable=False)
    model = Column(Text)
    request = Column(Text)
    reply = Column(Text)
    calls = Column(JSONB)
    error = Column(Text)
    tokens = Column(BigInteger)
    started_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now())
    finished_at = Column(DateTime(timezone=True))


class AgentConversation(db.Model):
    """One person's saved conversation with an agent page. Only that person can open it."""

    __tablename__ = 'agent_conversations'
    __table_args__ = (
        Index('ix_agent_conversations_owner', 'user_id', 'page_name', 'updated_at'),
        {'schema': SCHEMA_ENGINE},
    )
    id = Column(String(64), primary_key=True)
    page_name = Column(Text, nullable=False)
    user_id = Column(BigInteger, nullable=False)
    title = Column(Text, nullable=False)
    asked_by = Column(Text)
    params = Column(JSONB, nullable=False)
    state = Column(JSONB, nullable=False)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now())


class DeploymentHistory(db.Model):
    """Immutable record of install, upgrade, and restore outcomes."""

    __tablename__ = 'deployment_history'
    __table_args__ = (
        db.Index('ix_deployment_history_finished_at', 'finished_at'),
        {'schema': SCHEMA_ENGINE},
    )
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    operation = Column(String(32), nullable=False)
    status = Column(String(32), nullable=False)
    from_version = Column(String(64), nullable=True)
    target_version = Column(String(64), nullable=False)
    schema_version = Column(String(64), nullable=True)
    page_catalog_version = Column(String(64), nullable=True)
    process_catalog_version = Column(String(64), nullable=True)
    engine_catalog_version = Column(String(64), nullable=True)
    backup_file = Column(Text, nullable=True)
    detail = Column(Text, nullable=True)
    finished_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

class EngineSetupCatalogState(db.Model):
    """Last source-controlled engine catalog value applied to a managed item."""

    __tablename__ = 'engine_setup_catalog_state'
    __table_args__ = {'schema': SCHEMA_ENGINE}
    item_type = Column(String(32), primary_key=True)
    item_key = Column(Text, primary_key=True)
    catalog_version = Column(String(64), nullable=False)
    metadata_hash = Column(String(71), nullable=False)
    applied_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

class APIKey(db.Model):
    __tablename__ = 'api_keys'
    __table_args__ = {'schema': SCHEMA_ENGINE}
    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False, unique=True) # User-friendly name for the key, must be unique
    key_hash = Column(String(255), unique=True, nullable=False) # Store a hash of the key
    created_at = Column(DateTime(timezone=True), default=utc_now)
    last_used_at = Column(DateTime(timezone=True), nullable=True)
    is_active = Column(Boolean, default=True)
    description = Column(Text, nullable=True)
    # NULL preserves existing keys. An empty list grants no capabilities.
    scopes = Column(JSON().with_variant(JSONB(), "postgresql"), nullable=True)
    client_ids = Column(JSON().with_variant(JSONB(), "postgresql"), nullable=True)
    owner_ids = Column(JSON().with_variant(JSONB(), "postgresql"), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=True)

    def __repr__(self):
        return f'<APIKey {self.name}>'


class APIRequest(db.Model):
    """Idempotent command results committed in the business transaction."""

    __tablename__ = "api_requests"
    __table_args__ = {"schema": SCHEMA_ENGINE}
    actor = Column(String(255), primary_key=True)
    operation = Column(String(160), primary_key=True)
    request_key = Column(String(128), primary_key=True)
    payload_hash = Column(String(64), nullable=False)
    response = Column(JSONB, nullable=True)
    status_code = Column(Integer, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())


class WarehouseEvent(db.Model):
    """Versioned, transactional integration outcomes; never application logs."""

    __tablename__ = "warehouse_events"
    __table_args__ = (
        Index("ix_warehouse_events_cursor", "transaction_id", "id"),
        Index("ix_warehouse_events_resource", "resource", "resource_id"),
        {"schema": SCHEMA_ENGINE},
    )
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    transaction_id = Column(BigInteger, nullable=False)
    event_type = Column(String(100), nullable=False)
    resource = Column(String(80), nullable=False)
    resource_id = Column(Text, nullable=False)
    schema_version = Column(Integer, nullable=False, server_default=text("1"))
    occurred_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    client_id = Column(Text, nullable=True)
    owner_id = Column(Text, nullable=True)
    payload = Column(JSONB, nullable=False)


class InventorySnapshot(db.Model):
    """Immutable reconciliation snapshot, paged without reading changing stock."""

    __tablename__ = "inventory_snapshots"
    __table_args__ = {"schema": SCHEMA_ENGINE}
    id = Column(String(36), primary_key=True)
    actor = Column(String(255), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    filters = Column(JSONB, nullable=False)
    event_cursor = Column(String(128), nullable=False)
    row_count = Column(Integer, nullable=False)
    rows = Column(JSONB, nullable=False)

class AICodeMemory(db.Model):
    """
    Stores learned bug patterns and fixes from AI code generation sessions.
    Used to prevent recurring bugs by injecting known issues into future prompts.
    """
    __tablename__ = 'ai_code_memories'
    __table_args__ = {'schema': SCHEMA_ENGINE}
    id = Column(Integer, primary_key=True)
    title = Column(String(200), nullable=False)  # Short description (e.g., "Missing .get() on API response")
    description = Column(Text, nullable=False)  # Full lesson with context and fix
    source = Column(String(50), nullable=False, default='user')  # 'validator', 'critic', 'user'
    active = Column(Boolean, default=True, nullable=False)  # Can be disabled without deletion
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    def __repr__(self):
        return f'<AICodeMemory {self.id}: {self.title}>'

    def to_dict(self):
        return {
            'id': self.id,
            'title': self.title,
            'description': self.description,
            'source': self.source,
            'active': self.active,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None
        }

class SequenceRegistry(db.Model):
    """
    Registry for Postgres SEQUENCE objects with formatting configuration.
    Provides safe access to sequences for generating IDs like LPNs, packages, shipments.
    """
    __tablename__ = 'sequence_registry'
    __table_args__ = (
        UniqueConstraint('code', name='uq_sequence_registry_code'),
        UniqueConstraint('db_schema', 'db_sequence_name', name='uq_sequence_registry_db_seq'),
        CheckConstraint('increment_by != 0', name='ck_sequence_registry_increment_nonzero'),
        CheckConstraint('pad_width >= 0', name='ck_sequence_registry_pad_width_nonneg'),
        CheckConstraint('length(pad_char) = 1', name='ck_sequence_registry_pad_char_len'),
        CheckConstraint('min_value IS NULL OR max_value IS NULL OR min_value <= max_value',
                       name='ck_sequence_registry_min_max'),
        {'schema': SCHEMA_ENGINE}
    )

    # Identity
    id = Column(BigInteger, primary_key=True)
    code = Column(Text, nullable=False, unique=True, index=True)
    db_schema = Column(Text, nullable=False, default='engine')
    db_sequence_name = Column(Text, nullable=False)
    description = Column(Text, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True, index=True)

    # Sequence parameters
    start_value = Column(BigInteger, nullable=False)
    increment_by = Column(BigInteger, nullable=False, default=1)
    min_value = Column(BigInteger, nullable=True)
    max_value = Column(BigInteger, nullable=True)
    cycle = Column(Boolean, nullable=False, default=False)

    # Formatting fields
    prefix = Column(Text, nullable=False, default='')
    suffix = Column(Text, nullable=False, default='')
    pad_width = Column(Integer, nullable=False, default=0)
    pad_char = Column(String(1), nullable=False, default='0')

    # Audit
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    def __repr__(self):
        return f'<SequenceRegistry {self.code}>'

    def to_dict(self):
        return {
            'id': self.id,
            'code': self.code,
            'db_schema': self.db_schema,
            'db_sequence_name': self.db_sequence_name,
            'description': self.description,
            'is_active': self.is_active,
            'start_value': self.start_value,
            'increment_by': self.increment_by,
            'min_value': self.min_value,
            'max_value': self.max_value,
            'cycle': self.cycle,
            'prefix': self.prefix,
            'suffix': self.suffix,
            'pad_width': self.pad_width,
            'pad_char': self.pad_char,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None
        }


class DataLayout(db.Model):
    """What the columns of an import or export file mean, set up by users."""
    __tablename__ = 'data_layouts'
    __table_args__ = (
        CheckConstraint("direction IN ('IMPORT', 'EXPORT')", name='ck_data_layouts_direction'),
        CheckConstraint("mode IN ('ADD', 'UPDATE', 'ADD_UPDATE')", name='ck_data_layouts_mode'),
        CheckConstraint("file_format IN ('xlsx', 'csv')", name='ck_data_layouts_file_format'),
        CheckConstraint("date_order IN ('DMY', 'MDY', 'YMD')", name='ck_data_layouts_date_order'),
        CheckConstraint('heading_row >= 0 AND heading_row <= 50', name='ck_data_layouts_heading_row'),
        {'schema': SCHEMA_ENGINE},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    name = Column(Text, nullable=False, unique=True)
    direction = Column(Text, nullable=False)
    # A record type (Web.data_exchange.record_types) or, for exports, a table page.
    source = Column(Text, nullable=False, index=True)
    is_standard = Column(Boolean, nullable=False, default=False)
    active = Column(Boolean, nullable=False, default=True)
    file_format = Column(Text, nullable=False, default='xlsx')
    date_order = Column(Text, nullable=False, default='DMY')
    # Import only.
    mode = Column(Text, nullable=False, default='ADD_UPDATE')
    heading_row = Column(Integer, nullable=False, default=1)
    all_or_nothing = Column(Boolean, nullable=False, default=False)
    file_headings = Column(JSONB, nullable=True)
    notes = Column(Text, nullable=True)
    created_by = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    columns = relationship('DataLayoutColumn', order_by='DataLayoutColumn.position, DataLayoutColumn.id',
                           cascade='all, delete-orphan', passive_deletes=True)


class DataLayoutColumn(db.Model):
    __tablename__ = 'data_layout_columns'
    __table_args__ = ({'schema': SCHEMA_ENGINE},)

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    layout_id = Column(BigInteger, ForeignKey(f'{SCHEMA_ENGINE}.data_layouts.id', ondelete='CASCADE'),
                       nullable=False, index=True)
    position = Column(Integer, nullable=False)
    # The field it fills (import) or the page column it shows (export); NULL is fixed text.
    field = Column(Text, nullable=True)
    heading = Column(Text, nullable=True)
    used = Column(Boolean, nullable=False, default=True)
    default_value = Column(Text, nullable=True)
    value_map = Column(Text, nullable=True)


class DataRun(db.Model):
    """One imported file: checked first, then loaded."""
    __tablename__ = 'data_runs'
    __table_args__ = (
        CheckConstraint("status IN ('CHECKED', 'LOADED', 'PART_LOADED', 'DISCARDED')", name='ck_data_runs_status'),
        {'schema': SCHEMA_ENGINE},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    layout_id = Column(BigInteger, ForeignKey(f'{SCHEMA_ENGINE}.data_layouts.id', ondelete='SET NULL'), nullable=True)
    layout_name = Column(Text, nullable=False)
    source = Column(Text, nullable=False)
    file_name = Column(Text, nullable=False)
    file_hash = Column(Text, nullable=False, index=True)
    headings = Column(JSONB, nullable=False)
    mode = Column(Text, nullable=False)
    all_or_nothing = Column(Boolean, nullable=False, default=False)
    status = Column(Text, nullable=False, default='CHECKED')
    ready_count = Column(Integer, nullable=False, default=0)
    loaded_count = Column(Integer, nullable=False, default=0)
    skipped_count = Column(Integer, nullable=False, default=0)
    problem_count = Column(Integer, nullable=False, default=0)
    notes = Column(Text, nullable=True)
    created_by = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False, index=True)
    loaded_by = Column(Text, nullable=True)
    loaded_at = Column(DateTime(timezone=True), nullable=True)


class DataRunRecord(db.Model):
    """One record from an imported file. Removed after 90 days; the run's summary stays."""
    __tablename__ = 'data_run_records'
    __table_args__ = (
        CheckConstraint("status IN ('READY', 'PROBLEM', 'SKIPPED', 'LOADED')", name='ck_data_run_records_status'),
        {'schema': SCHEMA_ENGINE},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    run_id = Column(BigInteger, ForeignKey(f'{SCHEMA_ENGINE}.data_runs.id', ondelete='CASCADE'),
                    nullable=False, index=True)
    row_number = Column(Integer, nullable=False)
    record_key = Column(Text, nullable=True)
    status = Column(Text, nullable=False)
    message = Column(Text, nullable=True)
    record = Column(JSONB, nullable=False)
    file_rows = Column(JSONB, nullable=False)


class LookupSources(db.Model):
    """
    Registry of admin-defined SQL sources for dropdowns and autocomplete fields.
    Runtime callers reference a source by code rather than by arbitrary model
    and attribute names.
    """
    __tablename__ = 'lookup_sources'
    __table_args__ = (
        UniqueConstraint('code', name='uq_lookup_sources_code'),
        CheckConstraint(
            'min_term_length >= 0',
            name='ck_lookup_sources_min_term_length_nonneg'
        ),
        CheckConstraint(
            'default_limit >= 1 AND default_limit <= max_limit',
            name='ck_lookup_sources_default_limit_range'
        ),
        CheckConstraint(
            'max_limit >= 1 AND max_limit <= 1000',
            name='ck_lookup_sources_max_limit_range'
        ),
        CheckConstraint(
            'timeout_ms >= 100 AND timeout_ms <= 10000',
            name='ck_lookup_sources_timeout_ms'
        ),
        {'schema': SCHEMA_ENGINE}
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    code = Column(Text, nullable=False, unique=True, index=True)
    description = Column(Text, nullable=True)
    sql_query = Column(Text, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True, index=True)
    min_term_length = Column(Integer, nullable=False, default=0)
    default_limit = Column(Integer, nullable=False, default=20)
    max_limit = Column(Integer, nullable=False, default=100)
    timeout_ms = Column(Integer, nullable=False, default=1500)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    def __repr__(self):
        return f'<LookupSources {self.code}>'

    def to_dict(self):
        return {
            'id': self.id,
            'code': self.code,
            'description': self.description,
            'sql_query': self.sql_query,
            'is_active': self.is_active,
            'min_term_length': self.min_term_length,
            'default_limit': self.default_limit,
            'max_limit': self.max_limit,
            'timeout_ms': self.timeout_ms,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None
        }


class SearchSources(db.Model):
    """
    Registry of admin-defined SQL sources for the global sidebar search.
    Each source searches one business entity type and maps the matched row to
    an existing dynamic page with URL parameters.
    """
    __tablename__ = 'search_sources'
    __table_args__ = (
        UniqueConstraint('code', name='uq_search_sources_code'),
        CheckConstraint(
            'min_term_length >= 1',
            name='ck_search_sources_min_term_length'
        ),
        CheckConstraint(
            'max_results >= 1 AND max_results <= 20',
            name='ck_search_sources_max_results'
        ),
        CheckConstraint(
            'timeout_ms >= 100 AND timeout_ms <= 10000',
            name='ck_search_sources_timeout_ms'
        ),
        {'schema': SCHEMA_ENGINE}
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    code = Column(Text, nullable=False, unique=True, index=True)
    description = Column(Text, nullable=True)
    result_type = Column(Text, nullable=False)
    sql_query = Column(Text, nullable=False)
    target_page = Column(Text, nullable=False)
    param_mapping = Column(MutableDict.as_mutable(JSONB), nullable=False, default=dict)
    is_active = Column(Boolean, nullable=False, default=True, index=True)
    min_term_length = Column(Integer, nullable=False, default=2)
    max_results = Column(Integer, nullable=False, default=1)
    timeout_ms = Column(Integer, nullable=False, default=1500)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    def __repr__(self):
        return f'<SearchSources {self.code}>'

    def to_dict(self):
        return {
            'id': self.id,
            'code': self.code,
            'description': self.description,
            'result_type': self.result_type,
            'sql_query': self.sql_query,
            'target_page': self.target_page,
            'param_mapping': self.param_mapping or {},
            'is_active': self.is_active,
            'min_term_length': self.min_term_length,
            'max_results': self.max_results,
            'timeout_ms': self.timeout_ms,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None
        }


class DirectedMoveRules(db.Model):
    """
    Registry of user-defined SQL rules that propose destination locations for
    directed moves using a fixed key contract:
      - searchRule (code)
      - exactly one of container_id or inventory_id
    """
    __tablename__ = 'directed_move_rules'
    __table_args__ = (
        UniqueConstraint('code', name='uq_directed_move_rules_code'),
        CheckConstraint(
            "subject_type IN ('container', 'inventory', 'either')",
            name='ck_directed_move_rules_subject_type'
        ),
        CheckConstraint(
            'timeout_ms >= 100 AND timeout_ms <= 10000',
            name='ck_directed_move_rules_timeout_ms'
        ),
        {'schema': SCHEMA_ENGINE}
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    code = Column(Text, nullable=False, unique=True, index=True)
    description = Column(Text, nullable=True)
    subject_type = Column(Text, nullable=False, default='either')
    sql_query = Column(Text, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True, index=True)
    timeout_ms = Column(Integer, nullable=False, default=1500)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    def __repr__(self):
        return f'<DirectedMoveRules {self.code}>'

    def to_dict(self):
        return {
            'id': self.id,
            'code': self.code,
            'description': self.description,
            'subject_type': self.subject_type,
            'sql_query': self.sql_query,
            'is_active': self.is_active,
            'timeout_ms': self.timeout_ms,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None
        }


class AllocationSearchRules(db.Model):
    """
    Registry of user-defined SQL rules that rank inventory candidates for an
    allocation queue row using a fixed key contract:
      - allocation_queue_id
      - must return ordered inventory_id candidates
    """
    __tablename__ = 'allocation_search_rules'
    __table_args__ = (
        UniqueConstraint('code', name='uq_allocation_search_rules_code'),
        CheckConstraint(
            'timeout_ms >= 100 AND timeout_ms <= 10000',
            name='ck_allocation_search_rules_timeout_ms'
        ),
        {'schema': SCHEMA_ENGINE}
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    code = Column(Text, nullable=False, unique=True, index=True)
    description = Column(Text, nullable=True)
    usage_type = Column(Text, nullable=False, default='ANY')
    sql_query = Column(Text, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True, index=True)
    timeout_ms = Column(Integer, nullable=False, default=1500)
    created_at = Column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)

    def __repr__(self):
        return f'<AllocationSearchRules {self.code}>'

    def to_dict(self):
        return {
            'id': self.id,
            'code': self.code,
            'description': self.description,
            'usage_type': self.usage_type,
            'sql_query': self.sql_query,
            'is_active': self.is_active,
            'timeout_ms': self.timeout_ms,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None
        }


class InspectionProfiles(db.Model):
    """Reusable inspection configuration; executions retain their own snapshot."""

    __tablename__ = "inspection_profiles"
    __table_args__ = {"schema": SCHEMA_WMS}

    id = Column(String(100), primary_key=True)
    name = Column(String(255), nullable=False)
    description = Column(Text)
    active = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now())
    created_by = Column(Integer, ForeignKey("user.id"))
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now(), onupdate=utc_now)
    updated_by = Column(Integer, ForeignKey("user.id"))

    steps = relationship("InspectionProfileSteps", back_populates="profile", order_by="InspectionProfileSteps.sequence")


class InspectionProfileSteps(db.Model):
    __tablename__ = "inspection_profile_steps"
    __table_args__ = (
        UniqueConstraint("inspection_profile_id", "step_code", name="uq_inspection_profile_steps_code"),
        UniqueConstraint("inspection_profile_id", "sequence", name="uq_inspection_profile_steps_sequence"),
        CheckConstraint("sequence > 0", name="ck_inspection_profile_steps_sequence"),
        CheckConstraint("step_type IN ('QUESTION', 'INFORMATION', 'ACTION')", name="ck_inspection_profile_steps_type"),
        CheckConstraint("jsonb_typeof(configuration) = 'object'", name="ck_inspection_profile_steps_configuration"),
        CheckConstraint("run_when IS NULL OR jsonb_typeof(run_when) = 'object'", name="ck_inspection_profile_steps_run_when"),
        {"schema": SCHEMA_WMS},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    inspection_profile_id = Column(String(100), ForeignKey(f"{SCHEMA_WMS}.inspection_profiles.id"), nullable=False)
    step_code = Column(String(100), nullable=False)
    sequence = Column(Integer, nullable=False)
    step_type = Column(String(20), nullable=False)
    label = Column(Text, nullable=False)
    configuration = Column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    run_when = Column(JSONB(none_as_null=True), nullable=True)

    profile = relationship("InspectionProfiles", back_populates="steps")


class Inspections(db.Model):
    """One inspection attempt on an isolated quantity of stock.

    Snapshots are assigned as whole documents and preserved after completion.
    Workflow execution and stock isolation are responsibilities of the future engine.
    """

    __tablename__ = "inspections"
    __table_args__ = (
        UniqueConstraint("owner_id", "request_key", name="uq_inspections_owner_request"),

        CheckConstraint("status IN ('PENDING', 'IN_PROGRESS', 'COMPLETED', 'CANCELLED')", name="ck_inspections_status"),
        CheckConstraint("quantity > 0", name="ck_inspections_quantity"),
        CheckConstraint("jsonb_typeof(subject_snapshot) = 'object'", name="ck_inspections_subject_snapshot"),
        CheckConstraint("jsonb_typeof(profile_snapshot) = 'object'", name="ck_inspections_profile_snapshot"),
        CheckConstraint(
            "status <> 'COMPLETED' OR (completed_at IS NOT NULL AND outcome IS NOT NULL AND length(trim(outcome)) > 0)",
            name="ck_inspections_completion",
        ),
        Index("ix_inspections_owner_status_created", "owner_id", "status", "created_at"),
        Index("ix_inspections_inventory_id", "inventory_id"),
        Index("uq_inspections_active_inventory_type", "inventory_id", "context", unique=True,
              postgresql_where=text("status IN ('PENDING', 'IN_PROGRESS')")),
        Index("ix_inspections_receipt_id", "receipt_id"),
        {"schema": SCHEMA_WMS},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    inspection_profile_id = Column(String(100), ForeignKey(f"{SCHEMA_WMS}.inspection_profiles.id"), nullable=False)
    context = Column(String(100), ForeignKey(f"{SCHEMA_WMS}.inspection_types.id"), nullable=False)
    revision = Column(Integer, nullable=False, default=0, server_default="0")
    status = Column(String(20), nullable=False, default="PENDING", server_default="PENDING")
    outcome = Column(String(100))
    product_id = Column(Text, ForeignKey(f"{SCHEMA_WMS}.products.id"), nullable=False)
    owner_id = Column(Text, ForeignKey(f"{SCHEMA_WMS}.owners.id"), nullable=False)
    receipt_id = Column(Text, ForeignKey(f"{SCHEMA_WMS}.inbound_receipts.id"))
    inventory_id = Column(BigInteger, ForeignKey(f"{SCHEMA_WMS}.inventory.id", ondelete="SET NULL"))
    quantity = Column(BigInteger, nullable=False)
    subject_snapshot = Column(JSONB, nullable=False)
    profile_snapshot = Column(JSONB, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now())
    created_by = Column(Integer, ForeignKey("user.id"))
    started_at = Column(DateTime(timezone=True))
    completed_at = Column(DateTime(timezone=True))
    request_key = Column(String(128), nullable=False)

    profile = relationship("InspectionProfiles")
    product = relationship("Products")
    owner = relationship("Owners")
    receipt = relationship("Receipts")
    inventory = relationship("Inventory")
    results = relationship("InspectionResults", back_populates="inspection", order_by="InspectionResults.sequence")


class InspectionResults(db.Model):
    """Saved progress for a step in the inspection's configuration snapshot."""

    __tablename__ = "inspection_results"
    __table_args__ = (
        UniqueConstraint("inspection_id", "step_code", name="uq_inspection_results_step"),
        UniqueConstraint("inspection_id", "sequence", name="uq_inspection_results_sequence"),
        CheckConstraint("sequence > 0", name="ck_inspection_results_sequence"),
        CheckConstraint("step_type IN ('QUESTION', 'INFORMATION', 'ACTION')", name="ck_inspection_results_type"),
        CheckConstraint("status IN ('PENDING', 'COMPLETED', 'SKIPPED', 'FAILED')", name="ck_inspection_results_status"),
        CheckConstraint("jsonb_typeof(result) = 'object'", name="ck_inspection_results_result"),
        CheckConstraint("channel IS NULL OR channel IN ('DESKTOP', 'HANDSET', 'SYSTEM')", name="ck_inspection_results_channel"),
        CheckConstraint("status <> 'COMPLETED' OR completed_at IS NOT NULL", name="ck_inspection_results_completion"),
        {"schema": SCHEMA_WMS},
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    inspection_id = Column(BigInteger, ForeignKey(f"{SCHEMA_WMS}.inspections.id"), nullable=False)
    # Deliberately references the snapshot code, not the editable profile-step row.
    step_code = Column(String(100), nullable=False)
    sequence = Column(Integer, nullable=False)
    step_type = Column(String(20), nullable=False)
    status = Column(String(20), nullable=False, default="PENDING", server_default="PENDING")
    result = Column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    completed_at = Column(DateTime(timezone=True))
    completed_by = Column(Integer, ForeignKey("user.id"))
    channel = Column(String(20))
    task_detail_id = Column(BigInteger, ForeignKey(f"{SCHEMA_WMS}.task_detail.id"))
    last_error = Column(Text)

    inspection = relationship("Inspections", back_populates="results")
    task_detail = relationship("TaskDetail")


class InspectionTypes(db.Model):
    __tablename__ = "inspection_types"
    __table_args__ = {"schema": SCHEMA_WMS}
    id = Column(String(100), primary_key=True)
    name = Column(String(255), nullable=False)
    active = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    default_inspection_profile_id = Column(String(100), ForeignKey(f"{SCHEMA_WMS}.inspection_profiles.id"))
    default_profile = relationship("InspectionProfiles")


class ProductInspectionProfiles(db.Model):
    __tablename__ = "product_inspection_profiles"
    __table_args__ = {"schema": SCHEMA_WMS}
    product_id = Column(Text, ForeignKey(f"{SCHEMA_WMS}.products.id"), primary_key=True)
    inspection_type_id = Column(String(100), ForeignKey(f"{SCHEMA_WMS}.inspection_types.id"), primary_key=True)
    inspection_profile_id = Column(String(100), ForeignKey(f"{SCHEMA_WMS}.inspection_profiles.id"), nullable=False)
    product = relationship("Products")
    inspection_type = relationship("InspectionTypes")
    profile = relationship("InspectionProfiles")


def serial_capture_trigger_sql(schema: str) -> str:
    """Mode-change triggers on products, for every writer (ORM, page-system SQL, imports).

    ``stamp_serial_capture_change`` sets ``serial_capture_changed_at`` and, when
    the mode leaves FULL, ``serial_clear_requested_at``. Clearing
    serials after a product leaves FULL is a scheduled batch job
    (``Web.engine.inventory.serial_mode_sweep``), not a trigger, so a mode change
    never rewrites the product's stock in one transaction. Keep in step
    with migration 20261108_120001 (dedented, so the stored function bodies match).
    """
    return textwrap.dedent(f"""
        CREATE OR REPLACE FUNCTION {schema}.stamp_serial_capture_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF NEW.serial_capture IS DISTINCT FROM OLD.serial_capture THEN
            NEW.serial_capture_changed_at := now();
            IF OLD.serial_capture = 'FULL' THEN
              NEW.serial_clear_requested_at := now();
            END IF;
          END IF;
          RETURN NEW;
        END $$;
        DROP TRIGGER IF EXISTS stamp_serial_capture_change ON {schema}.products;
        CREATE TRIGGER stamp_serial_capture_change BEFORE UPDATE OF serial_capture ON {schema}.products
        FOR EACH ROW EXECUTE FUNCTION {schema}.stamp_serial_capture_change();
    """)


SINGLE_OWNER_CONSTRAINT = "ex_inventory_one_owner_per_product"


def single_owner_constraint_sql(schema: str) -> str:
    """Each location holds a product for one owner, enforced by the database.

    Stock writers share the location lock, so two of them placing one product
    for different owners into a location could both pass the application
    check (``ensure_single_owner_per_product_in_location``). This exclusion
    constraint closes that race: the second writer waits for the first and is
    rejected if it commits. Same-owner writers never conflict. Retired
    (zero-quantity or location-less) rows don't count, as in the check.
    ``btree_gist`` gives text columns the ``=``/``<>`` gist operators. Keep
    in step with migration 20261128_120001.
    """
    return textwrap.dedent(f"""
        CREATE EXTENSION IF NOT EXISTS btree_gist;
        ALTER TABLE {schema}.inventory ADD CONSTRAINT {SINGLE_OWNER_CONSTRAINT}
            EXCLUDE USING gist (location_id WITH =, product_id WITH =, owner_id WITH <>)
            WHERE (quantity <> 0 AND location_id IS NOT NULL);
    """)


@_condition_event.listens_for(Inventory.__table__, "after_create")
def _install_single_owner_constraint(target, connection, **kwargs):
    if connection.dialect.name == "postgresql":
        schema = connection.dialect.identifier_preparer.quote_schema(connection.schema_for_object(target))
        connection.execute(text(single_owner_constraint_sql(schema)))


_SINGLE_OWNER_DETAIL = re.compile(
    r"=\((?P<new>[^)]*)\) conflicts with existing key \([^)]*\)=\((?P<existing>[^)]*)\)"
)


@_condition_event.listens_for(Engine, "handle_error")
def _single_owner_violation(context):
    """Raise the constraint's violation as the application check's error.

    Callers handle ``ValueError`` for owner conflicts (the API answers 400 with
    the message), whichever of the check or the constraint caught it.
    """
    error = context.original_exception
    diag = getattr(error, "diag", None)
    if getattr(error, "pgcode", None) != "23P01" or getattr(diag, "constraint_name", None) != SINGLE_OWNER_CONSTRAINT:
        return None
    match = _SINGLE_OWNER_DETAIL.search(getattr(diag, "message_detail", None) or "")
    new = match.group("new").split(", ") if match else []
    existing = match.group("existing").split(", ") if match else []
    if len(new) == 3 and len(existing) == 3:
        location_id, product_id, owner_id = new
        raise ValueError(
            f"Location {location_id} already contains product {product_id} for owner {existing[2]}; "
            f"cannot place stock for owner {owner_id}"
        ) from context.sqlalchemy_exception
    raise ValueError(
        "This location already contains the product for another owner"
    ) from context.sqlalchemy_exception


# Fresh-database bootstrap uses create_all then stamps head; install the trigger too.
@_condition_event.listens_for(Products.__table__, "after_create")
def _install_serial_capture_trigger(target, connection, **kwargs):
    if connection.dialect.name == "postgresql":
        schema = connection.dialect.identifier_preparer.quote_schema(connection.schema_for_object(target))
        connection.execute(text(serial_capture_trigger_sql(schema)))


# Keep create_all installations consistent with the migration's stock defaults.
@_condition_event.listens_for(ConditionCode.__table__, "after_create")
def _seed_condition_codes(target, connection, **kwargs):
    connection.execute(target.insert(), [
        {"code": "GOOD", "description": "Good stock", "allocatable": True, "active": True},
        {"code": "DAMAGED", "description": "Damaged stock", "allocatable": False, "active": True},
    ])
    # Fresh-database bootstrap uses create_all then stamps head, so it must
    # install the same invariant as the migration (including translated schemas).
    if connection.dialect.name == "postgresql":
        schema = connection.dialect.identifier_preparer.quote_schema(connection.schema_for_object(target))
        connection.execute(text(f"""
            CREATE OR REPLACE FUNCTION {schema}.guard_condition_code() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
              IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Retire condition codes by making them inactive';
              END IF;
              IF NEW.code IS DISTINCT FROM OLD.code OR NEW.allocatable IS DISTINCT FROM OLD.allocatable THEN
                RAISE EXCEPTION 'Condition code and allocatable behaviour cannot be changed; create a new code';
              END IF;
              IF NEW.code = 'GOOD' AND NOT NEW.active THEN
                RAISE EXCEPTION 'The default GOOD condition must remain active';
              END IF;
              RETURN NEW;
            END $$;
            CREATE TRIGGER guard_condition_code BEFORE UPDATE OR DELETE ON {schema}.condition_codes
            FOR EACH ROW EXECUTE FUNCTION {schema}.guard_condition_code();
        """))


class BOM(db.Model):
    __tablename__ = 'boms'
    __table_args__ = (
        UniqueConstraint('code', 'revision', name='uq_boms_code_revision'),
        CheckConstraint('output_quantity > 0', name='ck_boms_quantity'),
        CheckConstraint('revision > 0 AND version > 0', name='ck_boms_version'),
        CheckConstraint("status IN ('DRAFT','RELEASED','RETIRED')", name='ck_boms_status'),
        {'schema': SCHEMA_WMS},
    )
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    code = Column(Text, nullable=False)
    revision = Column(Integer, nullable=False)
    product_id = Column(Text, ForeignKey('wms.products.id'), nullable=False, index=True)
    output_quantity = Column(BigInteger, nullable=False)
    base_uom_code = Column(Text, ForeignKey('wms.uoms.code'), nullable=False)
    instructions = Column(Text, nullable=False, default='', server_default='')
    status = Column(Text, nullable=False, default='DRAFT', server_default='DRAFT')
    version = Column(BigInteger, nullable=False, default=1, server_default='1')
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now())
    created_by = Column(Text, nullable=False)
    released_at = Column(DateTime(timezone=True))
    released_by = Column(Text)
    lines = relationship('BOMLine', back_populates='bom', order_by='BOMLine.product_id')

    @property
    def display_name(self):
        return f'{self.code} / revision {self.revision} / {self.product_id} ({self.status})'


class BOMLine(db.Model):
    __tablename__ = 'bom_lines'
    __table_args__ = (CheckConstraint('quantity > 0', name='ck_bom_lines_quantity'), {'schema': SCHEMA_WMS})
    bom_id = Column(BigInteger, ForeignKey('wms.boms.id'), primary_key=True)
    product_id = Column(Text, ForeignKey('wms.products.id'), primary_key=True)
    quantity = Column(BigInteger, nullable=False)
    base_uom_code = Column(Text, ForeignKey('wms.uoms.code'), nullable=False)
    bom = relationship('BOM', back_populates='lines')


class WorkOrder(db.Model):
    __tablename__ = 'work_orders'
    __table_args__ = (
        UniqueConstraint('owner_id', 'external_source', 'external_reference', name='uq_work_orders_external_reference'),
        CheckConstraint('quantity > 0 AND version > 0', name='ck_work_orders_quantity_version'),
        CheckConstraint("status IN ('DRAFT','RELEASED','IN_PROGRESS','COMPLETED','CANCELLED','CLOSED_SHORT')", name='ck_work_orders_status'),
        CheckConstraint('(external_source IS NULL) = (external_reference IS NULL)', name='ck_work_orders_external_pair'),
        Index('ix_work_orders_owner_status_due', 'owner_id', 'status', 'due_date'),
        {'schema': SCHEMA_WMS},
    )
    id = Column(Text, primary_key=True)
    bom_id = Column(BigInteger, ForeignKey('wms.boms.id'), nullable=False, index=True)
    owner_id = Column(Text, ForeignKey('wms.owners.id'), nullable=False)
    location_id = Column(Text, ForeignKey('wms.locations.id'), nullable=False)
    quantity = Column(BigInteger, nullable=False)
    status = Column(Text, nullable=False, default='DRAFT', server_default='DRAFT')
    version = Column(BigInteger, nullable=False, default=1, server_default='1')
    due_date = Column(Date)
    notes = Column(Text, nullable=False, default='', server_default='')
    external_source = Column(Text)
    external_reference = Column(Text)
    creation_hash = Column(String(64), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now())
    created_by = Column(Text, nullable=False)
    released_at = Column(DateTime(timezone=True))
    released_by = Column(Text)
    closed_at = Column(DateTime(timezone=True))
    closed_by = Column(Text)
    close_reason = Column(Text)
    bom = relationship('BOM')


class WorkOrderCompletion(db.Model):
    __tablename__ = 'work_order_completions'
    __table_args__ = (
        UniqueConstraint('work_order_id', 'request_id', name='uq_work_order_completions_request'),
        UniqueConstraint('output_receipt_id', name='uq_work_order_completions_receipt'),
        CheckConstraint('quantity > 0 AND quantity <= 2147483647', name='ck_work_order_completions_quantity'),
        {'schema': SCHEMA_WMS},
    )
    id = Column(BigInteger, primary_key=True, autoincrement=True)
    work_order_id = Column(Text, ForeignKey('wms.work_orders.id'), nullable=False, index=True)
    quantity = Column(BigInteger, nullable=False)
    output_receipt_id = Column(Text, ForeignKey('wms.inbound_receipts.id'), nullable=False)
    request_id = Column(String(128), nullable=False)
    payload_hash = Column(String(64), nullable=False)
    response = Column(JSONB)
    completed_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now())
    completed_by = Column(Text, nullable=False)
