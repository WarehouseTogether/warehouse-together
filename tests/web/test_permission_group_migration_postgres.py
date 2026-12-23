"""Run the real consolidation against a disposable schema, never business rows."""

import importlib
import os
from uuid import uuid4

import pytest
import sqlalchemy as sa

from Web.config import SQLALCHEMY_DATABASE_URI

migration = importlib.import_module("Web.alembic.versions.20261004_120001_consolidate_builtin_permission_groups")
pytestmark = pytest.mark.skipif(os.environ.get("STOCK_POSTGRES_TESTS") != "1", reason="requires isolated PostgreSQL")


@pytest.fixture(params=[True, False], ids=["custom-grants-in-baseline", "custom-grants-added-later"])
def database(request):
    schema = "permission_groups_test_" + uuid4().hex
    engine = sa.create_engine(os.environ.get("TASK_POSTGRES_TEST_URL", SQLALCHEMY_DATABASE_URI))
    metadata = sa.MetaData(schema=schema)
    roles = sa.Table(
        "role",
        metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.Text, unique=True),
        sa.Column("description", sa.Text),
    )
    pages = sa.Table("pages", metadata, sa.Column("id", sa.Integer, primary_key=True), sa.Column("name", sa.Text))
    processes = sa.Table(
        "handset_processes",
        metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("script_location", sa.Text),
        sa.Column("process_key", sa.Text),
        sa.Column("description", sa.Text),
        sa.Column("category", sa.Text),
        sa.Column("is_template", sa.Boolean),
        sa.Column("is_library", sa.Boolean),
    )
    installs = sa.Table(
        "handset_process_installs",
        metadata,
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("process_id", sa.Integer, sa.ForeignKey(processes.c.id)),
        sa.Column("menu_path", sa.Text),
        sa.Column("display_name", sa.Text),
        sa.Column("sort_order", sa.Integer),
        sa.Column("active", sa.Boolean),
        sa.Column("settings", sa.JSON),
        sa.Column("category", sa.Text),
    )
    tables = {t.name: t for t in (roles, pages, processes, installs)}
    for name, target, column in (
        ("roles_users", None, "user_id"),
        ("page_permissions", pages, "page_id"),
        ("roles_handset_process_installs", installs, "install_id"),
    ):
        target_column = (
            sa.Column(column, sa.Integer, sa.ForeignKey(target.c.id))
            if target is not None
            else sa.Column(column, sa.Integer)
        )
        tables[name] = sa.Table(
            name,
            metadata,
            sa.Column("id", sa.Integer, primary_key=True),
            target_column,
            sa.Column("role_id", sa.Integer, sa.ForeignKey(roles.c.id)),
        )
    tables["engine_setup_catalog_state"] = sa.Table(
        "engine_setup_catalog_state",
        metadata,
        sa.Column("item_type", sa.Text, primary_key=True),
        sa.Column("item_key", sa.Text, primary_key=True),
        sa.Column("metadata_hash", sa.Text),
    )
    tables["handset_process_catalog_state"] = sa.Table(
        "handset_process_catalog_state",
        metadata,
        sa.Column("script_location", sa.Text, primary_key=True),
        sa.Column("install_id", sa.Integer),
        sa.Column("metadata_hash", sa.Text),
    )
    try:
        with engine.begin() as conn:
            conn.execute(sa.schema.CreateSchema(schema))
            metadata.create_all(conn)
        with engine.begin() as conn:
            names = [
                "admin",
                "user",
                "receiver",
                "picker",
                "inventory_controller",
                "configurator",
                "supervisor",
                "cold_store",
                "operative",
            ]
            conn.execute(roles.insert(), [{"name": name} for name in names])
            ids = dict(conn.execute(sa.select(roles.c.name, roles.c.id)).all())
            assignments = {
                1: ["user", "receiver", "picker", "operative"],
                2: ["inventory_controller"],
                3: ["configurator", "supervisor"],
                4: ["admin"],
                5: ["cold_store"],
            }
            conn.execute(
                tables["roles_users"].insert(),
                [{"user_id": user, "role_id": ids[name]} for user, names in assignments.items() for name in names],
            )
            conn.execute(
                pages.insert(),
                [
                    {"id": 1, "name": "users"},
                    {"id": 2, "name": "qc_queue"},
                    {"id": 3, "name": "inbound_process_overview"},
                    {"id": 4, "name": "custom_cold_page"},
                ],
            )
            conn.execute(
                tables["page_permissions"].insert(),
                [
                    {"page_id": page, "role_id": ids[name]}
                    for page, name in [
                        (1, "configurator"),
                        (1, "cold_store"),
                        (2, "receiver"),
                        (3, "receiver"),
                        (4, "cold_store"),
                    ]
                ],
            )
            for index, script in enumerate(["Stock/inventory_adjustment.py", "Receive/receive_purchase_order.py"], 1):
                conn.execute(
                    processes.insert().values(
                        id=index,
                        script_location=script,
                        process_key=f"test.{index}",
                        description="Test process",
                        category="Test",
                        is_template=False,
                        is_library=False,
                    )
                )
                install = dict(
                    id=index,
                    process_id=index,
                    menu_path=f"1.{index}",
                    display_name="Test",
                    sort_order=1,
                    active=True,
                    settings={"preserved": "custom setting"},
                    category="Test",
                )
                conn.execute(installs.insert().values(**install))
                conn.execute(
                    tables["roles_handset_process_installs"].insert(),
                    [{"install_id": index, "role_id": ids[name]} for name in ["user", "cold_store"]],
                )
                payload = {
                    key: install[key]
                    for key in ("menu_path", "display_name", "sort_order", "active", "settings", "category")
                }
                payload["roles"] = ["cold_store", "user"] if request.param else ["user"]
                conn.execute(
                    tables["engine_setup_catalog_state"]
                    .insert()
                    .values(
                        item_type="handset_install",
                        item_key=f"test.{index}::1.{index}",
                        metadata_hash=migration._hash(payload) if index == 1 else "locally-edited",
                    )
                )
                process_payload = dict(
                    name="Test",
                    description="Test process",
                    category="Test",
                    default_menu_path=f"1.{index}",
                    script_location=script,
                    process_key=f"test.{index}",
                    settings=install["settings"],
                    active=True,
                    is_template=False,
                    is_library=False,
                    sort_order=1,
                    roles=["cold_store", "user"] if request.param else ["user"],
                )
                conn.execute(
                    tables["handset_process_catalog_state"]
                    .insert()
                    .values(
                        script_location=script,
                        install_id=index,
                        metadata_hash=migration._hash(process_payload) if index == 1 else "locally-edited",
                    )
                )
            yield conn, schema, tables, ids
    finally:
        with engine.begin() as conn:
            conn.execute(sa.schema.DropSchema(schema, cascade=True, if_exists=True))
        engine.dispose()


