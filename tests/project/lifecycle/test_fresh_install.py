"""A fresh install is built from the models, so it must be told about every migration."""

from enum import Enum
from pathlib import Path

import sqlalchemy as sa
from alembic.script import ScriptDirectory

from Web.page_system.catalog import bootstrap

ROOT = Path(__file__).resolve().parents[3]


def test_fresh_install_covers_every_migration():
    head = ScriptDirectory(str(ROOT / "Web/alembic")).get_current_head()
    assert bootstrap.COVERS_THROUGH == head, (
        "A migration was added. Check that a fresh install gets its functions, triggers and starting rows "
        "(Web/page_system/catalog/bootstrap.py), then update COVERS_THROUGH."
    )


def test_release_package_includes_files_the_app_reads():
    kept = (ROOT / ".dockerignore").read_text().splitlines()
    assert "!Web/alembic/sql/*.sql" in kept
    assert "!Web/templates/**/*.txt" in kept


class Status(str, Enum):
    WAITING = "W"


def test_model_defaults_become_database_defaults():
    metadata = sa.MetaData()
    sa.Table(
        "example",
        metadata,
        sa.Column("id", sa.Integer, primary_key=True, default=1),
        sa.Column("active", sa.Boolean, default=True),
        sa.Column("label", sa.Text, default="it's new"),
        sa.Column("status", sa.Enum(Status, native_enum=False), default=Status.WAITING),
        sa.Column("code", sa.String, default=Status.WAITING),
        sa.Column("settings", sa.JSON, default=dict),
        sa.Column("token", sa.Text, default=lambda: "different every time"),
        sa.Column("kept", sa.Text, default="a", server_default="b"),
        schema="wms",
    )
    statements = []

    class Connection:
        def exec_driver_sql(self, sql, execution_options=None):
            statements.append(sql.split("ALTER COLUMN ")[1])

    bootstrap.set_column_defaults(Connection(), metadata)
    assert statements == [
        "\"active\" SET DEFAULT 'True'",
        "\"label\" SET DEFAULT 'it''s new'",
        "\"status\" SET DEFAULT 'WAITING'",
        "\"code\" SET DEFAULT 'W'",
        "\"settings\" SET DEFAULT '{}'",
    ]
