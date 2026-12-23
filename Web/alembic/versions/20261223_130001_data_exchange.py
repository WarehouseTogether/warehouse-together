"""Configurable import and export: file layouts, and a history of imported files.

Revision ID: 20261223_130001
Revises: 20261223_120001
"""
from alembic import op

revision = "20261223_130001"
down_revision = "20261223_120001"
branch_labels = None
depends_on = None

STANDARD = (
    ("Items – standard", "products", "ADD_UPDATE"),
    ("Item barcodes – standard", "product_barcodes", "ADD_UPDATE"),
    ("Item pack sizes – standard", "product_pack_sizes", "ADD_UPDATE"),
    ("Locations – standard", "locations", "ADD_UPDATE"),
    ("Suppliers – standard", "suppliers", "ADD_UPDATE"),
    ("Orders – standard", "orders", "ADD"),
    ("Purchase orders – standard", "inbound_orders", "ADD"),
    ("Stock to add – standard", "stock", "ADD"),
)


def add_standard_layouts(connection):
    for name, source, mode in STANDARD:
        connection.exec_driver_sql(f"""INSERT INTO engine.data_layouts (name, direction, source, mode, is_standard)
            VALUES ('{name}', 'IMPORT', '{source}', '{mode}', true)""")


def upgrade():
    op.execute("""
    CREATE TABLE engine.data_layouts (
        id bigserial PRIMARY KEY,
        name text NOT NULL UNIQUE,
        direction text NOT NULL CONSTRAINT ck_data_layouts_direction CHECK (direction IN ('IMPORT', 'EXPORT')),
        source text NOT NULL,
        is_standard boolean NOT NULL DEFAULT false,
        active boolean NOT NULL DEFAULT true,
        file_format text NOT NULL DEFAULT 'xlsx' CONSTRAINT ck_data_layouts_file_format CHECK (file_format IN ('xlsx', 'csv')),
        date_order text NOT NULL DEFAULT 'DMY' CONSTRAINT ck_data_layouts_date_order CHECK (date_order IN ('DMY', 'MDY', 'YMD')),
        mode text NOT NULL DEFAULT 'ADD_UPDATE' CONSTRAINT ck_data_layouts_mode CHECK (mode IN ('ADD', 'UPDATE', 'ADD_UPDATE')),
        heading_row integer NOT NULL DEFAULT 1 CONSTRAINT ck_data_layouts_heading_row CHECK (heading_row >= 0 AND heading_row <= 50),
        all_or_nothing boolean NOT NULL DEFAULT false,
        file_headings jsonb,
        notes text,
        created_by text,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX ix_engine_data_layouts_source ON engine.data_layouts (source);
    CREATE TABLE engine.data_layout_columns (
        id bigserial PRIMARY KEY,
        layout_id bigint NOT NULL REFERENCES engine.data_layouts (id) ON DELETE CASCADE,
        position integer NOT NULL,
        field text,
        heading text,
        used boolean NOT NULL DEFAULT true,
        default_value text,
        value_map text
    );
    CREATE INDEX ix_engine_data_layout_columns_layout_id ON engine.data_layout_columns (layout_id);
    CREATE TABLE engine.data_runs (
        id bigserial PRIMARY KEY,
        layout_id bigint REFERENCES engine.data_layouts (id) ON DELETE SET NULL,
        layout_name text NOT NULL,
        source text NOT NULL,
        file_name text NOT NULL,
        file_hash text NOT NULL,
        headings jsonb NOT NULL,
        mode text NOT NULL,
        all_or_nothing boolean NOT NULL DEFAULT false,
        status text NOT NULL DEFAULT 'CHECKED' CONSTRAINT ck_data_runs_status
            CHECK (status IN ('CHECKED', 'LOADED', 'PART_LOADED', 'DISCARDED')),
        ready_count integer NOT NULL DEFAULT 0,
        loaded_count integer NOT NULL DEFAULT 0,
        skipped_count integer NOT NULL DEFAULT 0,
        problem_count integer NOT NULL DEFAULT 0,
        notes text,
        created_by text,
        created_at timestamptz NOT NULL DEFAULT now(),
        loaded_by text,
        loaded_at timestamptz
    );
    CREATE INDEX ix_engine_data_runs_file_hash ON engine.data_runs (file_hash);
    CREATE INDEX ix_engine_data_runs_created_at ON engine.data_runs (created_at);
    CREATE TABLE engine.data_run_records (
        id bigserial PRIMARY KEY,
        run_id bigint NOT NULL REFERENCES engine.data_runs (id) ON DELETE CASCADE,
        row_number integer NOT NULL,
        record_key text,
        status text NOT NULL CONSTRAINT ck_data_run_records_status CHECK (status IN ('READY', 'PROBLEM', 'SKIPPED', 'LOADED')),
        message text,
        record jsonb NOT NULL,
        file_rows jsonb NOT NULL
    );
    CREATE INDEX ix_engine_data_run_records_run_id ON engine.data_run_records (run_id);
    """)
    add_standard_layouts(op.get_bind())


def downgrade():
    op.execute("""
    DROP TABLE engine.data_run_records;
    DROP TABLE engine.data_runs;
    DROP TABLE engine.data_layout_columns;
    DROP TABLE engine.data_layouts;
    """)
