"""File layouts: which heading fills which field, set up by users on ordinary pages.

An import layout has a row for every field of its record type. A standard
layout has no rows: it uses every field and recognises the usual headings. An
export layout has a row for each column of the table page it belongs to.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from Web.data_exchange import files
from Web.data_exchange.record_types import RECORD_TYPES, Field, heading_key, record_type
from Web.database import db
from Web.models import DataLayout, DataLayoutColumn

KIND_WORDS = {"text": "Text", "whole": "Whole number", "number": "Number", "yes_no": "Yes or no", "date": "Date"}


@dataclass
class Column:
    """One used column of an import, matched to its place in the file."""
    field: Field
    heading: Optional[str] = None
    index: Optional[int] = None
    default: Optional[str] = None
    value_map: Optional[Dict[str, str]] = None


def text_or_none(value: Any) -> Optional[str]:
    return str(value if value is not None else "").strip() or None


def get_layout(layout_id: Any, *, direction: Optional[str] = None, editable: bool = False) -> DataLayout:
    try:
        layout = db.session.get(DataLayout, int(layout_id))
    except (TypeError, ValueError):
        layout = None
    if layout is None or (direction and layout.direction != direction):
        raise ValueError("Choose a layout")
    if editable and layout.is_standard:
        raise ValueError("Standard layouts cannot be changed. Copy it, then change the copy")
    return layout


def parse_value_map(text: Any) -> Dict[str, str]:
    """``Y = yes`` on each line: what the file says, then what it means here."""
    values = {}
    for line in str(text or "").splitlines():
        if not line.strip():
            continue
        old, equals, new = line.partition("=")
        if not equals or not old.strip():
            raise ValueError(f"Write each change as: old value = new value. Check the line '{line.strip()}'")
        values[old.strip().lower()] = new.strip()
    return values


def match_headings(fields: Sequence[Field], headings: Sequence[str]) -> Dict[str, int]:
    """Field name -> column index: exact labels first, then other usual names."""
    keys = [heading_key(heading) for heading in headings]
    matched: Dict[str, int] = {}
    for names in (lambda field: (field.label,), lambda field: (*field.also, field.name.replace("line.", ""))):
        for field in fields:
            if field.name in matched:
                continue
            for name in names(field):
                index = next((i for i, key in enumerate(keys)
                              if key and key == heading_key(name) and i not in matched.values()), None)
                if index is not None:
                    matched[field.name] = index
                    break
    return matched


def import_columns(layout: DataLayout, headings: Sequence[str]) -> Tuple[List[Column], List[str]]:
    """The columns to read from this file, and notes for whoever is importing it."""
    kind = record_type(layout.source)
    fields = {field.name: field for field in kind.fields()}
    notes, columns = [], []
    if not layout.columns:
        for name, index in match_headings(list(fields.values()), headings).items():
            columns.append(Column(fields[name], headings[index], index))
    else:
        keys = [heading_key(heading) for heading in headings]
        missing = []
        for row in layout.columns:
            if not row.used or row.field not in fields:
                continue
            column = Column(fields[row.field], row.heading, None, text_or_none(row.default_value), parse_value_map(row.value_map))
            if row.heading:
                # The heading as typed, else ignoring case and punctuation.
                column.index = headings.index(row.heading) if row.heading in headings else next(
                    (i for i, key in enumerate(keys) if key and key == heading_key(row.heading)), None)
                if column.index is None:
                    missing.append(row.heading)
            if column.index is not None or column.default is not None:
                columns.append(column)
        if missing:
            notes.append("Not in this file: " + ", ".join(missing))
    have = {column.field.name for column in columns}
    # Fields that name the record are always needed; the rest only to add one.
    needed = [field.label for field in fields.values() if field.required and field.name not in have
              and (layout.mode != "UPDATE" or field.name in kind.key)]
    if needed:
        found = ", ".join(heading for heading in headings if heading) or "none"
        raise ValueError(f"The file has no column for {', '.join(needed)}. Its headings are: {found}")
    read = {column.index for column in columns}
    ignored = [heading for index, heading in enumerate(headings) if heading and index not in read]
    if ignored:
        notes.append("Columns not used: " + ", ".join(ignored))
    return columns, notes


def page_columns(page_name: str) -> List[Tuple[str, str]]:
    """(column, title) for a table page the current user may open, shown columns first."""
    from Web.page_system.access import get_live_page_config, user_has_access_to_page

    page, _version, config = get_live_page_config(str(page_name or ""))
    if page is None or not config or page.type != "Table" or not page.active or not user_has_access_to_page(page):
        raise ValueError("Choose a table page that you can open")
    return table_columns(config)


def table_columns(config: Mapping[str, Any]) -> List[Tuple[str, str]]:
    columns = ((config.get("elements") or {}).get("table") or {}).get("columns") or {}
    ordered = sorted(columns.items(), key=lambda item: (item[1].get("visible") is False, item[1].get("sort_order") or 0))
    return [(name, str(column.get("title") or name)) for name, column in ordered]


def _fill(layout: DataLayout, headings: Optional[Sequence[str]]) -> None:
    """Give a new layout its rows, matched to a sample file's headings if there is one."""
    if layout.direction == "EXPORT":
        for position, (name, title) in enumerate(page_columns(layout.source), start=1):
            layout.columns.append(DataLayoutColumn(position=position, field=name, heading=title))
        return
    fields = record_type(layout.source).fields()
    matched = match_headings(fields, headings) if headings else {}
    for position, field in enumerate(fields, start=1):
        index = matched.get(field.name)
        layout.columns.append(DataLayoutColumn(
            position=position, field=field.name,
            heading=(headings[index] if index is not None else None) if headings else field.label,
            used=field.required or index is not None or not headings,
        ))


