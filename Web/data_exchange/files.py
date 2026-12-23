"""Read and write Excel (.xlsx) and CSV files as plain rows of text."""

from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any, Iterable, List, Sequence, Tuple

MAX_BYTES = 10 * 1024 * 1024
MAX_UNPACKED_BYTES = 200 * 1024 * 1024
MAX_ROWS = 5000
MAX_COLUMNS = 200
CONTENT_TYPES = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv;charset=utf-8",
}
# Text a spreadsheet would run as a formula. A signed number or phone number is left alone.
_FORMULA = re.compile(r"^(?:[=@\t\r]|[+-](?![\d\s().-]+$))")


def cell_text(value: Any) -> str:
    """A cell as someone reading the sheet would write it down; dates as ISO."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == time() else value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else repr(value)
    text = str(value).strip()
    # Undo the apostrophe that write_table puts in front of formula-like text.
    return text[1:] if text.startswith("'") and _FORMULA.match(text[1:]) else text


def column_letter(index: int) -> str:
    letters = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _excel_rows(content: bytes) -> Iterable[Sequence[Any]]:
    from openpyxl import load_workbook

    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if sum(item.file_size for item in archive.infolist()) > MAX_UNPACKED_BYTES:
                raise ValueError("This workbook is too large to open")
        book = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("This Excel file could not be opened. Save it again as .xlsx and retry") from exc
    try:
        sheet = book.worksheets[0]
        # Some programs record the wrong sheet size, which would hide rows.
        sheet.reset_dimensions()
        yield from sheet.iter_rows(values_only=True)
    finally:
        book.close()


def _csv_rows(content: bytes) -> Iterable[Sequence[Any]]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1252", errors="replace")
    if "\x00" in text:
        raise ValueError("This is not an Excel (.xlsx) or CSV file")
    lines = text.splitlines()
    sample = next((line for line in lines if line.strip()), "")
    delimiter = max(",;\t|", key=sample.count)
    try:
        yield from csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)
    except csv.Error as exc:
        raise ValueError(f"This CSV file could not be read: {exc}") from exc


def read_table(content: bytes, *, heading_row: int = 1) -> Tuple[List[str], List[Tuple[int, List[str]]]]:
    """Return (headings, [(row number in the file, cells)]), leaving out blank rows.

    With ``heading_row`` 0 the file has no headings, and its columns are named
    A, B, C… as in Excel.
    """
    if not content:
        raise ValueError("The file is empty")
    if len(content) > MAX_BYTES:
        raise ValueError(f"The file is larger than {MAX_BYTES // 1024 // 1024} MB")
    if content[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise ValueError("This is an old .xls or password-protected Excel file. Save it as .xlsx or CSV and try again")
    source = _excel_rows(content) if content[:2] == b"PK" else _csv_rows(content)

    headings: List[str] = []
    rows: List[Tuple[int, List[str]]] = []
    for number, raw in enumerate(source, start=1):
        if number < heading_row:
            continue
        cells = [cell_text(value) for value in raw]
        while cells and not cells[-1]:
            cells.pop()
        if len(cells) > MAX_COLUMNS:
            raise ValueError(f"The file has more than {MAX_COLUMNS} columns")
        if number == heading_row:
            headings = cells
            continue
        if not cells:
            continue
        rows.append((number, cells))
        if len(rows) > MAX_ROWS:
            raise ValueError(f"The file has more than {MAX_ROWS:,} rows. Split it into smaller files")
    if heading_row and not any(headings):
        raise ValueError(f"Row {heading_row} should hold the column headings, but it is blank")
    if not heading_row:
        headings = [column_letter(index) for index in range(max((len(cells) for _, cells in rows), default=0))]
    return headings, rows


def _csv_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        return str(value)
    text = str(value)
    return "'" + text if _FORMULA.match(text) else text


def write_table(headings: Sequence[str], rows: Iterable[Sequence[Any]], file_format: str,
                notes: Sequence[Sequence[Any]] = ()) -> bytes:
    """Build a file. ``notes`` go on a second Excel sheet; CSV has no room for them."""
    if file_format == "csv":
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow([_csv_value(heading) for heading in headings])
        writer.writerows([_csv_value(value) for value in row] for row in rows)
        return output.getvalue().encode("utf-8-sig")

    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter

    book = Workbook(write_only=True)

    def add_sheet(title, head, body):
        sheet = book.create_sheet(title)
        sheet.freeze_panes = "A2"
        body = [list(row) for row in body]
        for index, heading in enumerate(head):
            longest = max([len(str(heading))] + [len(str(row[index])) for row in body[:200] if index < len(row)])
            sheet.column_dimensions[get_column_letter(index + 1)].width = min(max(longest + 2, 10), 60)

        def cell(value, bold=False):
            if isinstance(value, datetime) and value.tzinfo is not None:
                value = value.replace(tzinfo=None)
            if not isinstance(value, (int, float, Decimal, datetime, date)) and value is not None:
                value = ILLEGAL_CHARACTERS_RE.sub("", str(value))
            item = WriteOnlyCell(sheet, value=value)
            if isinstance(value, str):
                item.data_type = "s"  # never a formula
            elif isinstance(value, datetime):
                item.number_format = "dd/mm/yyyy hh:mm"
            elif isinstance(value, date):
                item.number_format = "dd/mm/yyyy"
            if bold:
                item.font = Font(bold=True)
            return item

        sheet.append([cell(heading, bold=True) for heading in head])
        for row in body:
            sheet.append([cell(value) for value in row])

    add_sheet("Data", headings, rows)
    if notes:
        add_sheet("Help", notes[0], notes[1:])
    output = io.BytesIO()
    book.save(output)
    return output.getvalue()
