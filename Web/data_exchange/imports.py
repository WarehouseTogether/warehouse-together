"""Check an imported file, then load it.

Checking saves every record for real inside one transaction and then undoes
it, so it finds exactly the problems that loading would.
"""

from __future__ import annotations

import hashlib
import logging
import re
from datetime import timedelta
from typing import Any, Dict, List, Optional, Sequence, Tuple

import marshmallow as ma
from sqlalchemy.exc import DBAPIError
from werkzeug.exceptions import HTTPException

from Web.data_exchange import files
from Web.data_exchange.layouts import Column, get_layout, import_columns
from Web.data_exchange.record_types import LINE, RecordType, heading_key, read_value, record_type
from Web.data_exchange.work import one_transaction
from Web.database import db
from Web.models import DataLayout, DataRun, DataRunRecord, utc_now

logger = logging.getLogger(__name__)
KEEP_RECORDS_DAYS = 90


def check_allowed(kind: RecordType) -> None:
    """The same people may import a record as may enter it by hand."""
    from flask_security import current_user

    from Web.permissions import effective_role_names

    allowed = getattr(current_user, "is_authenticated", False) and getattr(current_user, "active", False)
    roles = effective_role_names(role.name for role in current_user.roles) if allowed else set()
    if not roles.intersection({"admin", *kind.roles}):
        raise ValueError(f"You do not have permission to import {kind.label.lower()}")


# -- reading ------------------------------------------------------------------

def _row_values(columns: Sequence[Column], cells: Sequence[str], date_order: str) -> Tuple[Dict[str, Any], List[str]]:
    values, problems = {}, []
    for column in columns:
        cell = cells[column.index] if column.index is not None and column.index < len(cells) else ""
        if column.value_map:
            cell = column.value_map.get(cell.lower(), cell)
        # A blank cell means "not given": it never wipes what is already saved.
        cell = cell or column.default or ""
        if not cell:
            continue
        try:
            values[column.field.name] = read_value(column.field, cell, date_order)
        except ValueError as exc:
            problems.append(f"{column.heading or column.field.label}: {exc}")
    return values, problems


def build_records(layout: DataLayout, columns: Sequence[Column], rows) -> List[Dict[str, Any]]:
    """Turn file rows into records. Rows with the same order number make one order."""
    kind = record_type(layout.source)
    grouped = kind.has_lines()
    records: List[Dict[str, Any]] = []
    seen: Dict[Tuple[str, ...], Dict[str, Any]] = {}
    for number, cells in rows:
        values, problems = _row_values(columns, cells, layout.date_order)
        data = {name: value for name, value in values.items() if not name.startswith(LINE)}
        line = {name[len(LINE):]: value for name, value in values.items() if name.startswith(LINE)}
        key = tuple(str(data.get(name, "")) for name in kind.key)
        missing = [kind.label_of(name) for name in kind.key if data.get(name) in (None, "")]
        if missing and not problems:
            problems.append(f"{', '.join(missing)}: missing")
        record = seen.get(key) if kind.key and not missing else None
        if record is not None and grouped:
            record["rows"].append([number, cells])
            for name, value in data.items():
                if record["data"].setdefault(name, value) != value:
                    problems.append(f"{kind.label_of(name)}: '{value}' differs from '{record['data'][name]}' "
                                    f"on row {record['rows'][0][0]}")
            if line:
                record["lines"].append(line)
            record["problems"] += [f"Row {number}: {problem}" for problem in problems]
            continue
        if record is not None:
            problems.append(f"Same {kind.label_of(kind.key[0]).lower()} as row {record['rows'][0][0]}")
        record = {"key": " / ".join(part for part in key if part), "data": data, "lines": [line] if line else [],
                  "rows": [[number, cells]], "problems": problems}
        records.append(record)
        if kind.key and not missing:
            seen.setdefault(key, record)
    return records


# -- saving -------------------------------------------------------------------

def _labelled(kind: RecordType, errors: Any, prefix: str = "") -> List[str]:
    if not isinstance(errors, dict):
        items = errors if isinstance(errors, (list, tuple)) else [errors]
        return [prefix + str(item).rstrip(".") for item in items]
    out = []
    for name, detail in errors.items():
        if name in ("_schema", "json"):
            out += _labelled(kind, detail, prefix)
            continue
        labels = {field.name: field.label for field in kind.fields()}
        label = labels.get(str(name)) or labels.get(LINE + str(name)) or str(name).replace("_", " ").capitalize()
        out += _labelled(kind, detail, f"{label}: ")
    return out


def problem_text(kind: RecordType, exc: Exception) -> str:
    """Why a record was refused, in words for the person who made the file."""
    message = _reason(kind, exc)
    for field in kind.fields():
        name = field.name.replace(LINE, "")
        if "_" in name:
            message = re.sub(rf"\b{name}\b", field.label, message)
    return message


