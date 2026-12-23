"""add search sources

Revision ID: 20260606_120001
Revises: 20260525_140001
Create Date: 2026-06-06 12:00:01.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "20260606_120001"
down_revision = "20260525_140001"
branch_labels = None
depends_on = None

SCHEMA = "engine"


def _inspector():
    return sa.inspect(op.get_bind())


def _table_exists(table_name: str) -> bool:
    return _inspector().has_table(table_name, schema=SCHEMA)


def _index_exists(table_name: str, index_name: str) -> bool:
    if not _table_exists(table_name):
        return False
    return any(
        index["name"] == index_name
        for index in _inspector().get_indexes(table_name, schema=SCHEMA)
    )


def upgrade() -> None:
    if not _table_exists("search_sources"):
        op.create_table(
            "search_sources",
            sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
            sa.Column("code", sa.Text(), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("result_type", sa.Text(), nullable=False),
            sa.Column("sql_query", sa.Text(), nullable=False),
            sa.Column("target_page", sa.Text(), nullable=False),
            sa.Column("param_mapping", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default=sa.text("'{}'::jsonb")),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
            sa.Column("min_term_length", sa.Integer(), nullable=False, server_default="2"),
            sa.Column("max_results", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("timeout_ms", sa.Integer(), nullable=False, server_default="1500"),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("code", name="uq_search_sources_code"),
            sa.CheckConstraint("min_term_length >= 1", name="ck_search_sources_min_term_length"),
            sa.CheckConstraint("max_results >= 1 AND max_results <= 20", name="ck_search_sources_max_results"),
            sa.CheckConstraint("timeout_ms >= 100 AND timeout_ms <= 10000", name="ck_search_sources_timeout_ms"),
            schema=SCHEMA,
        )

    if not _index_exists("search_sources", "ix_search_sources_code"):
        op.create_index("ix_search_sources_code", "search_sources", ["code"], unique=False, schema=SCHEMA)

    if not _index_exists("search_sources", "ix_search_sources_is_active"):
        op.create_index("ix_search_sources_is_active", "search_sources", ["is_active"], unique=False, schema=SCHEMA)

    _seed_search_sources()


def _seed_search_sources() -> None:
    sources = [
        {
            "code": "products",
            "description": "Find items by SKU or description",
            "result_type": "Item",
            "target_page": "edit_item",
            "param_mapping": '{"item_id": "product_id"}',
            "min_term_length": 2,
            "max_results": 1,
            "sql_query": """
SELECT
  id AS product_id,
  description AS title,
  id AS subtitle
FROM wms.products
WHERE id ILIKE :term_prefix
   OR description ILIKE :term_like
ORDER BY
  CASE WHEN id ILIKE :term_prefix THEN 0 ELSE 1 END,
  description
""".strip(),
        },
        {
            "code": "product_barcodes",
            "description": "Find items by barcode",
            "result_type": "Item Barcode",
            "target_page": "edit_item",
            "param_mapping": '{"item_id": "product_id"}',
            "min_term_length": 3,
            "max_results": 1,
            "sql_query": """
SELECT
  pb.product_id,
  COALESCE(p.description, pb.product_id) AS title,
  pb.barcode AS subtitle,
  'Barcode' AS badge
FROM wms.product_barcodes pb
LEFT JOIN wms.products p ON p.id = pb.product_id
WHERE pb.active IS TRUE
  AND pb.barcode ILIKE :term_prefix
ORDER BY
  CASE WHEN pb.barcode = :term THEN 0 ELSE 1 END,
  pb.is_primary DESC,
  pb.barcode
""".strip(),
        },
        {
            "code": "locations",
            "description": "Find locations by ID",
            "result_type": "Location",
            "target_page": "edit_location",
            "param_mapping": '{"location_id": "location_id"}',
            "min_term_length": 2,
            "max_results": 1,
            "sql_query": """
SELECT
  l.id AS location_id,
  l.id AS title,
  CONCAT_WS(' / ', l.location_type_id, l.zone_id) AS subtitle
FROM wms.locations l
WHERE l.id ILIKE :term_prefix
ORDER BY l.id
""".strip(),
        },
        {
            "code": "orders",
            "description": "Find orders by ID, alias, or customer",
            "result_type": "Order",
            "target_page": "edit_order",
            "param_mapping": '{"order_id": "order_id"}',
            "min_term_length": 2,
            "max_results": 1,
            "sql_query": """
