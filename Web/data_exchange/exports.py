"""Turn any table page into a file, with the filters, search and sorting on screen."""

from __future__ import annotations

import re
from datetime import date, datetime
from types import SimpleNamespace
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from werkzeug.datastructures import MultiDict

from Web.data_exchange import files
from Web.data_exchange.layouts import parse_value_map, table_columns
from Web.models import DataLayout

MAX_EXPORT_ROWS = 50_000
_NUMBER = re.compile(r"^-?(?:0|[1-9]\d{0,14})(?:\.\d+)?$")
_DATE_PATTERNS = {"DMY": "%d/%m/%Y", "MDY": "%m/%d/%Y", "YMD": "%Y-%m-%d"}


def allowed(config: Mapping[str, Any]) -> bool:
    """A page can turn downloads off with ``elements.table.export: false``."""
    return ((config.get("elements") or {}).get("table") or {}).get("export") is not False


def layouts_for(page_name: str) -> List[DataLayout]:
    return DataLayout.query.filter_by(direction="EXPORT", source=page_name, active=True).order_by(DataLayout.name).all()


def _cell(value: Any, column: Mapping[str, Any], file_format: str, date_order: str) -> Any:
    """Words as the screen shows them; numbers and dates as real ones in Excel."""
    if value is None or value == "":
        return None
    status = (column.get("status_values") or {}).get(str(value))
    if isinstance(status, Mapping) and status.get("label"):
        return status["label"]
    if isinstance(value, bool):
        return "Yes" if value else "No"
    kind = str(column.get("type") or "").lower()
    if isinstance(value, str):
        if any(word in kind for word in ("date", "time")):
            try:
                moment = datetime.fromisoformat(value)
            except ValueError:
                return value
            whole_day = len(value) == 10
            if file_format == "csv":
                pattern = _DATE_PATTERNS[date_order]
                return moment.strftime(pattern if whole_day else pattern + " %H:%M")
            return moment.date() if whole_day else moment
        if any(word in kind for word in ("int", "num", "decimal", "float", "double", "real", "money")) and _NUMBER.match(value):
            return float(value) if "." in value else int(value)
        return value
    if isinstance(value, (int, float, date)):
        return value
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item) for item in value)
    return str(value)


def export_table(renderer, page, config: Mapping[str, Any], args: MultiDict, *, file_format: str,
                 layout: Optional[DataLayout] = None, shown: Sequence[str] = ()) -> Tuple[str, bytes, str]:
    """Return (file name, content, format)."""
    if not allowed(config):
        raise ValueError("Downloads are switched off for this page")
    file_format = layout.file_format if layout else file_format
    if file_format not in files.CONTENT_TYPES:
        raise ValueError("Choose Excel or CSV")
    request_args = MultiDict(args)
    request_args.setlist("start", ["0"])
    request_args.setlist("length", [str(MAX_EXPORT_ROWS)])
    answer = renderer.handle_json(SimpleNamespace(args=request_args))
    if (answer.get("recordsTotal") or 0) > MAX_EXPORT_ROWS:
        raise ValueError(f"This is {answer['recordsTotal']:,} rows. Filter the table to {MAX_EXPORT_ROWS:,} or fewer")

    settings: Dict[str, Any] = ((config.get("elements") or {}).get("table") or {}).get("columns") or {}
    titles = dict(table_columns(config))
    if layout is not None:
        columns = [(row.field, row.heading or "", row.default_value, parse_value_map(row.value_map))
                   for row in layout.columns if row.used and (row.field is None or row.field in settings)]
    else:
        names = [name for name in shown if name in settings] or [
            name for name in titles if settings[name].get("visible") is not False]
        columns = [(name, titles[name], None, {}) for name in names]
    if not columns:
        raise ValueError("There are no columns to download")
    date_order = layout.date_order if layout else "DMY"

    def row_values(row):
        for field, _heading, default, value_map in columns:
            value = _cell(row.get(field), settings[field], file_format, date_order) if field else None
            if value_map and value is not None:
                value = value_map.get(str(value).lower(), value)
            yield default if value is None else value

    body = [list(row_values(row)) for row in answer.get("data") or []]
    title = str((config.get("header") or {}).get("title") or getattr(page, "description", None) or page.name)
    stem = re.sub(r'[\\/:*?"<>|{}]+', " ", layout.name if layout else title).strip() or page.name
    content = files.write_table([heading for _field, heading, _default, _map in columns], body, file_format)
    return f"{stem} {date.today():%Y-%m-%d}.{file_format}", content, file_format