def _reason(kind: RecordType, exc: Exception) -> str:
    if isinstance(exc, ma.ValidationError):
        return "; ".join(_labelled(kind, exc.messages)).replace("Missing data for required field", "missing")
    if isinstance(exc, HTTPException):
        data = getattr(exc, "data", None) or {}
        detail = data.get("errors") or data.get("messages") or data.get("message") or exc.description
        return "; ".join(_labelled(kind, detail)) or "This could not be saved"
    if isinstance(exc, DBAPIError):
        diagnosis = getattr(exc.orig, "diag", None)
        logger.warning("Import record refused by the database: %s", exc.orig)
        return getattr(diagnosis, "message_primary", None) or "The database refused this"
    if isinstance(exc, (ValueError, LookupError)) and str(exc):
        return str(exc).strip("'\"") if isinstance(exc, KeyError) else str(exc)
    logger.exception("Unexpected problem importing a record")
    return "This could not be saved because of an unexpected problem"


class _Saver:
    """Saves records one at a time, each undone completely if it is refused."""

    def __init__(self, session, kind: RecordType, mode: str):
        self.session, self.kind, self.mode = session, kind, mode
        self.header, self.line = kind.schema(), kind.line_schema()
        self.required = [field for field in kind.fields() if field.required and not field.is_line]

    def _load(self, schema: ma.Schema, values: Dict[str, Any], partial: bool) -> Dict[str, Any]:
        known = {name: value for name, value in values.items() if name in schema.fields}
        extra = {name: value for name, value in values.items() if name not in schema.fields}
        return {**schema.load(known, partial=partial), **extra}

    def _save(self, record: Dict[str, Any]) -> Tuple[str, str]:
        data = dict(record["data"])
        self.kind.complete(data)
        existing = self.kind.find(data) if self.kind.key else None
        if existing is not None and self.mode == "ADD":
            return "SKIPPED", "Already in the system, so left as it is"
        if existing is None and self.mode == "UPDATE":
            raise ValueError("Not in the system, and this layout only updates")
        lines = [self._load(self.line, line, False) for line in record["lines"]] if self.line else []
        data = self._load(self.header, data, existing is not None)
        if existing is None:
            missing = [field.label for field in self.required if data.get(field.name) in (None, "")]
            if missing:
                raise ValueError(f"{', '.join(missing)}: missing")
            return "READY", self.kind.create(data, lines)
        changes = self.kind.update(existing, data, lines)
        return ("READY", changes) if changes else ("SKIPPED", "No changes")

    def save(self, record: Dict[str, Any]) -> Tuple[str, str]:
        connection = self.session.get_bind()
        savepoint = connection.begin_nested()
        try:
            status, message = self._save(record)
            self.session.commit()
            savepoint.commit()
        except Exception as exc:
            self.session.rollback()
            if savepoint.is_active:
                savepoint.rollback()
            self.session.expunge_all()
            return "PROBLEM", problem_text(self.kind, exc)
        # Later records must not see stale rows, and a long file must not fill memory.
        self.session.expunge_all()
        return status, message


# -- the two steps ------------------------------------------------------------

def _count(run: DataRun) -> None:
    counts = dict(db.session.query(DataRunRecord.status, db.func.count()).filter_by(run_id=run.id)
                  .group_by(DataRunRecord.status).all())
    run.ready_count, run.loaded_count = counts.get("READY", 0), counts.get("LOADED", 0)
    run.skipped_count, run.problem_count = counts.get("SKIPPED", 0), counts.get("PROBLEM", 0)


def check_file(layout_id: Any, file_name: str, content: bytes, *, user: Optional[str] = None) -> DataRun:
    layout = get_layout(layout_id, direction="IMPORT")
    if not layout.active:
        raise ValueError("This layout is switched off")
    kind = record_type(layout.source)
    check_allowed(kind)
    headings, rows = files.read_table(content, heading_row=layout.heading_row)
    if not rows:
        raise ValueError("The file has headings but no rows")
    columns, notes = import_columns(layout, headings)
    records = build_records(layout, columns, rows)
    digest = hashlib.sha256(content).hexdigest()
    before = DataRun.query.filter(DataRun.file_hash == digest, DataRun.loaded_at.isnot(None)).order_by(DataRun.id.desc()).first()
    if before is not None:
        notes.insert(0, f"This same file was already loaded on {before.loaded_at:%d %b %Y at %H:%M}")
    run = DataRun(layout_id=layout.id, layout_name=layout.name, source=layout.source, file_name=file_name[:200],
                  file_hash=digest, headings=headings, mode=layout.mode, all_or_nothing=layout.all_or_nothing,
                  notes=". ".join(notes) or None, created_by=user, status="CHECKED")
    mode = layout.mode
    # End this request's own transaction, so it holds nothing the trial needs.
    db.session.commit()

    with one_transaction(save=False) as session:
        saver = _Saver(session, kind, mode)
        for record in records:
            record["status"], record["message"] = (
                ("PROBLEM", "; ".join(record["problems"])) if record["problems"] else saver.save(record))

    db.session.add(run)
    db.session.flush()
    db.session.execute(db.insert(DataRunRecord), [{
        "run_id": run.id, "row_number": record["rows"][0][0], "record_key": record["key"] or None,
        "status": record["status"], "message": record["message"],
        "record": {"data": record["data"], "lines": record["lines"]}, "file_rows": record["rows"],
    } for record in records])
    _count(run)
    # The files' contents can hold customers' addresses, so they are not kept for ever.
    old = db.select(DataRun.id).where(DataRun.created_at < utc_now() - timedelta(days=KEEP_RECORDS_DAYS))
    db.session.execute(db.delete(DataRunRecord).where(DataRunRecord.run_id.in_(old)),
                       execution_options={"synchronize_session": False})
    db.session.commit()
    return run


