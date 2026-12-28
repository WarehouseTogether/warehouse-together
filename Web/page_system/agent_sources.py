"""What an agent may look up besides pages: the API's description, the database and the application's own code.

Nothing here changes anything. Queries run in a read-only transaction, and
accounts, keys, settings and other people's agent chats are never read. The
database and the code are not covered by page permissions, so ``agents`` only
offers them to administrators.
"""

from __future__ import annotations

import json
from pathlib import Path
import re

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from Web.api.sql_rule_common import normalize_rule_sql
from Web.database import db
from Web.page_system import assistant_library, assistant_sql
from Web.page_system.rendering.helpers.page_runtime import rows_to_dicts

PRIVATE_TABLES = assistant_sql.PRIVATE_TABLES | {"engine.agent_conversations", "engine.agent_log"}
# PostgreSQL's own functions can stop sessions or read the server, even in a read-only transaction.
SERVER_NAMES = re.compile(r"\bpg_(?!typeof\b)\w*", re.I)
QUERY_SECONDS = 10
MAX_ROWS = 100
METHODS = ("get", "post", "put", "patch", "delete")

ROOT = Path(__file__).resolve().parents[2]
CODE_FOLDERS = ("Web", "Handset_Server", "Scheduler", "gui/src", "docs")
CODE_TYPES = {".py", ".ts", ".tsx", ".sql", ".md"}
LEFT_OUT = {"static", "__pycache__", "node_modules", "private"}
# Holds this installation's settings and their fallbacks, not how anything works.
LEFT_OUT_FILES = {"Web/config.py"}
MAX_LINES = 200


class ToolError(ValueError):
    """A problem the model can correct or explain."""


def words(value):
    return {word[:-1] if len(word) > 3 and word.endswith("s") else word for word in re.findall(r"[a-z0-9]+", str(value).lower())}


def score(wanted, *weighted):
    """Match on whole words, most weight first. Something matching more of the words always ranks higher."""
    best = {}
    for weight, value in weighted:
        for word in wanted & words(value):
            best[word] = max(best.get(word, 0), weight)
    return len(best) * 10 + sum(best.values()) if best else 0


def _wanted(arguments, example):
    wanted = words(arguments.get("words") or "")
    if not wanted:
        raise ToolError(f"Give words to look for, such as '{example}'.")
    return wanted


# --- The API


def resolve(spec, schema, depth=0):
    """A schema with its references followed and its parts joined."""
    schema = schema if isinstance(schema, dict) else {}
    if "$ref" in schema and depth < 8:
        group, name = schema["$ref"].split("/")[-2:]
        return resolve(spec, spec.get("components", {}).get(group, {}).get(name), depth + 1)
    if "allOf" in schema and depth < 8:
        joined = {"type": "object", "properties": {}, "required": []}
        for part in schema["allOf"]:
            part = resolve(spec, part, depth + 1)
            joined["properties"].update(part.get("properties") or {})
            joined["required"] += part.get("required") or []
        return joined
    return schema


def _shape(spec, schema, depth=0):
    """A schema in the fewest words that still say what to send."""
    schema = resolve(spec, schema)
    if schema.get("properties"):
        if depth > 3:
            return "object"
        needed = schema.get("required") or []
        return {
            name + (" (required)" if name in needed else ""): _shape(spec, value, depth + 1)
            for name, value in schema["properties"].items()
            if not (isinstance(value, dict) and value.get("readOnly"))
        }
    if schema.get("type") == "array":
        return [_shape(spec, schema.get("items"), depth + 1)]
    about = str(schema.get("format") or schema.get("type") or "any")
    options = [str(option) for option in schema.get("enum") or [] if option is not None]
    return f"{about}: {' | '.join(options[:30])}" if options else about


def body_schema(spec, operation):
    body = operation.get("requestBody") or {}
    return resolve(spec, ((body.get("content") or {}).get("application/json") or {}).get("schema"))


def query_names(operation):
    return [p["name"] for p in operation.get("parameters") or [] if isinstance(p, dict) and p.get("in") == "query"]


def _entry(spec, method, path, operation):
    """One operation, and what it takes."""
    entry = {"method": method.upper(), "path": path}
    for key in ("summary", "description"):
        if operation.get(key):
            entry[key] = str(operation[key])[:400]
    query = {
        p["name"] + (" (required)" if p.get("required") else ""): _shape(spec, p.get("schema"))
        for p in operation.get("parameters") or [] if isinstance(p, dict) and p.get("in") == "query"
    }
    if query:
        entry["query"] = query
    body = body_schema(spec, operation)
    if body:
        entry["body"] = _shape(spec, body)
    return entry


