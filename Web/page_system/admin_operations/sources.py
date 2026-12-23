"""Page operations for the lookup source and search source admin pages.

Previews run the saved source through the same functions as the
``/api/engine/lookup-sources/<code>/preview`` and
``/api/engine/search-sources/<code>/preview`` endpoints. Search source saves
parse the parameter-mapping JSON text from the form, then use the same schema
and helpers as the search source endpoints, so every SQL and target-page check
still applies.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping

from flask_smorest import abort


def _text(params: Mapping[str, Any], name: str) -> str:
    value = params.get(name)
    return "" if value is None else str(value)


def _code(params: Mapping[str, Any], label: str) -> str:
    code = _text(params, "code").strip()
    if not code:
        raise ValueError(f"A {label} code is required")
    return code


def _preview_failed(message: str):
    """Answer a table data request with the error as a readable message."""
    abort(422, message=message)


# ---------------------------------------------------------------------------
# Lookup sources
# ---------------------------------------------------------------------------


def lookup_preview(params: Mapping[str, Any], change_source: str) -> List[Dict[str, Any]]:
    """Rows for the lookup source preview table: the saved source run with a term and value.

    A blank value is sent as NULL, as the old editor did, so sources that branch on
    ``:value IS NULL`` search by term. The minimum term length is not enforced and
    the source's default limit applies, as in the preview endpoint.
    """
    from Web.api.lookup_sources import _execute_lookup
    from Web.models import LookupSources

    code = _code(params, "lookup source")
    source = LookupSources.query.filter_by(code=code).first()
    if source is None:
        _preview_failed(f"Lookup source '{code}' not found")
    value = params.get("value")
    if isinstance(value, str) and not value.strip():
        value = None
    try:
        items, _elapsed_ms = _execute_lookup(
            source,
            term=_text(params, "term"),
            value=value,
            limit=None,
            params={},
            enforce_min_term=False,
        )
    except ValueError as error:
        _preview_failed(str(error))
    return [{"value": item["id"], "label": item["name"]} for item in items]


# ---------------------------------------------------------------------------
# Search sources
# ---------------------------------------------------------------------------


def _parse_param_mapping(raw: Any) -> Dict[str, str]:
    """The parameter mapping from the form's JSON text, checked as the old editor did."""
    if isinstance(raw, dict):
        parsed: Any = raw
    else:
        text = "" if raw is None else str(raw)
        try:
            parsed = json.loads(text.strip() or "{}")
        except ValueError:
            raise ValueError("Parameter mapping must be valid JSON") from None
    if not isinstance(parsed, dict):
        raise ValueError("Parameter mapping must be a JSON object")
    return {str(key): str(value) for key, value in parsed.items() if value is not None}


def _search_payload(params: Mapping[str, Any]) -> Dict[str, Any]:
    description = _text(params, "description").strip()
    return {
        "description": description or None,
        "result_type": _text(params, "result_type").strip(),
        "sql_query": _text(params, "sql_query"),
        "target_page": _text(params, "target_page").strip(),
        "param_mapping": _parse_param_mapping(params.get("param_mapping")),
        "is_active": bool(params.get("is_active")),
        "min_term_length": params.get("min_term_length"),
        "max_results": params.get("max_results"),
        "timeout_ms": params.get("timeout_ms"),
    }


def _load(schema, payload: Dict[str, Any]) -> Dict[str, Any]:
    import marshmallow as ma

    try:
        return schema.load(payload)
    except ma.ValidationError as error:
        messages = error.normalized_messages()
        parts = []
        for field, problems in messages.items():
            text = "; ".join(str(p) for p in problems) if isinstance(problems, list) else str(problems)
            parts.append(f"{field}: {text}")
        raise ValueError("; ".join(parts) or "Invalid search source") from None


def search_create(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    """Create a search source with the create endpoint's checks."""
    from sqlalchemy.exc import IntegrityError

    from Web.api.search_sources import SearchSourceSchema, _validate_source_limits, build_search_source
    from Web.database import db
    from Web.models import SearchSources

    code = _code(params, "search source")
    data = _load(SearchSourceSchema(), {"code": code, **_search_payload(params)})
    if SearchSources.query.filter_by(code=code).first():
        raise ValueError(f"Search source '{code}' already exists")
    source = build_search_source(code, data)
    _validate_source_limits(source)
    db.session.add(source)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise ValueError(f"Search source '{code}' already exists") from None
    return source.to_dict()


def search_update(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    """Update a search source with the update endpoint's checks."""
    from Web.api.search_sources import (
        SearchSourceUpdateSchema,
        _validate_source_limits,
        apply_search_source_changes,
    )
    from Web.database import db
    from Web.models import SearchSources

    code = _code(params, "search source")
    source = SearchSources.query.filter_by(code=code).first()
    if source is None:
        raise ValueError(f"Search source '{code}' not found")
    data = _load(SearchSourceUpdateSchema(), _search_payload(params))
    apply_search_source_changes(source, data)
    _validate_source_limits(source)
    db.session.commit()
    return source.to_dict()


def search_preview(params: Mapping[str, Any], change_source: str) -> List[Dict[str, Any]]:
    """Rows for the search source preview table: the saved source run with a term.

    The minimum term length is not enforced and the source's max results apply,
    as in the preview endpoint.
    """
    from Web.api.search_sources import _execute_search_source
    from Web.models import SearchSources

    code = _code(params, "search source")
    term = _text(params, "term")
    if not term.strip():
        _preview_failed("Enter a term to preview")
    source = SearchSources.query.filter_by(code=code).first()
    if source is None:
        _preview_failed(f"Search source '{code}' not found")
    try:
        items, _elapsed_ms = _execute_search_source(source, term=term, limit=None, enforce_min_term=False)
    except ValueError as error:
        _preview_failed(str(error))
    rows = []
    for item in items:
        rows.append(
            {
                "result_type": item["result_type"],
                "title": item["title"],
                "subtitle": item.get("subtitle"),
                "badge": item.get("badge"),
                "target_page": item["target_page"],
                "params": json.dumps(item.get("params") or {}, sort_keys=True),
            }
        )
    return rows


OPERATIONS = {
    "sources.lookup_preview": lookup_preview,
    "sources.search_create": search_create,
    "sources.search_update": search_update,
    "sources.search_preview": search_preview,
}
