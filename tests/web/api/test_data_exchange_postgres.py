"""Importing through the real save functions, against disposable PostgreSQL schemas."""

import os
from itertools import count
from types import SimpleNamespace

import pytest
from sqlalchemy.schema import CreateTable

from tests.web.api.test_ingestion_postgres import ingestion_app  # noqa: F401
from Web import models as m
from Web.data_exchange import files, imports, layouts
from Web.data_exchange.work import one_transaction
from Web.database import db

pytestmark = pytest.mark.skipif(
    os.environ.get("API_INTEGRATION_POSTGRES_TESTS") != "1", reason="requires isolated PostgreSQL schemas"
)


@pytest.fixture
def session(ingestion_app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(imports, "check_allowed", lambda _kind: None)
    with ingestion_app.test_request_context():
        with db.engine.begin() as connection:
            for model in (m.DataLayout, m.DataLayoutColumn, m.DataRun, m.DataRunRecord, m.Suppliers):
                connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
        db.session.add(m.UOM(code="EA", name="Each", active=True))
        db.session.commit()
        yield db.session


names = count()


def layout(source, **values):
    row = m.DataLayout(name=f"{source} {next(names)}", direction="IMPORT", source=source,
                       **{"mode": "ADD_UPDATE", "date_order": "DMY", "file_format": "xlsx", "heading_row": 1, **values})
    db.session.add(row)
    db.session.commit()
    return row.id


def check(layout_id, *rows):
    return imports.check_file(layout_id, "file.csv", files.write_table(rows[0], rows[1:], "csv"), user="me")


def results(run):
    return [(row.record_key, row.status, row.message) for row in
            m.DataRunRecord.query.filter_by(run_id=run.id).order_by(m.DataRunRecord.id)]


ITEMS = ["Item code", "Description", "Client", "Barcode"]


def test_checking_saves_nothing_and_loading_saves_the_good_records(session):
    run = check(layout("products"), ITEMS, ["NEW", "New one", "C", "111"], ["BAD", "", "C", ""], ["SKU", "Renamed", "C", ""])
    assert results(run) == [("NEW", "READY", "New item"), ("BAD", "PROBLEM", "Description: missing"),
                            ("SKU", "READY", "Changes description")]
    assert session.get(m.Products, "NEW") is None and session.get(m.Products, "SKU").description == "Widget"
    run = imports.load_run(run.id, user="you")
    assert (run.status, run.loaded_count, run.problem_count, run.loaded_by) == ("PART_LOADED", 2, 1, "you")
    assert session.get(m.Products, "NEW").description == "New one" and session.get(m.Products, "SKU").description == "Renamed"
    assert m.ProductBarcode.query.one().is_primary
    with pytest.raises(ValueError, match="already been loaded"):
        imports.load_run(run.id)


def test_a_refused_record_leaves_nothing_of_itself_behind(session):
    session.add(m.ProductBarcode(product_id="SKU", barcode="111", active=True, is_primary=True))
    session.commit()
    # The item itself saves, and commits, before its barcode is refused.
    run = check(layout("products"), ITEMS, ["NEW", "New one", "C", "111"], ["OK", "Fine", "C", ""])
    assert results(run)[0] == ("NEW", "PROBLEM", "Barcode 111 already belongs to item SKU")
    imports.load_run(run.id)
    assert session.get(m.Products, "NEW") is None and session.get(m.Products, "OK") is not None


def test_a_record_that_became_wrong_after_checking_is_reported_not_saved(session):
    run = check(layout("products"), ITEMS, ["NEW", "New one", "C", "111"], ["OK", "Fine", "C", ""])
    session.add(m.ProductBarcode(product_id="SKU", barcode="111", active=True, is_primary=True))
    session.commit()
    run = imports.load_run(run.id)
    assert [row[1] for row in results(run)] == ["PROBLEM", "LOADED"] and session.get(m.Products, "NEW") is None

    run = check(layout("products", all_or_nothing=True), ITEMS, ["A", "One", "C", ""], ["B", "Two", "C", "222"])
    session.add(m.ProductBarcode(product_id="SKU", barcode="222", active=True, is_primary=False))
    session.commit()
    with pytest.raises(ValueError, match="Nothing was loaded. Row 3"):
        imports.load_run(run.id)
    assert session.get(m.Products, "A") is None and session.get(m.DataRun, run.id).status == "CHECKED"


def test_all_or_nothing_is_refused_while_there_are_problems(session):
    run = check(layout("products", all_or_nothing=True), ITEMS, ["A", "One", "C", ""], ["B", "", "C", ""])
    with pytest.raises(ValueError, match="whole file or nothing"):
        imports.load_run(run.id)
    assert session.get(m.Products, "A") is None


ORDER = ["Order number", "Customer", "Ship by", "Item code", "Quantity", "Client", "Postcode"]


def test_order_rows_group_by_number(session):
    run = check(layout("orders", mode="ADD"), ORDER,
                ["O1", "Ann", "24/12/2026", "SKU", 2, "C", "AB1"], ["O1", "", "", "SKU", 3, "", ""],
                ["O2", "Ann", "24/12/2026", "SKU", 1, "C", ""], ["O2", "Bob", "", "SKU", 1, "", ""],
                ["O3", "Ann", "24/12/2026", "NOPE", 1, "C", ""])
    assert [(key, status) for key, status, _ in results(run)] == [("O1", "READY"), ("O2", "PROBLEM"), ("O3", "PROBLEM")]
    assert "'Bob' differs from 'Ann' on row 4" in results(run)[1][2] and "NOPE" in results(run)[2][2]
    imports.load_run(run.id)
    order = session.get(m.Orders, "O1")
    assert order.delivery_postcode == "AB1" and sorted(line.ordered_quantity for line in order.orderlines) == [2, 3]
    # The problem file holds whole orders, so it can be corrected and imported again.
    _name, content = imports.problem_file(run.id)
    headings, rows = files.read_table(content)
    assert headings[-1] == "Problem" and [cells[0] for _, cells in rows] == ["O2", "O2", "O3"]
    again = check(layout("orders", mode="ADD"), headings, *[cells for _, cells in rows])
    assert "Problem" in again.notes


def test_updating_orders_changes_and_adds_lines(session):
    add = check(layout("orders", mode="ADD"), ORDER, ["O1", "Ann", "24/12/2026", "SKU", 2, "C", ""])
    imports.load_run(add.id)
    m.Products.query.filter_by(id="OTHER-SKU").update({"client_id": "C"})
    session.commit()
    both = layout("orders")
    rows = (["O1", "Ann", "", "SKU", 5, "", ""], ["O1", "", "", "OTHER-SKU", 1, "", ""])
    run = check(both, ORDER, *rows)
    assert results(run) == [("O1", "READY", "1 line changed; 1 line added")]
    imports.load_run(run.id)
    assert {line.product_id: line.ordered_quantity for line in session.get(m.Orders, "O1").orderlines} == {"SKU": 5, "OTHER-SKU": 1}
    assert results(check(both, ORDER, *rows)) == [("O1", "SKIPPED", "No changes")]


def test_purchase_orders_make_up_line_references(session):
    session.add(m.Suppliers(client_id="C", id="ACME", name="Acme", active=True))
    session.commit()
    run = check(layout("inbound_orders", mode="ADD"), ["Purchase order", "Supplier code", "Item code", "Quantity", "Client"],
                ["P9", "ACME", "SKU", 4, "C"], ["P9", "", "SKU", 6, ""], ["P8", "NOBODY", "SKU", 4, "C"])
    assert [row[1] for row in results(run)] == ["READY", "PROBLEM"]
    imports.load_run(run.id)
    assert [(line.id, line.expected_quantity) for line in m.InboundOrderLines.query.filter_by(inbound_order_id="P9").order_by(m.InboundOrderLines.id)] \
        == [("P9-1", 4), ("P9-2", 6)]


def test_modes(session):
    rows = (ITEMS, ["SKU", "Renamed", "C", ""], ["NEW", "New one", "C", ""])
    assert [row[1] for row in results(check(layout("products", mode="ADD"), *rows))] == ["SKIPPED", "READY"]
    assert [row[1] for row in results(check(layout("products", mode="UPDATE"), *rows))] == ["READY", "PROBLEM"]


def test_a_users_own_layout(session):
    row = layouts.create_layout({"name": "Shop", "direction": "IMPORT", "source": "products", "heading_row": 1},
                                sample=files.write_table(["Ref", "Title", "Live"], [["A", "Thing", "J"]], "xlsx"))
    session.commit()
    columns = {column.field: column for column in row.columns}
    assert columns["description"].heading == "Title" and not columns["weight"].used and columns["id"].heading is None
    layouts.update_column(columns["id"], {"heading": "ref ", "used": True})
    layouts.update_column(columns["active"], {"heading": "Live", "used": False, "value_map": "J = yes"})
    layouts.update_column(columns["client_id"], {"default_value": "C", "used": True})
    with pytest.raises(ValueError, match="always needed"):
        layouts.update_column(columns["id"], {"heading": "ref", "used": False})
    session.rollback()
    layouts.update_column(columns["id"], {"heading": "ref ", "used": True})
    layouts.update_column(columns["active"], {"heading": "Live", "used": False, "value_map": "J = yes"})
    layouts.update_column(columns["client_id"], {"default_value": "C", "used": True})
    session.commit()
    run = check(row.id, ["REF", "Title", "Live"], ["A", "Thing", "J"], ["B", "Other", "?"])
    assert [(key, status) for key, status, _ in results(run)] == [("A", "READY"), ("B", "PROBLEM")]
    imports.load_run(run.id)
    item = session.get(m.Products, "A")
    assert (item.client_id, item.active, item.description) == ("C", True, "Thing")
    with pytest.raises(ValueError, match="no column for Item code"):
        check(row.id, ["Wrong"], ["A"])


def test_standard_layouts_are_copied_not_changed(session):
    standard = session.get(m.DataLayout, layout("products", is_standard=True))
    with pytest.raises(ValueError, match="cannot be changed"):
        layouts.get_layout(standard.id, editable=True)
    copy = layouts.copy_layout(standard, "Mine")
    assert not copy.is_standard and [column.heading for column in copy.columns][:2] == ["Item code", "Description"]


def test_only_people_who_may_enter_a_record_may_import_it(monkeypatch):
    import flask_security

    def as_role(name):
        monkeypatch.setattr(flask_security, "current_user", SimpleNamespace(
            is_authenticated=True, active=True, roles=[SimpleNamespace(name=name)]))

    kinds = imports.record_type("orders"), imports.record_type("stock")
    as_role("shift_manager")
    for kind in kinds:
        imports.check_allowed(kind)
    as_role("stock_control")
    imports.check_allowed(kinds[1])
    with pytest.raises(ValueError, match="permission to import orders"):
        imports.check_allowed(kinds[0])


def test_allocation_waits_until_the_whole_file_is_saved(session, monkeypatch):
    from Web.engine.allocation import opportunities

    handed = []
    monkeypatch.setattr(opportunities, "_schedule", lambda: handed.append(True))
    opportunities.clear_pending_opportunities()
    for save in (False, True):
        with one_transaction(save=save) as inner:
            opportunities.register_allocation_opportunity(inner, "New stock", location_ids=["A"])
            inner.add(m.Products(id=f"P{save}", client_id="C", description="x"))
            inner.commit()
            assert not handed
        assert (session.get(m.Products, f"P{save}") is not None) is save and bool(handed) is save
    opportunities.clear_pending_opportunities()
