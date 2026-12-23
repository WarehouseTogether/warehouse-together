"""seed default search sources

Revision ID: 20260606_130001
Revises: 20260606_120001
Create Date: 2026-06-06 13:00:01.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "20260606_130001"
down_revision = "20260606_120001"
branch_labels = None
depends_on = None


DEFAULT_SEARCH_SOURCES = [
    (
        "product_barcodes",
        "Find items by barcode",
        "Item Barcode",
        "edit_item",
        '{"item_id": "product_id"}',
        3,
        """
SELECT pb.product_id, COALESCE(p.description, pb.product_id) AS title, pb.barcode AS subtitle, 'Barcode' AS badge
FROM wms.product_barcodes pb
LEFT JOIN wms.products p ON p.id = pb.product_id
WHERE pb.active IS TRUE AND pb.barcode ILIKE :term_prefix
ORDER BY CASE WHEN pb.barcode = :term THEN 0 ELSE 1 END, pb.is_primary DESC, pb.barcode
""".strip(),
    ),
    (
        "locations",
        "Find locations by ID",
        "Location",
        "edit_location",
        '{"location_id": "location_id"}',
        2,
        """
SELECT l.id AS location_id, l.id AS title, CONCAT_WS(' / ', l.location_type_id, l.zone_id) AS subtitle
FROM wms.locations l
WHERE l.id ILIKE :term_prefix
ORDER BY l.id
""".strip(),
    ),
    (
        "orders",
        "Find orders by ID, alias, or customer",
        "Order",
        "edit_order",
        '{"order_id": "order_id"}',
        2,
        """
SELECT o.id AS order_id, COALESCE(o.alias, o.id) AS title, CONCAT_WS(' / ', o.customer, o.status) AS subtitle
FROM wms.orders o
WHERE o.id ILIKE :term_prefix OR o.alias ILIKE :term_prefix OR o.customer ILIKE :term_like
ORDER BY CASE WHEN o.id ILIKE :term_prefix OR o.alias ILIKE :term_prefix THEN 0 ELSE 1 END, o.creation_date DESC NULLS LAST
""".strip(),
    ),
    (
        "inbound_shipments",
        "Find inbound shipments by ID or reference",
        "Inbound Shipment",
        "edit_inbound_shipment",
        '{"shipment_id": "shipment_id"}',
        2,
        """
SELECT id AS shipment_id, COALESCE(reference, id) AS title, CONCAT_WS(' / ', type, status) AS subtitle
FROM wms.inbound_shipments
WHERE id ILIKE :term_prefix OR reference ILIKE :term_like
ORDER BY CASE WHEN id ILIKE :term_prefix THEN 0 ELSE 1 END, planned_start_at DESC NULLS LAST
""".strip(),
    ),
    (
        "outbound_shipments",
        "Find outbound shipments by ID, reference, or tracking reference",
        "Outbound Shipment",
        "edit_outbound_shipment",
        '{"shipment_id": "shipment_id"}',
        2,
        """
SELECT id AS shipment_id, COALESCE(reference, id) AS title, CONCAT_WS(' / ', status, tracking_reference) AS subtitle
FROM wms.outbound_shipments
WHERE id ILIKE :term_prefix OR reference ILIKE :term_like OR tracking_reference ILIKE :term_like
ORDER BY CASE WHEN id ILIKE :term_prefix THEN 0 ELSE 1 END, created_at DESC NULLS LAST
""".strip(),
    ),
    (
        "clients",
        "Find clients by ID or name",
        "Client",
        "edit_client",
        '{"client_id": "client_id"}',
        2,
        "SELECT id AS client_id, name AS title, id AS subtitle FROM wms.clients WHERE id ILIKE :term_prefix OR name ILIKE :term_like ORDER BY CASE WHEN id ILIKE :term_prefix THEN 0 ELSE 1 END, name",
    ),
    (
        "owners",
        "Find owners by ID or name",
        "Owner",
        "edit_owner",
        '{"owner_id": "owner_id"}',
        2,
        """
