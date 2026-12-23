"""Shared runtime helpers for parameterized page execution."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Mapping, Optional

from sqlalchemy import text

from Web.database import db
from Web.page_system.rendering.helpers.param_utils import extract_and_cast


def extract_page_parameters(
    request_args,
    config: Dict[str, Any],
    logger: Optional[Any] = None,
    *,
    extra: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Extract and cast URL parameters from a page config."""
    return extract_and_cast(
        request_args=request_args,
        schema=config.get("parameters", {}) or {},
        logger=logger,
        extra=extra,
    )


def normalize_sql_value(value: Any) -> Any:
    """Convert common SQLAlchemy result values into template-safe primitives."""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        if value == value.to_integral_value():
            return int(value)
        return format(value.normalize(), "f").rstrip("0").rstrip(".")
    return value


def normalize_mapping_values(values: Mapping[str, Any]) -> Dict[str, Any]:
    """Normalize a mapping of SQL/runtime values into JSON-safe primitives."""
    return {key: normalize_sql_value(value) for key, value in dict(values).items()}


def rows_to_dicts(result) -> List[Dict[str, Any]]:
    """Convert a SQLAlchemy result set into a list of dictionaries."""
    headers = list(result.keys())
    rows = result.fetchall()
    return [
        {header: normalize_sql_value(value) for header, value in zip(headers, row)}
        for row in rows
    ]


def run_sql_many(sql: str, parameters: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Execute SQL and return all rows as dictionaries."""
    result = db.session.execute(text(sql), dict(parameters))
    try:
        return rows_to_dicts(result)
    finally:
        try:
            result.close()
        except Exception:
            pass


def run_sql_one(sql: str, parameters: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """Execute SQL and return the first row as a dictionary."""
    rows = run_sql_many(sql, parameters)
    return rows[0] if rows else None


def run_sql_scalar(sql: str, parameters: Mapping[str, Any]) -> Any:
    """Execute SQL and return the first column from the first row."""
    result = db.session.execute(text(sql), dict(parameters))
    try:
        return normalize_sql_value(result.scalar())
    finally:
        try:
            result.close()
        except Exception:
            pass


def run_sql_preview_many(sql: str, parameters: Mapping[str, Any], limit: int = 5) -> List[Dict[str, Any]]:
    """Execute SQL and return a limited set of rows for editor previews."""
    preview_sql = sql
    try:
        if " limit " not in sql.lower():
            preview_sql = f"SELECT * FROM ({sql}) AS preview_query LIMIT {int(limit)}"
    except Exception:
        preview_sql = sql
    return run_sql_many(preview_sql, parameters)


def infer_data_shape(value: Any) -> Any:
    """Infer a lightweight JSON-like shape for preview/sample data."""
    if value is None:
        return {"type": "null"}

    if isinstance(value, bool):
        return {"type": "boolean"}

    if isinstance(value, int):
        return {"type": "integer"}

    if isinstance(value, float):
        return {"type": "number"}

    if isinstance(value, str):
        return {"type": "string"}

    if isinstance(value, list):
        if not value:
            return {"type": "array", "item": {"type": "unknown"}}
        return {"type": "array", "item": infer_data_shape(value[0])}

    if isinstance(value, dict):
        return {
            "type": "object",
            "properties": {key: infer_data_shape(item) for key, item in value.items()},
        }

    return {"type": type(value).__name__}


def build_dataset_preview(dataset_name: str, dataset_spec: Mapping[str, Any], parameters: Mapping[str, Any]) -> Dict[str, Any]:
    """Execute a dataset and return preview/sample metadata."""
    from Web.api.sql_rule_common import normalize_rule_sql, wrap_rule_sql_for_execution

    sql = normalize_rule_sql(dataset_spec.get("sql"))
    mode = str(dataset_spec.get("mode") or "many").strip().lower()
    if mode not in ("many", "one", "scalar"):
        mode = "many"

    # A separate rollback-only connection keeps editor queries away from the
    # request's ORM transaction. PostgreSQL also enforces read-only and timeout.
    limit = 5 if mode == "many" else 1
    with db.engine.connect() as connection:
        with connection.begin():
            if connection.dialect.name == "postgresql":
                connection.execute(text("SET TRANSACTION READ ONLY"))
                connection.execute(text("SET LOCAL statement_timeout = 3000"))
            result = connection.execute(text(wrap_rule_sql_for_execution(sql, limit=limit)), dict(parameters))
            try:
                rows = rows_to_dicts(result)
            finally:
                result.close()
            connection.rollback()

    if mode == "one":
        sample_data = rows[0] if rows else None
        headers = list(sample_data.keys()) if isinstance(sample_data, dict) else []
    elif mode == "scalar":
        sample_data = next(iter(rows[0].values())) if rows else None
        headers = []
    else:
        sample_data = rows
        headers = list(sample_data[0].keys()) if sample_data and isinstance(sample_data[0], dict) else []

    return {
        "name": dataset_name,
        "mode": mode,
        "headers": headers,
        "sample_data": sample_data,
        "shape": infer_data_shape(sample_data),
    }


def normalize_report_datasets(dataset_config: Any) -> Dict[str, Dict[str, Any]]:
    """Normalize report dataset config into a named-dataset mapping."""
    if not dataset_config:
        return {}

    if isinstance(dataset_config, list):
        normalized: Dict[str, Dict[str, Any]] = {}
        for item in dataset_config:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            spec = dict(item)
            spec.pop("name", None)
            normalized[name] = spec
        return normalize_report_datasets(normalized)

    if not isinstance(dataset_config, dict):
        return {}

    normalized = {}
    for name, spec in dataset_config.items():
        dataset_name = str(name or "").strip()
        if not dataset_name:
            continue

        if isinstance(spec, str):
            normalized[dataset_name] = {"sql": spec, "mode": "many"}
            continue

        if not isinstance(spec, dict):
            continue

        sql = spec.get("sql")
        if not isinstance(sql, str) or not sql.strip():
            continue

        mode = str(spec.get("mode") or "many").strip().lower()
        if mode not in ("many", "one", "scalar"):
            mode = "many"

        normalized[dataset_name] = {
            "sql": sql,
            "mode": mode,
        }

    return normalized


def render_report_datasets(
    dataset_config: Any,
    parameters: Mapping[str, Any],
) -> Dict[str, Any]:
    """Execute configured report datasets and return a template context mapping."""
    datasets = normalize_report_datasets(dataset_config)
    rendered: Dict[str, Any] = {}

    for name, spec in datasets.items():
        sql = spec["sql"]
        mode = spec.get("mode", "many")
        if mode == "one":
            rendered[name] = run_sql_one(sql, parameters)
        elif mode == "scalar":
            rendered[name] = run_sql_scalar(sql, parameters)
        else:
            rendered[name] = run_sql_many(sql, parameters)

    return rendered
