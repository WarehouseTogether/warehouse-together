"""add lookup sources

Revision ID: 20260517_120001
Revises: 20260516_120001
Create Date: 2026-05-17 12:00:01.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "20260517_120001"
down_revision = "20260516_120001"
branch_labels = None
depends_on = None

SCHEMA = "engine"


LOOKUP_SOURCE_SEEDS = [
    {
        "code": "areas",
        "description": "Areas by ID",
        "sql_query": """
SELECT id AS value, id AS label
FROM wms.areas
WHERE (
    :value IS NOT NULL AND id::text = CAST(:value AS text)
) OR (
    :value IS NULL AND (:term = '' OR id ILIKE :term_prefix)
)
ORDER BY id
""".strip(),
        "min_term_length": 1,
        "default_limit": 20,
        "max_limit": 100,
    },
    {
        "code": "carrier_accounts",
        "description": "Carrier accounts by name",
        "sql_query": """
SELECT id AS value, name AS label
FROM wms.carrier_accounts
WHERE (
    :value IS NOT NULL AND id::text = CAST(:value AS text)
) OR (
    :value IS NULL AND (:term = '' OR name ILIKE :term_like)
)
ORDER BY name
""".strip(),
        "default_limit": 100,
        "max_limit": 1000,
    },
    {
        "code": "carriers",
        "description": "Carriers by name",
        "sql_query": """
SELECT code AS value, name AS label
FROM wms.carriers
WHERE (
    :value IS NOT NULL AND code = CAST(:value AS text)
) OR (
    :value IS NULL AND (:term = '' OR name ILIKE :term_like OR code ILIKE :term_like)
)
ORDER BY name
""".strip(),
        "default_limit": 100,
        "max_limit": 1000,
    },
    {
        "code": "clients",
        "description": "Clients by name",
        "sql_query": """
SELECT id AS value, name AS label
FROM wms.clients
WHERE (
    :value IS NOT NULL AND id::text = CAST(:value AS text)
) OR (
    :value IS NULL AND (:term = '' OR name ILIKE :term_like)
)
ORDER BY name
""".strip(),
        "default_limit": 100,
        "max_limit": 1000,
    },
    {
        "code": "equipment_types",
        "description": "Equipment types by name",
        "sql_query": """
SELECT id AS value, name AS label
FROM wms.equipment_types
WHERE (
    :value IS NOT NULL AND id::text = CAST(:value AS text)
) OR (
    :value IS NULL AND (:term = '' OR name ILIKE :term_like OR id ILIKE :term_like)
)
ORDER BY name
""".strip(),
        "default_limit": 100,
        "max_limit": 1000,
    },
    {
        "code": "location_types",
        "description": "Location types by ID",
        "sql_query": """
SELECT id AS value, id AS label
FROM wms.location_types
WHERE (
    :value IS NOT NULL AND id = CAST(:value AS text)
) OR (
    :value IS NULL AND (:term = '' OR id ILIKE :term_prefix)
)
ORDER BY id
""".strip(),
        "min_term_length": 1,
        "default_limit": 20,
        "max_limit": 100,
    },
    {
        "code": "locations",
        "description": "Locations by ID",
        "sql_query": """
SELECT id AS value, id AS label
FROM wms.locations
WHERE (
    :value IS NOT NULL AND id = CAST(:value AS text)
) OR (
    :value IS NULL AND (:term = '' OR id ILIKE :term_prefix)
)
ORDER BY id
""".strip(),
        "min_term_length": 1,
        "default_limit": 20,
        "max_limit": 100,
    },
    {
        "code": "owners_active",
        "description": "Active owners by name",
        "sql_query": """
SELECT id AS value, name AS label
FROM wms.owners
WHERE active IS TRUE
  AND (
    (:value IS NOT NULL AND id::text = CAST(:value AS text))
    OR (:value IS NULL AND (:term = '' OR name ILIKE :term_like))
  )
ORDER BY name
""".strip(),
        "default_limit": 100,
        "max_limit": 1000,
    },
    {
        "code": "products",
        "description": "Products by description or ID",
        "sql_query": """