SELECT o.id AS owner_id, o.name AS title, CONCAT_WS(' / ', o.id, c.name) AS subtitle
FROM wms.owners o
LEFT JOIN wms.clients c ON c.id = o.client_id
WHERE o.id ILIKE :term_prefix OR o.name ILIKE :term_like
ORDER BY CASE WHEN o.id ILIKE :term_prefix THEN 0 ELSE 1 END, o.name
""".strip(),
    ),
    (
        "carriers",
        "Find carriers by code or name",
        "Carrier",
        "edit_carrier",
        '{"code": "carrier_code"}',
        2,
        "SELECT code AS carrier_code, name AS title, adapter_key AS subtitle FROM wms.carriers WHERE code ILIKE :term_prefix OR name ILIKE :term_like ORDER BY CASE WHEN code ILIKE :term_prefix THEN 0 ELSE 1 END, name",
    ),
    (
        "carrier_accounts",
        "Find carrier accounts by ID or name",
        "Carrier Account",
        "edit_carrier_account",
        '{"account_id": "account_id"}',
        2,
        "SELECT id AS account_id, name AS title, CONCAT_WS(' / ', client_id, carrier_code) AS subtitle FROM wms.carrier_accounts WHERE id::text ILIKE :term_prefix OR name ILIKE :term_like ORDER BY CASE WHEN id::text ILIKE :term_prefix THEN 0 ELSE 1 END, name",
    ),
    (
        "carrier_services",
        "Find carrier services by ID, code, or name",
        "Carrier Service",
        "edit_carrier_service",
        '{"service_id": "service_id"}',
        2,
        "SELECT id AS service_id, name AS title, CONCAT_WS(' / ', code, carrier_service_code) AS subtitle FROM wms.carrier_services WHERE id::text ILIKE :term_prefix OR code ILIKE :term_prefix OR name ILIKE :term_like ORDER BY CASE WHEN id::text ILIKE :term_prefix OR code ILIKE :term_prefix THEN 0 ELSE 1 END, name",
    ),
    (
        "reason_codes",
        "Find reason codes by code or description",
        "Reason Code",
        "edit_reason_code",
        '{"reason_code": "reason_code"}',
        2,
        "SELECT code AS reason_code, description AS title, code AS subtitle FROM wms.reason_codes WHERE code ILIKE :term_prefix OR description ILIKE :term_like ORDER BY CASE WHEN code ILIKE :term_prefix THEN 0 ELSE 1 END, description",
    ),
    (
        "wave_profiles",
        "Find wave profiles by ID or name",
        "Wave Profile",
        "wave_profile_edit",
        '{"wave_profile_id": "wave_profile_id"}',
        2,
        "SELECT id AS wave_profile_id, name AS title, id AS subtitle FROM wms.wave_profiles WHERE id ILIKE :term_prefix OR name ILIKE :term_like ORDER BY CASE WHEN id ILIKE :term_prefix THEN 0 ELSE 1 END, name",
    ),
]


def upgrade() -> None:
    insert_sql = sa.text(
        """
        INSERT INTO engine.search_sources (
            code, description, result_type, sql_query, target_page, param_mapping,
            is_active, min_term_length, max_results, timeout_ms, created_at, updated_at
        )
        VALUES (
            :code, :description, :result_type, :sql_query, :target_page,
            CAST(:param_mapping AS jsonb), true, :min_term_length, 1, 1500,
            CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
        )
        ON CONFLICT (code) DO NOTHING
        """
    )
    bind = op.get_bind()
    for code, description, result_type, target_page, param_mapping, min_term_length, sql_query in DEFAULT_SEARCH_SOURCES:
        bind.execute(
            insert_sql,
            {
                "code": code,
                "description": description,
                "result_type": result_type,
                "target_page": target_page,
                "param_mapping": param_mapping,
                "min_term_length": min_term_length,
                "sql_query": sql_query,
            },
        )


def downgrade() -> None:
    delete_sql = sa.text("DELETE FROM engine.search_sources WHERE code = :code")
    bind = op.get_bind()
    for code, *_rest in DEFAULT_SEARCH_SOURCES:
        bind.execute(delete_sql, {"code": code})