def linked(conn, tables, table_name, key, record):
    links, roles = tables[table_name], tables["role"]
    return list(
        conn.execute(sa.select(roles.c.name).select_from(links.join(roles)).where(links.c[key] == record)).scalars()
    )


def test_migration_merges_memberships_and_preserves_custom_roles(database):
    conn, schema, tables, ids = database
    migration.consolidate(conn, schema, schema)
    assert set(conn.execute(sa.select(tables["role"].c.name)).scalars()) == set(migration.BUILTIN_ROLES) | {
        "cold_store"
    }
    assert linked(conn, tables, "roles_users", "user_id", 1) == ["operative"]
    assert linked(conn, tables, "roles_users", "user_id", 2) == ["stock_control"]
    assert linked(conn, tables, "roles_users", "user_id", 3) == ["superuser"]
    assert linked(conn, tables, "roles_users", "user_id", 4) == ["admin"]
    assert linked(conn, tables, "roles_users", "user_id", 5) == ["cold_store"]
    assert linked(conn, tables, "roles_users", "user_id", 6) == []
    assert (
        conn.execute(sa.select(tables["role"].c.id).where(tables["role"].c.name == "cold_store")).scalar_one()
        == ids["cold_store"]
    )
    migration.consolidate(conn, schema, schema)
    assert linked(conn, tables, "roles_users", "user_id", 1) == ["operative"]


