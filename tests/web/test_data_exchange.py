"""Reading files, matching headings and the pages of Import & Export."""

import io
import json
from datetime import date, datetime
from pathlib import Path

import openpyxl
import pytest

from Web.data_exchange import files, layouts
from Web.data_exchange.record_types import RECORD_TYPES, Field, read_date, read_value

CATALOG = Path(__file__).parents[2] / "Web/page_system/catalog"
PAGES = CATALOG / "pages/data-exchange"


def excel(*rows):
    book = openpyxl.Workbook()
    for row in rows:
        book.active.append(row)
    output = io.BytesIO()
    book.save(output)
    return output.getvalue()


def test_excel_and_csv_read_the_same():
    expected = (["Code", "Qty", "When"], [(2, ["007", "5", "2026-12-24"]), (4, ["A", "2.5"])])
    assert files.read_table(excel(["Code", "Qty", "When"], ["007", 5.0, date(2026, 12, 24)], [], ["A", 2.5])) == expected
    for delimiter in ",;\t":
        text = "\n".join(delimiter.join(row) for row in (["Code", "Qty", "When"], ["007", "5", "2026-12-24"], ["", "", ""], ["A", "2.5", ""]))
        assert files.read_table(("\ufeff" + text).encode()) == expected


def test_headings_can_be_lower_down_or_missing():
    content = b"Our report\nCode,Qty\nA,1\n"
    assert files.read_table(content, heading_row=2) == (["Code", "Qty"], [(3, ["A", "1"])])
    assert files.read_table(b"A,1\nB,2\n", heading_row=0) == (["A", "B"], [(1, ["A", "1"]), (2, ["B", "2"])])


@pytest.mark.parametrize("content,message", [
    (b"", "empty"), (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1rest", "xlsx"), (b"PK\x03\x04broken", "could not be opened"),
    (b"a\n" + b"x\n" * (files.MAX_ROWS + 1), "more than 5,000 rows"), (b",,\nx,y\n", "blank"),
])
def test_unusable_files_say_why(content, message):
    with pytest.raises(ValueError, match=message):
        files.read_table(content)


@pytest.mark.parametrize("file_format", ["xlsx", "csv"])
def test_written_files_never_hold_formulas_and_read_back_the_same(file_format):
    rows = [["=1+1", "-5", "+44 1234 567890", "@cmd", "007", "-cmd"]]
    content = files.write_table(list("abcdef"), rows, file_format)
    assert files.read_table(content)[1] == [(2, rows[0])]
    if file_format == "csv":
        assert b"\n'=1+1,-5,+44 1234 567890,'@cmd,007,'-cmd" in content
    else:
        assert openpyxl.load_workbook(io.BytesIO(content)).active["A2"].data_type == "s"


@pytest.mark.parametrize("text,order,expected", [
    ("24/12/2026", "DMY", "2026-12-24"), ("12/24/2026", "MDY", "2026-12-24"), ("2026-12-24", "DMY", "2026-12-24"),
    ("24-Dec-26", "DMY", "2026-12-24"), ("26/12/24", "YMD", "2026-12-24"), ("24.12.2026 09:30", "DMY", "2026-12-24T09:30:00"),
])
def test_dates_are_read_the_way_the_layout_says(text, order, expected):
    assert read_date(text, order) == expected


@pytest.mark.parametrize("text", ["31/02/2026", "12/24/2026", "soon", "24/12/2026 25:00"])
def test_wrong_dates_are_refused_not_guessed(text):
    with pytest.raises(ValueError):
        read_date(text, "DMY")


def test_cell_values():
    assert read_value(Field("x", "X", "yes_no"), "Y") is True
    assert read_value(Field("x", "X", "whole"), "1,200") == 1200
    assert read_value(Field("x", "X", choices=("NONE", "FULL")), "full") == "FULL"
    for field, text in ((Field("x", "X", "whole"), "12.5"), (Field("x", "X", "number"), "NaN"), (Field("x", "X", "yes_no"), "maybe"),
                        (Field("x", "X", choices=("NONE",)), "other")):
        with pytest.raises(ValueError):
            read_value(field, text)


def test_every_record_type_recognises_its_own_blank_file():
    for kind in RECORD_TYPES.values():
        fields = kind.fields()
        labels = [field.label for field in fields]
        assert len(set(labels)) == len(labels), kind.code
        matched = layouts.match_headings(fields, labels)
        assert matched == {field.name: index for index, field in enumerate(fields)}, kind.code
        assert set(kind.key) <= {field.name for field in fields if field.required}, kind.code


def test_usual_headings_are_recognised():
    fields = RECORD_TYPES["orders"].fields()
    matched = layouts.match_headings(fields, ["order_no", "CUSTOMER NAME", "sku", "Qty", "Junk"])
    assert matched == {"id": 0, "customer": 1, "line.product_id": 2, "line.ordered_quantity": 3}


def test_value_changes_are_checked():
    assert layouts.parse_value_map("Y = yes\n\nUK=GB") == {"y": "yes", "uk": "GB"}
    with pytest.raises(ValueError, match="old value = new value"):
        layouts.parse_value_map("nonsense")


def test_pages_offer_every_record_type_and_only_known_operations():
    from Web.page_system.admin_operations.data_exchange import OPERATIONS

    form = json.loads((PAGES / "data_layout_new.json").read_text())
    offered = next(field for field in form["form_structure"] if field.get("name") == "source")["options"]
    assert {option["value"]: option["label"] for option in offered} == {code: kind.label for code, kind in RECORD_TYPES.items()}
    used = set()
    for path in PAGES.glob("*.json"):
        text = path.read_text()
        used |= {part.split('"')[0] for part in text.split('"operation": "')[1:]}
    assert used == set(OPERATIONS)


def test_export_cells_match_the_screen():
    from Web.data_exchange.exports import _cell

    status = {"type": "text", "status_values": {"NEW": {"label": "New", "severity": "info"}}}
    assert _cell("NEW", status, "xlsx", "DMY") == "New"
    assert _cell("12.50", {"type": "numeric"}, "xlsx", "DMY") == 12.5
    assert _cell("007", {"type": "integer"}, "xlsx", "DMY") == "007"
    assert _cell("2026-12-24 09:30:00", {"type": "timestamp"}, "xlsx", "DMY") == datetime(2026, 12, 24, 9, 30)
    assert _cell("2026-12-24", {"type": "date"}, "csv", "MDY") == "12/24/2026"
    assert _cell(True, {"type": "boolean"}, "csv", "DMY") == "Yes"


def test_a_page_can_switch_downloads_off():
    from Web.data_exchange.exports import export_table

    with pytest.raises(ValueError, match="switched off"):
        export_table(None, None, {"elements": {"table": {"export": False, "columns": {}}}}, {}, file_format="csv")
