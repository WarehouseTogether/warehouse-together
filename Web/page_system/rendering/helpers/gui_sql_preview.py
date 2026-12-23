from typing import Any, Dict, List, Tuple

from sqlalchemy import text

from Web.database import db


def fetch_table_sql_preview(json_data: Dict[str, Any], limit: int = 5) -> Tuple[List[str], List[List[Any]], List[str]]:
    """Return preview headers, rows, and types for a table page's SQL.

    This is a shared helper used by Flask GUI endpoints and (optionally) legacy editors.
    It does not interact with Flask request/flash APIs so it can be imported broadly.
    """
    table_element = (json_data.get('elements') or {}).get('table', {})
    sql_query = table_element.get('sql')

    if not sql_query:
        return [], [], []

    # Extract default parameters using proper casting logic
    from Web.page_system.rendering.helpers.param_utils import _cast  # Local import to avoid cycles
    from flask import current_app

    parameters = json_data.get('parameters', {})
    default_params: Dict[str, Any] = {}
    for param_name, param_info in parameters.items():
        if isinstance(param_info, dict):
            param_type = param_info.get('type', 'string')
            default_value = param_info.get('default', '')
            default_params[param_name] = _cast(param_name, default_value, param_type, current_app.logger)
        else:
            default_params[param_name] = _cast(param_name, param_info or '', 'string', current_app.logger)

    session = db.session
    try:
        # Ensure we don't fetch huge datasets
        if f"limit {limit}" not in sql_query.lower() and "limit" not in sql_query.lower():
            stmt = text(sql_query + f" LIMIT {limit}")
        else:
            stmt = text(sql_query)

        from Web.page_system.rendering.helpers.param_utils import current_user_binds
        result = session.execute(stmt, {**default_params, **current_user_binds()})

        headers: List[str] = list(result.keys())
        raw_rows = result.fetchmany(limit)
        rows: List[List[Any]] = [list(r) for r in raw_rows]

        # Column types best-effort
        column_types: List[str] = []
        description = None
        if hasattr(result, 'cursor') and getattr(result, 'cursor') is not None:
            description = getattr(result.cursor, 'description', None)

        if description:
            try:
                oid_to_type_query = "SELECT oid, typname FROM pg_type;"
                type_rows = session.execute(text(oid_to_type_query)).fetchall()
                oid_to_type_map = {row_data[0]: row_data[1] for row_data in type_rows}
                column_types = [oid_to_type_map.get(col.type_code, "unknown") for col in description]
            except Exception:
                column_types = ["unknown"] * len(headers)
        else:
            column_types = ["unknown"] * len(headers)

        return headers, rows, column_types
    except Exception as e:
        session.rollback()
        # Return error as headers string to preserve previous contract, but keep types & rows None
        return [str(e)], [], []

