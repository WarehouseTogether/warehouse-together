from __future__ import annotations

"""Data loader helper extracted from FormRenderer.

Executes *load_sql* to pre-populate form data and fetches display text for
autocomplete widgets.
"""

from typing import Dict, List, Tuple, Any, Optional
from sqlalchemy import text
from flask import current_app
import datetime
import json

from Web.database import db
from Web.models import LookupSources
from Web.api.lookup_sources import _execute_lookup


def multi_select_value(value: Any) -> List[Any]:
    """A multi-select's loaded value as a list.

    load_sql may return a Postgres array or a JSON array (both arrive as a
    Python list), or the same as text: '["a","b"]' or '{a,b}'.
    """
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return list(value)
    text_value = str(value).strip()
    if not text_value:
        return []
    if text_value.startswith("["):
        try:
            parsed = json.loads(text_value)
            if isinstance(parsed, list):
                return parsed
        except ValueError:
            pass
    if text_value.startswith("{") and text_value.endswith("}"):
        inner = text_value[1:-1]
        return [item.strip().strip('"') for item in inner.split(",") if item.strip()] if inner else []
    return [value]


class DataLoader:
    """Encapsulates the SQL + autocomplete logic that populates forms on GET."""

    def __init__(
        self,
        load_sql: str,
        form_structure: List[Dict[str, Any]],
        logger: Optional[Any] = None,
    ) -> None:
        self.load_sql = load_sql
        self.form_structure = form_structure
        self.logger = logger or current_app.logger

    # ------------------------------------------------------------------
    # public api
    # ------------------------------------------------------------------
    def load(self, url_params: Dict[str, Any], *, connection=None) -> Tuple[Dict[str, Any], Dict[str, str]]:
        """Return (form_data, autocomplete_texts).

        May raise IntegrityError, DataError, ProgrammingError, OperationalError
        or any other exception generated during SQL execution.  Those are meant
        to be handled by the caller (e.g. FormRenderer) which has the context
        to translate them into user-facing flash messages.
        """
        form_data: Dict[str, Any] = {}
        autocomplete_texts: Dict[str, str] = {}

        if not self.load_sql:
            return form_data, autocomplete_texts

        # Avoid noisy logs in production; keep concise context
        try:
            dbg_sql = (self.load_sql or '').strip().split('\n')[0][:120]
        except Exception:
            dbg_sql = '<unavailable>'
        self.logger.debug("Executing load_sql (first line): %s | params: %s", dbg_sql, url_params)

        executor = connection if connection is not None else db.session
        result = executor.execute(text(self.load_sql), url_params)
        row = result.fetchone()
        if not row:
            self.logger.debug("load_sql returned no data.")
            result.close()
            return form_data, autocomplete_texts

        columns = result.keys()
        db_data = dict(zip(columns, row))
        result.close()
        return self.fill(db_data)

    def fill(self, db_data: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, str]]:
        """Fill fields from one row (column -> value) by ``autoPopulateColumn``.

        Used for a ``load_sql`` row and for the dict a ``load_source``
        operation returns, so both fill fields identically.
        """
        form_data: Dict[str, Any] = {}
        autocomplete_texts: Dict[str, str] = {}

        # Populate form_data and fetch autocomplete display text where needed
        for field in self.form_structure:
            field_name = field.get("name")
            column_name = field.get("autoPopulateColumn")
            if field.get("type") == "password":
                continue  # a password is never sent back to the browser
            if field_name and column_name and column_name in db_data:
                value = db_data[column_name]
                # Normalize date/datetime for HTML inputs
                try:
                    ftype = (field.get("type") or "").lower()
                    if ftype == "date" and value is not None:
                        if isinstance(value, datetime.date) and not isinstance(value, datetime.datetime):
                            form_data[field_name] = value.isoformat()
                        elif isinstance(value, datetime.datetime):
                            form_data[field_name] = value.date().isoformat()
                        else:
                            s = str(value)
                            form_data[field_name] = s[:10]
                        continue
                    if ftype == "datetime" and value is not None:
                        # HTML datetime-local wants 'YYYY-MM-DDTHH:MM'
                        if isinstance(value, datetime.datetime):
                            form_data[field_name] = value.strftime('%Y-%m-%dT%H:%M')
                        elif isinstance(value, datetime.date):
                            form_data[field_name] = f"{value.isoformat()}T00:00"
                        else:
                            s = str(value).replace(' ', 'T')
                            form_data[field_name] = s[:16]
                        continue
                except Exception:
                    # Fallback to raw value if normalization fails
                    pass

                if field.get("multiple") and (field.get("type") or "").lower() in ("select", "model_select"):
                    value = multi_select_value(value)
                form_data[field_name] = value

                # Handle autocomplete display text
                if field.get("type") == "autocomplete" and value is not None and field.get("lookup_source"):
                    self._populate_autocomplete_text(field, value, autocomplete_texts)

        self.logger.debug("Form data populated: %s", form_data)
        self.logger.debug("Autocomplete texts: %s", autocomplete_texts)
        return form_data, autocomplete_texts

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------
    def _populate_autocomplete_text(
        self,
        field: Dict[str, Any],
        value: Any,
        autocomplete_texts: Dict[str, str],
    ) -> None:
        """Fetch the human-readable text shown in autocomplete inputs."""
        lookup_source = field.get("lookup_source")
        if not lookup_source:
            return
        try:
            source = LookupSources.query.filter_by(code=lookup_source).first()
            if not source:
                self.logger.warning(
                    "Lookup source '%s' not found for autocomplete field '%s'",
                    lookup_source,
                    field.get("name"),
                )
                return
            items, _elapsed_ms = _execute_lookup(
                source,
                value=value,
                limit=1,
                enforce_min_term=False,
            )
            if items:
                autocomplete_texts[field["name"]] = items[0]["name"]
            return
        except Exception as err:
            self.logger.error(
                "Error resolving lookup source text for '%s': %s",
                field.get("name"),
                err,
                exc_info=True,
            )
            db.session.rollback()
            return