SELECT id AS value, description AS label
FROM wms.products
WHERE (
    :value IS NOT NULL AND id = CAST(:value AS text)
) OR (
    :value IS NULL
    AND (
        description ILIKE :term_prefix
        OR id ILIKE :term_like
    )
)
ORDER BY description
""".strip(),
        "min_term_length": 1,
        "default_limit": 20,
        "max_limit": 100,
    },
    {
        "code": "reason_codes_active",
        "description": "Active reason codes by description",
        "sql_query": """
SELECT code AS value, description AS label
FROM wms.reason_codes
WHERE active IS TRUE
  AND (
    (:value IS NOT NULL AND code = CAST(:value AS text))
    OR (:value IS NULL AND (:term = '' OR description ILIKE :term_like OR code ILIKE :term_like))
  )
ORDER BY description
""".strip(),
        "default_limit": 100,
        "max_limit": 100,
    },
    {
        "code": "reason_codes_location_lock",
        "description": "Active reason codes for location locks",
        "sql_query": """
SELECT rc.code AS value, rc.description AS label
FROM wms.reason_codes rc
JOIN wms.reason_code_type_links link
  ON link.reason_code = rc.code
 AND link.type_code = 'LOCATION_LOCK'
 AND link.active IS TRUE
WHERE rc.active IS TRUE
  AND (
    (:value IS NOT NULL AND rc.code = CAST(:value AS text))
    OR (:value IS NULL AND (:term = '' OR rc.description ILIKE :term_like OR rc.code ILIKE :term_like))
  )
ORDER BY rc.description
""".strip(),
        "default_limit": 100,
        "max_limit": 100,
    },
    {
        "code": "reason_code_types_active",
        "description": "Active reason code usage categories",
        "sql_query": """
SELECT code AS value, description AS label
FROM wms.reason_code_types
WHERE active IS TRUE
  AND (
    (:value IS NOT NULL AND code = CAST(:value AS text))
    OR (:value IS NULL AND (:term = '' OR description ILIKE :term_like OR code ILIKE :term_like))
  )
ORDER BY description
""".strip(),
        "default_limit": 100,
        "max_limit": 100,
    },
    {
        "code": "receiving_slots",
        "description": "Receiving slots by name",
        "sql_query": """
SELECT id AS value, name AS label
FROM wms.receiving_slots
WHERE (
    :value IS NOT NULL AND id::text = CAST(:value AS text)
) OR (
    :value IS NULL AND (:term = '' OR name ILIKE :term_like)
)
ORDER BY name
""".strip(),
        "default_limit": 100,
        "max_limit": 1000,
    },
    {
        "code": "uoms",
        "description": "Units of measure by code",
        "sql_query": """
SELECT code AS value, code AS label
FROM wms.uoms
WHERE (
    :value IS NOT NULL AND code = CAST(:value AS text)
) OR (
    :value IS NULL AND (:term = '' OR code ILIKE :term_like)
)
ORDER BY code
""".strip(),
        "default_limit": 100,
        "max_limit": 1000,
    },
    {
        "code": "wave_profiles",
        "description": "Wave profiles by name",
        "sql_query": """
SELECT id AS value, name AS label
FROM wms.wave_profiles
WHERE (
    :value IS NOT NULL AND id::text = CAST(:value AS text)
) OR (
    :value IS NULL AND (:term = '' OR name ILIKE :term_like)
)
ORDER BY name
""".strip(),
        "default_limit": 100,
        "max_limit": 1000,
    },
    {
        "code": "wave_strategies",
        "description": "Wave strategies by ID",
        "sql_query": """
SELECT id AS value, id::text AS label
FROM wms.wave_strategies
WHERE (
    :value IS NOT NULL AND id::text = CAST(:value AS text)
) OR (
    :value IS NULL AND (:term = '' OR id::text ILIKE :term_prefix)
)
ORDER BY id
""".strip(),
        "default_limit": 100,
        "max_limit": 1000,
    },
    {
        "code": "zones",
        "description": "Zones by ID",
        "sql_query": """
