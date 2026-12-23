import os
import sys
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool, text

# Ensure imports work regardless of working directory.
WEB_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ROOT_DIR = os.path.abspath(os.path.join(WEB_DIR, ".."))
for path in (WEB_DIR, ROOT_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)

# Alembic Config object (accesses values in alembic.ini)
config = context.config

# Interpret the config file for Python logging.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)


def _get_database_url() -> str:
    """
    Prefer the app's config-driven URL (supports schemas + search_path),
    and fall back to env var if needed.
    """
    try:
        from Web.config import SQLALCHEMY_DATABASE_URI
        # Strip query params (e.g., search_path) for Alembic reflection
        # so schemas are reflected explicitly.
        return SQLALCHEMY_DATABASE_URI.split("?", 1)[0]
    except Exception:
        return os.environ.get("SQLALCHEMY_DATABASE_URI", "")


ALLOWED_SCHEMAS = {"public", "wms", "engine"}
PUBLIC_TABLES = {"alembic_version", "role", "roles_users", "user", "scheduled_jobs"}


# Planning tables are created by the SQL files in Web/alembic/sql and have no models.
SQL_ONLY_TABLES = {
    "labour_absences", "labour_activities", "labour_shift_blocks", "labour_shift_patterns", "labour_shifts",
    "labour_skill_levels", "labour_skills", "labour_teams", "labour_workload_factors", "order_forecast",
    "order_types", "user_activity_log", "user_labour_skills", "user_shift_patterns",
}
SQL_ONLY_INDEXES = {
    "ix_allocations_allocation_queue_id", "ix_handset_process_installs_category", "ix_reason_code_type_links_type_code",
    "ix_waves_clustering_requested_pending", "ix_wms_count_results_owner_id", "planning_open_orders",
    "planning_order_arrivals",
}
SQL_ONLY_COLUMNS = {("handset_process_installs", "category"), ("user", "contracted_weekly_hours"), ("user", "team_id")}


def _sql_only(obj, name, type_) -> bool:
    if type_ == "table":
        return name in SQL_ONLY_TABLES
    table = obj.table.name
    if type_ == "column":
        return (table, name) in SQL_ONLY_COLUMNS
    if type_ == "foreign_key_constraint":
        return table == "user" and [c.name for c in obj.columns] == ["team_id"]
    return type_ == "index" and name in SQL_ONLY_INDEXES


def _object_schema(obj) -> str:
    schema = getattr(obj, "schema", None)
    if schema is None:
        table = getattr(obj, "table", None)
        schema = getattr(table, "schema", None)
    return str(schema) if schema is not None else "public"


def include_name(name, type_, parent_names):
    schema = parent_names.get("schema_name")
    if schema is None:
        return True
    schema = str(schema)

    if schema not in ALLOWED_SCHEMAS:
        return False

    if type_ == "table" and name in ["apscheduler_jobs", "scheduled_jobs"]:
        return False

    if type_ == "table" and schema == "public" and name not in PUBLIC_TABLES:
        return False

    return True


def include_object(object, name, type_, reflected, compare_to):
    """Limit autogenerate to public/wms/engine schemas only."""
    # Catalog sync owns these two tables outside the SQLAlchemy metadata.
    if type_ == "table" and reflected and compare_to is None and object.schema == "engine":
        if name in {"handset_process_catalog_state", "page_catalog_state"}:
            return False

    if reflected and compare_to is None and _sql_only(object, name, type_):
        return False

    # PostgreSQL folds UNIQUE(id) into an identical PRIMARY KEY(id).
    if type_ == "unique_constraint" and not reflected and name is None:
        if object.columns.keys() == object.table.primary_key.columns.keys():
            return False

    schema = _object_schema(object)
    if schema == "public" and compare_to is not None:
        schema = _object_schema(compare_to)

    if schema not in ALLOWED_SCHEMAS:
        return False

    if type_ == "table" and name in ["apscheduler_jobs", "scheduled_jobs"]:
        return False

    if type_ == "table" and schema == "public" and name not in PUBLIC_TABLES:
        return False

    return True


# Import models so metadata is populated.
from Web.database import db  # noqa: E402
import Web.models  # noqa: F401,E402
import Web.printing.models  # noqa: F401,E402
import Scheduler.models  # noqa: F401,E402

target_metadata = db.metadata


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = _get_database_url()
    if url:
        config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))

    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_schemas=True,
        include_name=include_name,
        include_object=include_object,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    url = _get_database_url()
    if url:
        config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))

    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        # Ensure default schema is public so inspection doesn't treat
        # wms/engine tables as "default" via search_path.
        connection.execute(text("SET search_path TO public"))
        connection.commit()

        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_schemas=True,
            include_name=include_name,
            include_object=include_object,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