SELECT
  o.id AS order_id,
  COALESCE(o.alias, o.id) AS title,
  CONCAT_WS(' / ', o.customer, o.status) AS subtitle
FROM wms.orders o
WHERE o.id ILIKE :term_prefix
   OR o.alias ILIKE :term_prefix
   OR o.customer ILIKE :term_like
ORDER BY
  CASE WHEN o.id ILIKE :term_prefix OR o.alias ILIKE :term_prefix THEN 0 ELSE 1 END,
  o.creation_date DESC NULLS LAST
""".strip(),
        },
        {
            "code": "inbound_shipments",
            "description": "Find inbound shipments by ID or reference",
            "result_type": "Inbound Shipment",
            "target_page": "edit_inbound_shipment",
            "param_mapping": '{"shipment_id": "shipment_id"}',
            "min_term_length": 2,
            "max_results": 1,
            "sql_query": """
SELECT
  id AS shipment_id,
  COALESCE(reference, id) AS title,
  CONCAT_WS(' / ', type, status) AS subtitle
FROM wms.inbound_shipments
WHERE id ILIKE :term_prefix
   OR reference ILIKE :term_like
ORDER BY
  CASE WHEN id ILIKE :term_prefix THEN 0 ELSE 1 END,
  planned_start_at DESC NULLS LAST
""".strip(),
        },
        {
            "code": "outbound_shipments",
            "description": "Find outbound shipments by ID, reference, or tracking reference",
            "result_type": "Outbound Shipment",
            "target_page": "edit_outbound_shipment",
            "param_mapping": '{"shipment_id": "shipment_id"}',
            "min_term_length": 2,
            "max_results": 1,
            "sql_query": """
SELECT
  id AS shipment_id,
  COALESCE(reference, id) AS title,
  CONCAT_WS(' / ', status, tracking_reference) AS subtitle
FROM wms.outbound_shipments
WHERE id ILIKE :term_prefix
   OR reference ILIKE :term_like
   OR tracking_reference ILIKE :term_like
ORDER BY
  CASE WHEN id ILIKE :term_prefix THEN 0 ELSE 1 END,
  created_at DESC NULLS LAST
""".strip(),
        },
        {
            "code": "clients",
            "description": "Find clients by ID or name",
            "result_type": "Client",
            "target_page": "edit_client",
            "param_mapping": '{"client_id": "client_id"}',
            "min_term_length": 2,
            "max_results": 1,
            "sql_query": """
SELECT
  id AS client_id,
  name AS title,
  id AS subtitle
FROM wms.clients
WHERE id ILIKE :term_prefix
   OR name ILIKE :term_like
ORDER BY
  CASE WHEN id ILIKE :term_prefix THEN 0 ELSE 1 END,
  name
""".strip(),
        },
        {
            "code": "owners",
            "description": "Find owners by ID or name",
            "result_type": "Owner",
            "target_page": "edit_owner",
            "param_mapping": '{"owner_id": "owner_id"}',
            "min_term_length": 2,
            "max_results": 1,
            "sql_query": """
SELECT
  o.id AS owner_id,
  o.name AS title,
  CONCAT_WS(' / ', o.id, c.name) AS subtitle
FROM wms.owners o
LEFT JOIN wms.clients c ON c.id = o.client_id
WHERE o.id ILIKE :term_prefix
   OR o.name ILIKE :term_like
ORDER BY
  CASE WHEN o.id ILIKE :term_prefix THEN 0 ELSE 1 END,
  o.name
""".strip(),
        },
        {
            "code": "carriers",
            "description": "Find carriers by code or name",
            "result_type": "Carrier",
            "target_page": "edit_carrier",
            "param_mapping": '{"code": "carrier_code"}',
            "min_term_length": 2,
            "max_results": 1,
            "sql_query": """
SELECT
  code AS carrier_code,
  name AS title,
  adapter_key AS subtitle
FROM wms.carriers
WHERE code ILIKE :term_prefix
   OR name ILIKE :term_like