def _name(value: Any, layout_id: Optional[int] = None) -> str:
    name = text_or_none(value)
    if not name:
        raise ValueError("Give the layout a name")
    other = DataLayout.query.filter(db.func.lower(DataLayout.name) == name.lower()).first()
    if other is not None and other.id != layout_id:
        raise ValueError("Another layout already has that name")
    return name


def _settings(layout: DataLayout, values: Mapping[str, Any]) -> None:
    for name, choices in (("file_format", ("xlsx", "csv")), ("date_order", ("DMY", "MDY", "YMD")),
                          ("mode", ("ADD_UPDATE", "ADD", "UPDATE"))):
        value = text_or_none(values.get(name))
        if value is None:
            continue
        if value not in choices:
            raise ValueError(f"{name.replace('_', ' ').capitalize()} is not one of the choices")
        setattr(layout, name, value)
    if layout.direction == "IMPORT" and layout.mode not in record_type(layout.source).modes:
        layout.mode = record_type(layout.source).modes[0]
    if text_or_none(values.get("heading_row")) is not None:
        try:
            layout.heading_row = int(values["heading_row"])
        except (TypeError, ValueError):
            raise ValueError("The heading row should be a whole number") from None
        if not 0 <= layout.heading_row <= 50:
            raise ValueError("The heading row should be between 0 and 50")
    if "all_or_nothing" in values:
        layout.all_or_nothing = str(values["all_or_nothing"]).lower() in ("true", "1", "yes", "on")
    if "active" in values:
        layout.active = str(values["active"]).lower() in ("true", "1", "yes", "on")
    if "notes" in values:
        layout.notes = text_or_none(values["notes"])


def create_layout(values: Mapping[str, Any], *, sample: Optional[bytes] = None, user: Optional[str] = None) -> DataLayout:
    direction = str(values.get("direction") or "").upper()
    if direction not in ("IMPORT", "EXPORT"):
        raise ValueError("Choose whether the layout is for importing or exporting")
    source = text_or_none(values.get("source"))
    if direction == "IMPORT":
        record_type(source)
    layout = DataLayout(name=_name(values.get("name")), direction=direction, source=source, created_by=user,
                        file_format="xlsx", date_order="DMY", mode="ADD_UPDATE", heading_row=1)
    _settings(layout, values)
    headings = None
    if sample is not None and direction == "IMPORT":
        headings, _rows = files.read_table(sample, heading_row=layout.heading_row)
        layout.file_headings = headings
    _fill(layout, headings)
    db.session.add(layout)
    db.session.flush()
    return layout


def update_layout(layout: DataLayout, values: Mapping[str, Any]) -> None:
    layout.name = _name(values.get("name"), layout.id)
    _settings(layout, values)
    db.session.flush()


def copy_layout(layout: DataLayout, name: Any, *, user: Optional[str] = None) -> DataLayout:
    copy = DataLayout(name=_name(name), created_by=user, **{key: getattr(layout, key) for key in (
        "direction", "source", "file_format", "date_order", "mode", "heading_row", "all_or_nothing", "file_headings", "notes")})
    if layout.columns:
        for row in layout.columns:
            copy.columns.append(DataLayoutColumn(**{key: getattr(row, key) for key in (
                "position", "field", "heading", "used", "default_value", "value_map")}))
    else:
        _fill(copy, None)
    db.session.add(copy)
    db.session.flush()
    return copy