def screen_operations(spec, kind):
    """The published operations a purpose-built screen calls, taken from the addresses in its own source."""
    try:
        source = "\n".join(assistant_library.renderer_lines(kind))
    except KeyError:
        return []
    # `/api/waves/${waveId}/orders?x=1` in the source is /api/waves/{wave_id}/orders in the description.
    source = re.sub(r"\$\{[^{}]*\}", "{}", source)
    used, method = set(), None
    for call, address in re.findall(r"""\bhttp\.(get|post|put|patch|delete)\b|['"`](/api/[^'"`?\s]+)""", source):
        if call:
            method = call
            continue
        # An address kept in a variable does not say how it is called, so it could be any of them.
        used |= {(kind_of_call, address.rstrip("/")) for kind_of_call in ([method] if method else METHODS)}
        method = None
    return [
        _entry(spec, method, path, operation)
        for path, operations in spec.get("paths", {}).items()
        for method, operation in operations.items()
        if (method, re.sub(r"\{[^{}]*\}", "{}", path)) in used
    ]


def find_api(spec, arguments):
    """Operations matching the words, with what each takes."""
    wanted = _wanted(arguments, "task priority")
    found = []
    for path, operations in spec.get("paths", {}).items():
        for method, operation in operations.items():
            if method not in METHODS:
                continue
            body = body_schema(spec, operation)
            rank = score(
                wanted, (4, re.sub(r"\{.*?\}", "", path)), (3, operation.get("summary") or ""),
                (1, f"{operation.get('description') or ''} {' '.join(body.get('properties') or {})} {method}"),
            )
            if not rank:
                continue
            found.append(((-rank, path.count("{"), path, method), _entry(spec, method, path, operation)))
    if not found:
        return {"operations": [], "note": "Nothing matched. Try other words, such as the record's name."}
    return {"operations": [entry for _, entry in sorted(found, key=lambda item: item[0])[:8]]}


def check_body(spec, operation, body):
    """Refuse a body the API would refuse, before the user is asked about it."""
    schema = body_schema(spec, operation)
    properties = schema.get("properties") or {}
    writable = [name for name, value in properties.items() if not resolve(spec, value).get("readOnly")]
    missing = sorted(set(schema.get("required") or []) - set(body))
    if missing:
        raise ToolError(f"The body is missing: {', '.join(missing)}.")
    unknown = sorted(set(body) - set(writable))
    if unknown and (properties or not schema):
        raise ToolError(f"The body does not take: {', '.join(unknown)}. It takes: {', '.join(writable) or 'nothing'}.")


# --- The database


def _read_only(connection):
    connection.exec_driver_sql("SET TRANSACTION READ ONLY")
    connection.exec_driver_sql(f"SET LOCAL statement_timeout = '{QUERY_SECONDS}s'")


def query(arguments):
    """Rows from one SELECT, run so that it cannot change anything."""
    try:
        sql = normalize_rule_sql(arguments.get("sql"))
    except ValueError as exc:
        raise ToolError(f"{exc}. A semicolon is not allowed anywhere, even inside text.") from None
    if SERVER_NAMES.search(sql):
        raise ToolError("Names starting with pg_ cannot be used. Use schema to see tables and columns.")
    limit = arguments.get("limit")
    limit = min(MAX_ROWS, max(1, limit)) if type(limit) is int else 50
    # A colon starts a parameter in SQLAlchemy. This query has none, so each one is meant as written.
    whole = re.sub(r"(?<!:):(?=\w)", r"\\:", f"SELECT * FROM (\n{sql}\n) AS agent_query LIMIT {limit + 1}")
    try:
        with db.engine.connect() as connection, connection.begin() as transaction:
            _read_only(connection)
            if assistant_sql.reads_private_data(connection, whole, {}, PRIVATE_TABLES):
                raise ToolError("This reads accounts, keys, settings, agent chats or system tables, which are not available to you.")
            rows = rows_to_dicts(connection.execute(text(whole)))
            transaction.rollback()
    except assistant_sql.QueryError as exc:
        raise ToolError(str(exc)) from exc
    except SQLAlchemyError as exc:
        raise ToolError(assistant_sql.describe_error(exc)["error"]) from exc
    result = {"rows": rows[:limit]}
    if len(rows) > limit:
        result["note"] = f"There are more than {limit} rows. Count or filter them in the query."
    return result


_TABLES = text("""
    SELECT n.nspname || '.' || c.relname AS name, c.oid, c.relkind::text AS kind,
           array_agg(a.attname::text ORDER BY a.attnum) AS columns
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
    WHERE n.nspname IN ('wms', 'engine') AND c.relkind IN ('r', 'p', 'v', 'm')
    GROUP BY 1, 2, 3 ORDER BY 1
""")
_COLUMNS = text("""
    SELECT a.attname::text AS name, format_type(a.atttypid, a.atttypmod) || CASE WHEN a.attnotnull THEN ' not null' ELSE '' END AS type
    FROM pg_attribute a WHERE a.attrelid = :oid AND a.attnum > 0 AND NOT a.attisdropped ORDER BY a.attnum
""")
_RULES = text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid = :oid AND contype IN ('p', 'u', 'f', 'c') ORDER BY contype DESC, conname")
_USED_BY = text("SELECT DISTINCT conrelid::regclass::text FROM pg_constraint WHERE confrelid = :oid AND contype = 'f' ORDER BY 1")


