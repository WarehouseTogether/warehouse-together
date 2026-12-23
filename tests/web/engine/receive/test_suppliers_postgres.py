"""Per-client suppliers on inbound orders, against a disposable PostgreSQL schema.

Run with RECEIVING_POSTGRES_TESTS=1. Business tables are untouched.
"""
import json
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import scoped_session, sessionmaker
from sqlalchemy.schema import CreateSchema, CreateTable, DropSchema

from Web.database import db
from Web.engine.receiving import order_documents
from Web.engine.receiving.order_validation import create_order_with_lines
from Web.models import (
    Clients, InboundOrders, InboundOrderLines, InboundShipmentLine, InboundShipments, Owners, Products, Receipts,
    Suppliers,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("RECEIVING_POSTGRES_TESTS") != "1",
    reason="requires PostgreSQL and permission to create an isolated test schema",
)

ROOT = Path(__file__).resolve().parents[4]
MIGRATION_SEED_SQL = """
INSERT INTO wms.suppliers (client_id, id, name, active)
SELECT DISTINCT o.client_id, io.supplier, io.supplier, TRUE
FROM wms.inbound_orders io
JOIN wms.owners o ON o.id = io.owner_id
WHERE io.supplier IS NOT NULL AND btrim(io.supplier) <> ''
"""


@pytest.fixture
def supplier_db(monkeypatch):
    from Web.config import SQLALCHEMY_DATABASE_URI

    schema = "suppliers_test_" + uuid4().hex
    engine = create_engine(os.environ.get("RECEIVING_POSTGRES_TEST_URL", SQLALCHEMY_DATABASE_URI))
    bind = engine.execution_options(schema_translate_map={"wms": schema, "engine": schema})
    sessions = None
    created = False
    try:
        with bind.begin() as connection:
            connection.execute(CreateSchema(schema))
            for model in (Clients, Owners, Suppliers, Products, InboundOrders, InboundOrderLines,
                          InboundShipments, InboundShipmentLine, Receipts):
                connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
        created = True
        sessions = scoped_session(sessionmaker(bind=bind))
        monkeypatch.setattr(db, "session", sessions)
        sessions.add_all([
            Clients(id="C1", name="Client 1"), Clients(id="C2", name="Client 2"),
            Owners(id="O1", name="Owner 1", client_id="C1"), Owners(id="O2", name="Owner 2", client_id="C2"),
            Suppliers(client_id="C1", id="ACME", name="Acme"),
            Suppliers(client_id="C1", id="OLD", name="Old Supplier", active=False),
            Suppliers(client_id="C2", id="BETA", name="Beta"),
        ])
        sessions.commit()
        yield SimpleNamespace(session=sessions, schema=schema)
    finally:
        if sessions is not None:
            sessions.remove()
        if created:
            with engine.begin() as connection:
                connection.execute(DropSchema(schema, cascade=True))
        engine.dispose()


def _scope(session):
    def resolve(owner_id, client_id=None):
        owner = session.get(Owners, owner_id)
        return session.get(Clients, owner.client_id), owner
    return resolve


def _create(session, order_id, supplier, owner_id="O1"):
    client, owner = _scope(session)(owner_id)
    return create_order_with_lines({"id": order_id, "supplier": supplier}, owner=owner, client=client,
                                   order_type="PURCHASE_ORDER")


def test_create_accepts_only_active_suppliers_of_the_order_client(supplier_db):
    session = supplier_db.session
    assert _create(session, "PO1", "  ACME ").supplier == "ACME"
    assert _create(session, "PO2", "").supplier is None
    with pytest.raises(ValueError, match="not found for client C1"):
        _create(session, "PO3", "BETA")
    with pytest.raises(ValueError, match="not found"):
        _create(session, "PO4", "Free text supplier")
    with pytest.raises(ValueError, match="inactive"):
        _create(session, "PO5", "OLD")


def test_update_keeps_an_inactive_supplier_but_cannot_assign_one(supplier_db):
    session = supplier_db.session
    session.add(InboundOrders(id="PO", owner_id="O1", type="PURCHASE_ORDER", status="OPEN", supplier="OLD"))
    session.commit()
    order = session.get(InboundOrders, "PO")
    resolve = _scope(session)

    order_documents.update_order(order, {"supplier": "OLD", "status": "OPEN"}, resolve_scope=resolve)
    order_documents.update_order(order, {"supplier": "ACME"}, resolve_scope=resolve)
    with pytest.raises(ValueError, match="inactive"):
        order_documents.update_order(order, {"supplier": "OLD"}, resolve_scope=resolve)
    session.rollback()
    order_documents.update_order(order, {"supplier": None}, resolve_scope=resolve)
    assert session.get(InboundOrders, "PO").supplier is None


def test_moving_an_order_to_another_client_requires_the_supplier_there(supplier_db):
    session = supplier_db.session
    session.add(InboundOrders(id="PO", owner_id="O1", type="PURCHASE_ORDER", status="OPEN", supplier="ACME"))
    session.commit()
    order = session.get(InboundOrders, "PO")
    with pytest.raises(ValueError, match="not found for client C2"):
        order_documents.update_order(order, {"owner_id": "O2"}, resolve_scope=_scope(session))
    session.rollback()
    order_documents.update_order(order, {"owner_id": "O2", "supplier": "BETA"}, resolve_scope=_scope(session))
    assert (order.owner_id, order.supplier) == ("O2", "BETA")


def test_migration_seeds_each_clients_existing_supplier_values(supplier_db):
    session = supplier_db.session
    session.query(Suppliers).delete()
    session.add_all([
        InboundOrders(id="A", owner_id="O1", supplier="ACME"),
        InboundOrders(id="B", owner_id="O1", supplier="ACME"),
        InboundOrders(id="C", owner_id="O2", supplier="ACME"),
        InboundOrders(id="D", owner_id="O2", supplier="  "),
        InboundOrders(id="E", owner_id="O2", supplier=None),
    ])
    session.commit()
    session.execute(text(MIGRATION_SEED_SQL.replace("wms.", supplier_db.schema + ".")))
    rows = session.query(Suppliers.client_id, Suppliers.id, Suppliers.name, Suppliers.active).order_by(
        Suppliers.client_id).all()
    assert rows == [("C1", "ACME", "ACME", True), ("C2", "ACME", "ACME", True)]


def test_lookup_source_lists_active_suppliers_of_the_owners_client(supplier_db):
    sources = json.loads((ROOT / "deployment/engine_setup/manifest.json").read_text())["lookup_sources"]
    sql = next(row["sql_query"] for row in sources if row["code"] == "suppliers_for_owner")
    sql = sql.replace("wms.", supplier_db.schema + ".")

    def run(owner_id, term="", value=None):
        params = {"owner_id": owner_id, "term": term, "term_like": f"%{term}%", "value": value}
        return [tuple(row) for row in supplier_db.session.execute(text(sql), params)]

    assert run("O1") == [("ACME", "Acme")]
    assert run("O2") == [("BETA", "Beta")]
    assert run("") == []
    assert run("O1", term="zzz") == []
    # A saved inactive supplier still resolves to its label on the edit form.
    assert run("O1", value="OLD") == [("OLD", "Old Supplier")]
    assert run("O2", value="ACME") == []