def get_column(column_id: Any) -> DataLayoutColumn:
    try:
        row = db.session.get(DataLayoutColumn, int(column_id))
    except (TypeError, ValueError):
        row = None
    if row is None:
        raise ValueError("Choose a column")
    get_layout(row.layout_id, editable=True)
    return row


def update_column(row: DataLayoutColumn, values: Mapping[str, Any]) -> None:
    layout = get_layout(row.layout_id, editable=True)
    had_heading = bool(row.heading)
    row.heading = text_or_none(values.get("heading"))
    row.default_value = text_or_none(values.get("default_value"))
    row.value_map = text_or_none(values.get("value_map"))
    parse_value_map(row.value_map)
    # Giving a column its heading for the first time is a request to use it.
    row.used = str(values.get("used")).lower() in ("true", "1", "yes", "on") or bool(row.heading and not had_heading)
    if layout.direction == "IMPORT":
        field = next((field for field in record_type(layout.source).fields() if field.name == row.field), None)
        if field and field.required and not row.used and layout.mode != "UPDATE":
            raise ValueError(f"{field.label} is always needed")
        if row.used and not row.heading and row.default_value is None:
            raise ValueError("Enter the heading in your file, or a value to use for every row")
    elif row.used and not row.heading:
        raise ValueError("Enter the heading")
    db.session.flush()


def move_column(row: DataLayoutColumn, step: int) -> None:
    rows = list(get_layout(row.layout_id, editable=True).columns)
    index = rows.index(row)
    rows.insert(max(0, min(len(rows) - 1, index + step)), rows.pop(index))
    for position, item in enumerate(rows, start=1):
        item.position = position
    db.session.flush()


def add_text_column(layout: DataLayout, heading: Any, value: Any) -> DataLayoutColumn:
    if layout.direction != "EXPORT":
        raise ValueError("Only export layouts can have extra columns")
    if not text_or_none(heading):
        raise ValueError("Enter the heading")
    row = DataLayoutColumn(position=len(layout.columns) + 1, heading=text_or_none(heading), default_value=text_or_none(value))
    layout.columns.append(row)
    db.session.flush()
    return row


def column_rows(layout: DataLayout) -> List[Dict[str, Any]]:
    """What the layout's columns page shows."""
    def status(row) -> str:
        if not row.used:
            return "OFF"
        return "USED" if row.heading or row.default_value is not None else "CHOOSE"

    if layout.direction == "EXPORT":
        titles = dict(page_columns(layout.source))
        return [{"id": row.id, "position": row.position, "field": titles.get(row.field, row.field) if row.field else "Fixed text",
                 "heading": row.heading, "used": row.used, "status": status(row), "default_value": row.default_value,
                 "value_map": row.value_map, "needed": "", "holds": "", "is_text": row.field is None} for row in layout.columns]
    fields = {field.name: field for field in record_type(layout.source).fields()}

    def describe(field: Field) -> Dict[str, Any]:
        holds = "One of " + ", ".join(field.choices) if field.choices else KIND_WORDS[field.kind]
        return {"field": field.label, "needed": "Yes" if field.required else "", "holds": f"{holds}. {field.help}".strip() if field.help else holds,
                "is_text": False}

    if not layout.columns:
        return [{"id": None, "position": position, "heading": field.label, "used": True, "status": "USED", "default_value": None,
                 "value_map": None, **describe(field)} for position, field in enumerate(fields.values(), start=1)]
    return [{"id": row.id, "position": row.position, "heading": row.heading, "used": row.used, "status": status(row),
             "default_value": row.default_value, "value_map": row.value_map, **describe(fields[row.field])}
            for row in layout.columns if row.field in fields]


def template(layout: DataLayout) -> Tuple[str, bytes]:
    """An empty file with this layout's headings, and a sheet saying what goes in each."""
    rows = [row for row in column_rows(layout) if row["used"] and row["heading"]]
    kind = RECORD_TYPES[layout.source]
    notes = [["Column", "Needed", "What to enter"]]
    notes += [[row["heading"], row["needed"], row["holds"]] for row in rows]
    if kind.note:
        notes += [[], [kind.note]]
    content = files.write_table([row["heading"] for row in rows], [], layout.file_format, notes)
    return f"{layout.name}.{layout.file_format}", content
