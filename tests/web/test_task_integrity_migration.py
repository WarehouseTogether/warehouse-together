import importlib

from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from Web.models import TaskDetail, TaskHeader


MIGRATION_NAME = "Web.alembic.versions.20260815_130001_reconcile_task_completion_integrity"


def test_task_models_declare_terminal_fact_constraints():
    header_constraints = {
        constraint.name: str(constraint.sqltext)
        for constraint in TaskHeader.__table__.constraints
        if constraint.name and hasattr(constraint, "sqltext")
    }
    detail_constraints = {
        constraint.name: str(constraint.sqltext)
        for constraint in TaskDetail.__table__.constraints
        if constraint.name and hasattr(constraint, "sqltext")
    }

    assert header_constraints["ck_task_header_complete_requires_completed_at"] == (
        "status <> 'COMPLETE' OR completed_at IS NOT NULL"
    )
    assert detail_constraints["ck_task_detail_complete_requires_actual_quantity"] == (
        "status <> 'COMPLETE' OR actual_quantity IS NOT NULL"
    )


def test_task_integrity_migration_repairs_before_adding_checks():
    migration = importlib.import_module(MIGRATION_NAME)
    source = open(migration.__file__, encoding="utf-8").read()

    assert migration.down_revision == "20260815_120001"
    assert "planned_quantity" in source
    assert "completed_at=completion_time" in source
    assert "reopened due to open detail" in source
    assert "completed_at=headers.c.creation_date" in source
    assert "Cannot reconcile" in source
    assert migration.HEADER_COMPLETION_CHECK in source
    assert migration.DETAIL_QUANTITY_CHECK in source

    header_sql = str(
        CreateTable(TaskHeader.__table__).compile(dialect=postgresql.dialect())
    )
    detail_sql = str(
        CreateTable(TaskDetail.__table__).compile(dialect=postgresql.dialect())
    )
    assert migration.HEADER_COMPLETION_CHECK in header_sql
    assert migration.DETAIL_QUANTITY_CHECK in detail_sql