def schema(arguments):
    """The structure of the live database, including views. Never a row."""
    name = str(arguments.get("table") or "").strip().lower()
    with db.engine.connect() as connection, connection.begin() as transaction:
        _read_only(connection)
        tables = {t["name"]: t for t in connection.execute(_TABLES).mappings() if t["name"] not in PRIVATE_TABLES}
        if not name:
            wanted = _wanted(arguments, "stock movement")

            def rank(key):
                name = key.split(".")[1]
                # "order lines" should find orderlines.
                within = " ".join(word for word in wanted if len(word) > 2 and word in name)
                return score(wanted, (4, name), (3, within), (1, " ".join(tables[key]["columns"])))

            ranked = sorted((-found, key) for key in tables if (found := rank(key)))
            if not ranked:
                return {"tables": {}, "note": "Nothing matched. Try other words."}
            return {"tables": {key: tables[key]["columns"] for _, key in ranked[:8]}, "note": "Give table to see types, keys and allowed values."}
        table = tables.get(name) or tables.get(f"wms.{name}") or tables.get(f"engine.{name}")
        if table is None:
            raise ToolError(f"There is no table '{name}' available to you. Look for it with words.")
        key = {"oid": table["oid"]}
        result = {"table": table["name"], "columns": {c["name"]: c["type"] for c in connection.execute(_COLUMNS, key).mappings()}}
        if table["kind"] in ("v", "m"):
            result["view"] = connection.scalar(text("SELECT pg_get_viewdef(:oid)"), key)
        else:
            result["rules"] = list(connection.scalars(_RULES, key))
            result["used_by"] = list(connection.scalars(_USED_BY, key))
        transaction.rollback()
    return result


# --- The application's own code


def _code_file(path):
    name = path.relative_to(ROOT).as_posix()
    return (
        path.suffix in CODE_TYPES and name not in LEFT_OUT_FILES
        and any(name.startswith(folder + "/") for folder in CODE_FOLDERS)
        and not any(part in LEFT_OUT or part.startswith(".") for part in Path(name).parts)
    )


def _code_files():
    for folder in CODE_FOLDERS:
        for path in sorted((ROOT / folder).rglob("*")):
            # Links could lead outside the application.
            if path.is_file() and not path.is_symlink() and _code_file(path):
                yield path


def code(arguments):
    """Find lines in the application's source, or read part of one file."""
    if arguments.get("file"):
        path = (ROOT / str(arguments["file"])).resolve()
        if ROOT not in path.parents or not path.is_file() or not _code_file(path):
            raise ToolError("There is no such file available to you. Use words to look for it.")
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        first = arguments.get("from")
        first = max(1, first) if type(first) is int else 1
        shown = lines[first - 1:first - 1 + MAX_LINES]
        if not shown:
            raise ToolError(f"The file has {len(lines)} lines.")
        return {"file": path.relative_to(ROOT).as_posix(), "lines": len(lines), "from": first, "text": "\n".join(shown)}
    phrase = str(arguments.get("words") or "").strip().lower()
    terms = phrase.split()
    if len(phrase) < 3:
        raise ToolError("Give words to look for, such as a function, table or message, or a file to read.")
    found = []
    for path in _code_files():
        name = path.relative_to(ROOT).as_posix()
        content = path.read_text(encoding="utf-8", errors="replace")
        lowered = content.lower()
        if not all(term in lowered or term in name.lower() for term in terms):
            continue
        lines = content.splitlines()
        exact = [i for i, line in enumerate(lines, 1) if phrase in line.lower()]
        hits = exact or [i for i, line in enumerate(lines, 1) if any(term in line.lower() for term in terms)]
        # A line that defines something says more than one that uses it.
        hits.sort(key=lambda i: not re.match(r"\s*(async def|def|class|export|function|const|#)", lines[i - 1]))
        in_name = sum(term in name.lower() for term in terms)
        found.append(((not exact, -in_name, name.endswith(".md"), -len(hits), name),
                      {"file": name, "lines": {i: lines[i - 1].strip()[:200] for i in sorted(hits[:5])}}))
    if not found:
        return {"files": [], "note": "Nothing matched every word. Try fewer words."}
    found.sort(key=lambda item: item[0])
    return {"files": [entry for _, entry in found[:10]], "found": len(found), "note": "Read one with file and from."}