SELECT id AS value, id AS label
FROM wms.zones
WHERE (
    :value IS NOT NULL AND id = CAST(:value AS text)
) OR (
    :value IS NULL AND (:term = '' OR id ILIKE :term_prefix)
)
ORDER BY id
""".strip(),
        "min_term_length": 1,
        "default_limit": 20,
        "max_limit": 100,
    },
    {
        "code": "allocation_queue",
        "description": "Allocation queue rows by ID",
        "sql_query": """
SELECT id AS value, id::text AS label
FROM wms.allocation_queue
WHERE (
    :value IS NOT NULL AND id::text = CAST(:value AS text)
) OR (
    :value IS NULL AND (:term = '' OR id::text ILIKE :term_prefix)
)
ORDER BY id
""".strip(),
        "min_term_length": 1,
        "default_limit": 20,
        "max_limit": 100,
    },
]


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
    if not _table_exists("lookup_sources"):
        op.create_table(
            "lookup_sources",
            sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
            sa.Column("code", sa.Text(), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("sql_query", sa.Text(), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
            sa.Column("min_term_length", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("default_limit", sa.Integer(), nullable=False, server_default="20"),
            sa.Column("max_limit", sa.Integer(), nullable=False, server_default="100"),
            sa.Column("timeout_ms", sa.Integer(), nullable=False, server_default="1500"),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("CURRENT_TIMESTAMP"),
                nullable=False,
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("CURRENT_TIMESTAMP"),
                nullable=False,
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("code", name="uq_lookup_sources_code"),
            sa.CheckConstraint(
                "min_term_length >= 0",
                name="ck_lookup_sources_min_term_length_nonneg",
            ),
            sa.CheckConstraint(
                "default_limit >= 1 AND default_limit <= max_limit",
                name="ck_lookup_sources_default_limit_range",
            ),
            sa.CheckConstraint(
                "max_limit >= 1 AND max_limit <= 1000",
                name="ck_lookup_sources_max_limit_range",
            ),
            sa.CheckConstraint(
                "timeout_ms >= 100 AND timeout_ms <= 10000",
                name="ck_lookup_sources_timeout_ms",
            ),
            schema=SCHEMA,
        )

    if not _index_exists("lookup_sources", "ix_lookup_sources_code"):
        op.create_index(
            "ix_lookup_sources_code",
            "lookup_sources",
            ["code"],
            unique=False,
            schema=SCHEMA,
        )

    if not _index_exists("lookup_sources", "ix_lookup_sources_is_active"):
        op.create_index(
            "ix_lookup_sources_is_active",
            "lookup_sources",
            ["is_active"],
            unique=False,
            schema=SCHEMA,
        )

    _seed_lookup_sources()


def _seed_lookup_sources() -> None:
    bind = op.get_bind()
    insert_sql = sa.text(
        """
        INSERT INTO engine.lookup_sources (
            code,
            description,
            sql_query,
            is_active,
            min_term_length,
            default_limit,
            max_limit,
            timeout_ms,
            created_at,
            updated_at
        )
        VALUES (
            :code,
            :description,
            :sql_query,
            true,
            :min_term_length,
            :default_limit,
            :max_limit,
            :timeout_ms,
            CURRENT_TIMESTAMP,
            CURRENT_TIMESTAMP
        )
        ON CONFLICT (code) DO NOTHING
        """
    )
    for source in LOOKUP_SOURCE_SEEDS:
        bind.execute(
            insert_sql,
            {
                "code": source["code"],
                "description": source["description"],
                "sql_query": source["sql_query"],
                "min_term_length": source.get("min_term_length", 0),
                "default_limit": source.get("default_limit", 20),
                "max_limit": source.get("max_limit", 100),
                "timeout_ms": source.get("timeout_ms", 1500),
            },
        )


def downgrade() -> None:
    if _index_exists("lookup_sources", "ix_lookup_sources_is_active"):
        op.drop_index("ix_lookup_sources_is_active", table_name="lookup_sources", schema=SCHEMA)
    if _index_exists("lookup_sources", "ix_lookup_sources_code"):
        op.drop_index("ix_lookup_sources_code", table_name="lookup_sources", schema=SCHEMA)
    if _table_exists("lookup_sources"):
        op.drop_table("lookup_sources", schema=SCHEMA)