ORDER BY
  CASE WHEN code ILIKE :term_prefix THEN 0 ELSE 1 END,
  name
""".strip(),
        },
        {
            "code": "carrier_accounts",
            "description": "Find carrier accounts by ID or name",
            "result_type": "Carrier Account",
            "target_page": "edit_carrier_account",
            "param_mapping": '{"account_id": "account_id"}',
            "min_term_length": 2,
            "max_results": 1,
            "sql_query": """
SELECT
  ca.id AS account_id,
  ca.name AS title,
  CONCAT_WS(' / ', ca.client_id, ca.carrier_code) AS subtitle
FROM wms.carrier_accounts ca
WHERE ca.id::text ILIKE :term_prefix
   OR ca.name ILIKE :term_like
ORDER BY
  CASE WHEN ca.id::text ILIKE :term_prefix THEN 0 ELSE 1 END,
  ca.name
""".strip(),
        },
        {
            "code": "carrier_services",
            "description": "Find carrier services by ID, code, or name",
            "result_type": "Carrier Service",
            "target_page": "edit_carrier_service",
            "param_mapping": '{"service_id": "service_id"}',
            "min_term_length": 2,
            "max_results": 1,
            "sql_query": """
SELECT
  cs.id AS service_id,
  cs.name AS title,
  CONCAT_WS(' / ', cs.code, cs.carrier_service_code) AS subtitle
FROM wms.carrier_services cs
WHERE cs.id::text ILIKE :term_prefix
   OR cs.code ILIKE :term_prefix
   OR cs.name ILIKE :term_like
ORDER BY
  CASE WHEN cs.id::text ILIKE :term_prefix OR cs.code ILIKE :term_prefix THEN 0 ELSE 1 END,
  cs.name
""".strip(),
        },
        {
            "code": "reason_codes",
            "description": "Find reason codes by code or description",
            "result_type": "Reason Code",
            "target_page": "edit_reason_code",
            "param_mapping": '{"reason_code": "reason_code"}',
            "min_term_length": 2,
            "max_results": 1,
            "sql_query": """
SELECT
  code AS reason_code,
  description AS title,
  code AS subtitle
FROM wms.reason_codes
WHERE code ILIKE :term_prefix
   OR description ILIKE :term_like
ORDER BY
  CASE WHEN code ILIKE :term_prefix THEN 0 ELSE 1 END,
  description
""".strip(),
        },
        {
            "code": "wave_profiles",
            "description": "Find wave profiles by ID or name",
            "result_type": "Wave Profile",
            "target_page": "wave_profile_edit",
            "param_mapping": '{"wave_profile_id": "wave_profile_id"}',
            "min_term_length": 2,
            "max_results": 1,
            "sql_query": """
SELECT
  id AS wave_profile_id,
  name AS title,
  id AS subtitle
FROM wms.wave_profiles
WHERE id ILIKE :term_prefix
   OR name ILIKE :term_like
ORDER BY
  CASE WHEN id ILIKE :term_prefix THEN 0 ELSE 1 END,
  name
""".strip(),
        },
    ]

    insert_sql = sa.text(
        """
            INSERT INTO engine.search_sources (
                code,
                description,
                result_type,
                sql_query,
                target_page,
                param_mapping,
                is_active,
                min_term_length,
                max_results,
                timeout_ms,
                created_at,
                updated_at
            )
            VALUES (
                :code,
                :description,
                :result_type,
                :sql_query,
                :target_page,
                CAST(:param_mapping AS jsonb),
                true,
                :min_term_length,
                :max_results,
                1500,
                CURRENT_TIMESTAMP,
                CURRENT_TIMESTAMP
            )
            ON CONFLICT (code) DO NOTHING
        """
    )
    bind = op.get_bind()
    for source in sources:
        bind.execute(insert_sql, source)


def downgrade() -> None:
    if _index_exists("search_sources", "ix_search_sources_is_active"):
        op.drop_index("ix_search_sources_is_active", table_name="search_sources", schema=SCHEMA)
    if _index_exists("search_sources", "ix_search_sources_code"):
        op.drop_index("ix_search_sources_code", table_name="search_sources", schema=SCHEMA)
    if _table_exists("search_sources"):
        op.drop_table("search_sources", schema=SCHEMA)
