"""Rules for SQL that the page designer runs on a model's behalf.

Nothing read from a row may reach the provider. PostgreSQL quotes row values
in some errors, so its messages are only passed on when planning a query, before
any row is read. Queries
that touch accounts, keys or settings are checked for column names without
reading a row.
"""

import json
import re

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

PRIVATE_TABLES = frozenset({
    "engine.api_keys",
    "engine.api_requests",
    "engine.global_settings",
    "engine.printer",
    "public.user",
})
# Statistics and most other system tables hold samples of private tables. These only describe structure.
CATALOG_TABLES = frozenset({
    "pg_attrdef", "pg_attribute", "pg_class", "pg_collation", "pg_constraint", "pg_depend", "pg_enum",
    "pg_index", "pg_namespace", "pg_sequence", "pg_type",
})
# Functions that run a query held in text, or read the server, so the plan cannot show what they touch.
# Names are matched anywhere, because PostgreSQL may run these while planning.
UNSAFE_FUNCTIONS = re.compile(
    r"\b(?:(?:query|table|schema|database|cursor)_to_xml\w*|dblink\w*|pg_read_\w+|pg_ls_\w+|pg_stat_file|"
    r"pg_stat_get_\w+|pg_sleep\w*|lo_(?:get|put|open|import|export|from_bytea)|loread|"
    r"ts_stat|ts_rewrite|crosstab\w*|connectby|current_setting|set_config|pg_show_all_settings)\b|\bU&[\"']",
    re.I,
)
# PostgreSQL class 42 errors describe the query: syntax, unknown names and mismatched types.
_QUERY_ERROR = "42"
_ADVICE = {
    "22": "A value does not fit the type or operation used on it. Check casts, dates and arithmetic.",
    "25": "Only read-only queries can be checked.",
    "57": "The query took too long. Add filters or simplify it.",
}
_QUOTED_VALUES = (
    (re.compile(r'(invalid input[^:"]*|malformed[^:"]*|out of range[^:"]*):\s*".*', re.I | re.S), r"\1 (value hidden)"),
    (re.compile(r'value ".*?" (is|for|too)\b', re.I | re.S), r"value (hidden) \1"),
    (re.compile(r"Key \(([^)]*)\)=\(.*?\)", re.I | re.S), r"Key (\1)=(hidden)"),
)


class QueryError(ValueError):
    """A problem with the query itself, found before any row was read."""


def _message(exc):
    orig = getattr(exc, "orig", None)
    return str(getattr(orig, "pgcode", None) or ""), getattr(getattr(orig, "diag", None), "message_primary", None)


def describe_error(exc):
    """Explain an error raised while a query ran. PostgreSQL's own message may quote a row, so it is not used."""
    code, _ = _message(exc)
    return {"error": _ADVICE.get(code[:2], "The query failed while reading rows."), "sqlstate": code or None}


def hide_values(message):
    """Remove quoted row values from error text the browser reports back."""
    for pattern, replacement in _QUOTED_VALUES:
        message = pattern.sub(replacement, message)
    return message


def _relations(node):
    if isinstance(node, dict):
        if node.get("Relation Name"):
            yield str(node.get("Schema") or "public"), str(node["Relation Name"])
        for value in node.values():
            yield from _relations(value)
    elif isinstance(node, list):
        for value in node:
            yield from _relations(value)


def reads_private_data(conn, sql, params, private=PRIVATE_TABLES):
    """Plan the query and say whether PostgreSQL would read a private table.

    The plan covers views and aliases. No row is read, so messages about unknown
    names and syntax are safe to pass on. Call this before running the query.
    """
    refusal = "This query uses a function that cannot be checked here."
    if UNSAFE_FUNCTIONS.search(sql):
        raise QueryError(refusal)
    try:
        plan = conn.execute(text("EXPLAIN (VERBOSE, FORMAT JSON) " + sql), params).scalar()
    except SQLAlchemyError as exc:
        code, message = _message(exc)
        if not message or not code.startswith(_QUERY_ERROR):
            raise QueryError(_ADVICE.get(code[:2], "Query could not be checked.")) from exc
        for value in params.values():
            message = message.replace(f'"{value}"', "(parameter value)")
        raise QueryError(f"{message[:300]} ({code})") from exc
    plan = json.loads(plan) if isinstance(plan, str) else plan
    if UNSAFE_FUNCTIONS.search(json.dumps(plan)):
        raise QueryError(refusal)
    for schema, name in _relations(plan):
        if schema.startswith("pg_") and name not in CATALOG_TABLES:
            return True
        if f"{schema}.{name}" in private:
            return True
    return False