def test_migration_sets_page_and_handset_boundaries_without_changing_settings(database):
    conn, schema, tables, _ = database
    migration.consolidate(conn, schema, schema)
    assert set(linked(conn, tables, "page_permissions", "page_id", 1)) == {"admin", "cold_store"}
    assert set(linked(conn, tables, "page_permissions", "page_id", 2)) == {"stock_control", "superuser"}
    assert set(linked(conn, tables, "page_permissions", "page_id", 3)) == {"operative", "stock_control", "superuser"}
    assert linked(conn, tables, "page_permissions", "page_id", 4) == ["cold_store"]
    assert set(linked(conn, tables, "roles_handset_process_installs", "install_id", 1)) == {
        "admin",
        "stock_control",
        "superuser",
        "cold_store",
    }
    assert set(linked(conn, tables, "roles_handset_process_installs", "install_id", 2)) == {
        "admin",
        "operative",
        "stock_control",
        "superuser",
        "cold_store",
    }
    assert all(
        value == {"preserved": "custom setting"}
        for value in conn.execute(sa.select(tables["handset_process_installs"].c.settings)).scalars()
    )


def test_migration_only_advances_unchanged_catalog_hashes(database):
    conn, schema, tables, _ = database
    before = dict(
        conn.execute(
            sa.select(
                tables["engine_setup_catalog_state"].c.item_key, tables["engine_setup_catalog_state"].c.metadata_hash
            )
        ).all()
    )
    process_before = dict(
        conn.execute(
            sa.select(
                tables["handset_process_catalog_state"].c.script_location,
                tables["handset_process_catalog_state"].c.metadata_hash,
            )
        ).all()
    )
    migration.consolidate(conn, schema, schema)
    after = dict(
        conn.execute(
            sa.select(
                tables["engine_setup_catalog_state"].c.item_key, tables["engine_setup_catalog_state"].c.metadata_hash
            )
        ).all()
    )
    assert before["test.1::1.1"] != after["test.1::1.1"]
    assert after["test.2::1.2"] == "locally-edited"
    process_after = dict(
        conn.execute(
            sa.select(
                tables["handset_process_catalog_state"].c.script_location,
                tables["handset_process_catalog_state"].c.metadata_hash,
            )
        ).all()
    )
    assert process_before["Stock/inventory_adjustment.py"] != process_after["Stock/inventory_adjustment.py"]
    assert process_after["Receive/receive_purchase_order.py"] == "locally-edited"


def test_legacy_install_without_process_key_keeps_admin_move_restriction(database):
    conn, schema, tables, ids = database
    conn.execute(
        tables["handset_processes"]
        .insert()
        .values(
            id=3,
            script_location="Move/move_lp.py",
            process_key=None,
            description="Move",
            category="Move",
            is_template=False,
            is_library=False,
        )
    )
    conn.execute(
        tables["handset_process_installs"]
        .insert()
        .values(
            id=3,
            process_id=3,
            menu_path="9. Admin/1. Move Picked Totes",
            display_name="Move Picked Totes",
            sort_order=1,
            active=True,
            settings={"allow_move_allocated_stock": True},
            category="Admin",
        )
    )
    conn.execute(tables["roles_handset_process_installs"].insert().values(install_id=3, role_id=ids["user"]))
    migration.consolidate(conn, schema, schema)
    assert set(linked(conn, tables, "roles_handset_process_installs", "install_id", 3)) == {"admin", "superuser"}