def get_run(run_id: Any) -> DataRun:
    try:
        run = db.session.get(DataRun, int(run_id))
    except (TypeError, ValueError):
        run = None
    if run is None:
        raise ValueError("Import not found")
    return run


def load_run(run_id: Any, *, user: Optional[str] = None) -> DataRun:
    run = get_run(run_id)
    kind = record_type(run.source)
    check_allowed(kind)
    run_key, mode, all_or_nothing = run.id, run.mode, run.all_or_nothing
    db.session.commit()

    def lock(connection):
        # Held until everything is saved, so two people cannot load it twice.
        status = connection.execute(db.select(DataRun.status).where(DataRun.id == run_key).with_for_update()).scalar()
        if status != "CHECKED":
            raise ValueError("This import has been discarded" if status == "DISCARDED" else "This import has already been loaded")

    with one_transaction(save=True, lock=lock) as session:
        waiting = [(row.id, row.row_number, row.record) for row in
                   DataRunRecord.query.filter_by(run_id=run_key, status="READY").order_by(DataRunRecord.id)]
        problems = DataRunRecord.query.filter_by(run_id=run_key, status="PROBLEM").count()
        if not waiting:
            raise ValueError("There is nothing to load")
        if problems and all_or_nothing:
            raise ValueError("This layout loads the whole file or nothing. Fix the problem rows and import the file again")
        session.commit()
        saver, results = _Saver(session, kind, mode), []
        for record_id, row_number, record in waiting:
            status, message = saver.save(record)
            if status == "PROBLEM" and all_or_nothing:
                raise ValueError(f"Nothing was loaded. Row {row_number}: {message}")
            results.append({"id": record_id, "status": "LOADED" if status == "READY" else status, "message": message})
        session.execute(db.update(DataRunRecord), results)
        run = session.get(DataRun, run_key)
        _count(run)
        run.status = "PART_LOADED" if run.problem_count else "LOADED"
        run.loaded_by, run.loaded_at = user, utc_now()
    return get_run(run_key)


def discard_run(run_id: Any) -> DataRun:
    run = DataRun.query.filter_by(id=get_run(run_id).id).with_for_update().populate_existing().one()
    check_allowed(record_type(run.source))
    if run.status != "CHECKED":
        raise ValueError("Only an import that has not been loaded can be discarded")
    run.status = "DISCARDED"
    db.session.commit()
    return run


def problem_file(run_id: Any) -> Tuple[str, bytes]:
    """The refused rows as they came, with a last column saying what was wrong."""
    run = get_run(run_id)
    check_allowed(record_type(run.source))
    rows = DataRunRecord.query.filter_by(run_id=run.id, status="PROBLEM").order_by(DataRunRecord.id).all()
    if not rows:
        raise ValueError("There are no problem rows to download")
    layout = db.session.get(DataLayout, run.layout_id) if run.layout_id else None
    file_format = layout.file_format if layout else "xlsx"
    width = max([len(run.headings)] + [len(cells) for row in rows for _number, cells in row.file_rows])
    # Loading the corrected file must not trip over the column added here.
    keep = [index for index in range(width) if index >= len(run.headings) or heading_key(run.headings[index]) != "problem"]
    body = []
    for row in rows:
        for position, (_number, cells) in enumerate(row.file_rows):
            padded = list(cells) + [""] * (width - len(cells))
            body.append([padded[index] for index in keep] + [row.message if position == 0 else ""])
    headings = [run.headings[index] if index < len(run.headings) else "" for index in keep] + ["Problem"]
    stem = run.file_name.rsplit(".", 1)[0]
    return f"{stem} - problems.{file_format}", files.write_table(headings, body, file_format)
