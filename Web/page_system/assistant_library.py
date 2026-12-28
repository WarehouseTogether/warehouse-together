"""Read-only page references for the admin designer."""

from contextlib import contextmanager
import contextvars
from difflib import SequenceMatcher
import json
import os
from pathlib import Path
import re

from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from Web.api.sql_rule_common import normalize_rule_sql

from Web.database import db
from Web.page_system import assistant_sql
from Web.models import LookupSources, Pages, PageVersions


CREDENTIAL = re.compile(r'"(?:password|authorization|api[_-]?key|access_token|secret)"\s*:', re.I)

# --- Context budget -------------------------------------------------------
# Requests are measured in characters of compact JSON. The budget is derived
# from the selected model's input window so large pages and long lookup
# sessions use the space the model actually has; lookups are compacted as the
# request approaches it.
DEFAULT_BUDGET = 64000
CHARS_PER_TOKEN = 3
BUDGET_SAFETY = 0.75  # JSON tokenises densely; stay well inside the window.
OUTPUT_RESERVE_TOKENS = 16384
# Input windows per provider model. Override with WT_PAGE_AI_CONTEXT_TOKENS.
MODEL_CONTEXT_TOKENS = {
    "gemini-3.1-flash-lite": 1_048_576,
    "gemini-3.5-flash-lite": 1_048_576,
    "gpt-6-luna": 922_000,
    "gpt-5.4-mini": 400_000,
    "gpt-5.4": 400_000,
}
FALLBACK_CONTEXT_TOKENS = 128_000
# Lookups kept when the page itself fills the working budget, so the model does not repeat them.
HISTORY_FLOOR = 24000
_BUDGET = contextvars.ContextVar("page_assistant_budget", default=DEFAULT_BUDGET)
_WINDOW = contextvars.ContextVar("page_assistant_window", default=None)


def budget():
    """Characters to aim for in one model request. Falls as the run's token limit is spent."""
    return _BUDGET.get()


def window():
    """Most characters the selected model can accept in one request."""
    return _WINDOW.get() or budget()


def openai_model(model_choice):
    """The model name to send to OpenAI. "openai" means the one set on the server."""
    return model_choice if model_choice != "openai" else os.getenv("WT_PAGE_AI_MODEL") or "gpt-5.4-mini"


def model_context_tokens(model_choice):
    override = os.getenv("WT_PAGE_AI_CONTEXT_TOKENS", "")
    if override.isdigit():
        return int(override)
    return MODEL_CONTEXT_TOKENS.get(openai_model(model_choice), FALLBACK_CONTEXT_TOKENS)


def context_chars(model_choice):
    tokens = model_context_tokens(model_choice) - OUTPUT_RESERVE_TOKENS
    return max(DEFAULT_BUDGET, int(tokens * CHARS_PER_TOKEN * BUDGET_SAFETY))


@contextmanager
def use_budget(chars, window_chars=None):
    token = _BUDGET.set(int(chars))
    window_token = _WINDOW.set(int(window_chars or chars))
    try:
        yield
    finally:
        _WINDOW.reset(window_token)
        _BUDGET.reset(token)


def _items(value):
    return value if isinstance(value, dict) else {}


def _words(text):
    return {word.rstrip("s") for word in re.findall(r"[a-z0-9]+", text.lower()) if len(word) > 2}


def _links(config):
    table = _items(_items(config.get("elements")).get("table"))
    for group in ("columns", "buttons"):
        for item in _items(table.get(group)).values():
            link = _items(_items(item).get("link"))
            if link.get("link_page"):
                yield link["link_page"], link.get("parameters", {}), "table"
    fields = config.get("form_structure") or []
    for item in [*fields, *_items(table.get("buttons")).values()]:
        action = _items(_items(item).get("action"))
        nav = _items(_items(action.get("on_success")).get("navigate"))
        if nav.get("page"):
            yield nav["page"], nav.get("params", {}), "navigate"
    for tile in _items(config.get("dashboard")).get("widgets", []) or []:
        if _items(tile).get("page"):
            yield tile["page"], {}, "widget"
    widget = _items(config.get("widget"))
    if widget.get("link"):
        yield widget["link"], {widget["linkParam"]: True} if widget.get("linkParam") else {}, "link"


def read_library():
    # The caller is the same authenticated admin who can open every active page.
    query = (
        select(Pages.name, Pages.alias, Pages.type, PageVersions.data)
        .join(PageVersions, PageVersions.page_id == Pages.id)
        .where(Pages.active.is_(True), PageVersions.live_version.is_(True))
        .order_by(Pages.name)
    )
    pages = {}
    with db.engine.connect() as conn:
        for name, alias, kind, data in conn.execute(query):
            if isinstance(data, str):
                try:
                    data = json.loads(data)
                except ValueError:
                    continue
            if not name or not isinstance(data, dict):
                continue
            title = _items(data.get("header")).get("title") or alias or name
            params = {
                key: [_items(spec).get("type", "string"), bool(_items(spec).get("required"))]
                for key, spec in _items(data.get("parameters")).items()
            }
            pages[name] = (str(title)[:100], (kind or "").lower(), params, data)
    return pages


def _layout(config):
    table = _items(_items(config.get("elements")).get("table"))
    layout = {}
    columns = _items(table.get("columns"))
    if columns:
        visible = [(key, col) for key, col in columns.items() if isinstance(col, dict) and col.get("visible", True)]
        visible.sort(key=lambda x: x[1]["sort_order"] if isinstance(x[1].get("sort_order"), int) else 999)
        layout["columns"] = [[key, c.get("title"), c.get("display_type") or c.get("type")] for key, c in visible[:24]]
    controls = [*_items(table.get("buttons")).values(), *(config.get("form_structure") or [])]
    if controls:
        layout["controls"] = [
            [
                c.get("name") or c.get("id"),
                c.get("button_label") or c.get("label") or c.get("title"),
                c.get("type", "button"),
                _items(c.get("action")).get("type"),
                _items(c.get("link")).get("link_page"),
            ]
            for c in controls[:32]
            if isinstance(c, dict)
        ]
    if config.get("form_layout"):
        grid = _items(config["form_layout"])
        layout["grid"] = {k: grid[k] for k in ("columns", "gap", "label_position") if k in grid}
    if config.get("dashboard"):
        layout["tiles"] = [
            [t.get("page"), t.get("width"), t.get("height")]
            for t in _items(config["dashboard"]).get("widgets", [])
            if isinstance(t, dict)
        ]
    if config.get("widget"):
        widget = _items(config["widget"])
        layout["widget"] = {
            k: widget[k] for k in ("kind", "color", "label", "value", "link", "linkParam") if k in widget
        }
    if config.get("load_sql"):
        layout["loadedFields"] = {
            f["name"]: f["autoPopulateColumn"]
            for f in config.get("form_structure") or []
            if isinstance(f, dict) and isinstance(f.get("name"), str) and isinstance(f.get("autoPopulateColumn"), str)
        }
    layout["opens"] = sorted({name for name, _, _ in _links(config) if isinstance(name, str)})
    return layout


def add_context(context, pages, current, config, page_budget=None):
    prompt = context["prompt"].lower()
    terms = _words(prompt)
    related = _words(current)
    targets = {name for name, _, _ in _links(config) if isinstance(name, str)}

    def score(name):
        title, kind, params, _ = pages[name]
        words = _words(name + " " + title)
        explicit = name.lower() in prompt or title.lower() in prompt
        return (
            explicit,
            len(terms & words),
            len(terms & _words(" ".join(params))),
            name in targets,
            len(related & words),
            kind == "widget" and context["type"] == "dashboard",
        )

    page_budget = page_budget or max(4500, budget() // 20)
    remaining = min(page_budget, budget() - 1000 - len(json.dumps(context, separators=(",", ":"))))
    if remaining < 900:
        return
    library = {"current": current, "pages": {}, "layouts": {}}
    ranked = sorted((n for n in pages if n != current), key=score, reverse=True)
    for name in ranked:
        title, kind, params, _ = pages[name]
        entry = [title, kind, params]
        cost = len(json.dumps({name: entry}))
        if remaining - cost < page_budget // 2 and len(library["pages"]) >= 8:
            break
        if cost < remaining:
            library["pages"][name] = entry
            remaining -= cost
    for name in list(library["pages"])[:4]:
        layout = _layout(pages[name][3])
        cost = len(json.dumps({name: layout}))
        if cost < remaining:
            library["layouts"][name] = layout
            remaining -= cost
    context["library"] = library


def validate_links(before, after, pages):
    existing = list(_links(before))
    columns = _items(_items(_items(after.get("elements")).get("table")).get("columns"))
    for target, params, kind in _links(after):
        if (target, params, kind) in existing:
            continue
        name = str(target).lstrip("/")
        if name not in pages:
            raise ValueError(f"Unknown or inactive destination '{name}'. Use an exact page name from the library.")
        _, destination, inputs, _ = pages[name]
        if kind == "widget":
            if destination != "widget":
                raise ValueError(f"Dashboard tile '{name}' must reference a widget.")
            continue
        if not isinstance(params, dict):
            raise ValueError(f"Expected parameter mappings for {name}.")
        missing = [key for key, (_, required) in inputs.items() if required and key not in params]
        if missing:
            raise ValueError(f"{name} requires parameters: {', '.join(missing)}")
        for spec in params.values():
            if _items(spec).get("type") == "table_column" and spec.get("value") not in columns:
                raise ValueError(f"Unknown source column for {name}: {spec.get('value')}")


def _size(value):
    return len(json.dumps(value, separators=(",", ":")))


def _public_fields(value):
    if isinstance(value, dict):
        return {
            k: _public_fields(v)
            for k, v in value.items()
            if k not in ("example", "examples", "default", "externalDocs")
        }
    if isinstance(value, list):
        return [_public_fields(v) for v in value]
    return value


def api_docs(spec, prompt, budget):
    """Select operations and follow local schema references only."""
    terms = _words(prompt) - {"api", "the", "for", "and", "page", "with", "from", "add"}
    matches = []
    for path, methods in spec.get("paths", {}).items():
        for method, op in methods.items():
            if method not in ("get", "post", "put", "patch", "delete"):
                continue
            title = op.get("summary") or op.get("operationId") or ""
            score = 100 * (path.lower() in prompt.lower()) + 4 * len(_words(path) & terms) + len(_words(title) & terms)
            if score:
                matches.append((score, method.upper() + " " + path, op))
    docs = {}
    pending = []

    def include(key, value):
        clean = _public_fields(value)
        if _size({**docs, key: clean}) > budget:
            return False
        docs[key] = clean
        pending.extend(re.findall(r'#/components/([\w-]+)/([\w.-]+)', json.dumps(clean)))
        return True

    for _, key, op in sorted(matches, reverse=True)[:5]:
        if not include(key, op):
            include(key, {"summary": op.get("summary"), "partial": True})
        while pending:
            group, name = pending.pop()
            ref = f"#/components/{group}/{name}"
            schema = spec.get("components", {}).get(group, {}).get(name)
            if schema and ref not in docs:
                include(ref, schema)
    return docs


def renderer_lines(kind):
    files = {
        "report": ["ReportPage.tsx"],
        "label": ["LabelPage.tsx", "labelLayout.ts"],
        "wave_order_selection": ["WaveOrderSelection.tsx"],
        "process_flow": ["ProcessFlowViewer.tsx"],
        "packing_bench": ["PackingBench.tsx"],
        "inbound_schedule": ["InboundSchedulePage.tsx"],
        "agent": ["AgentPage.tsx"],
        "record": ["RecordPage.tsx"],
        "timeline": ["TimelinePage.tsx"],
        "matrix": ["MatrixPage.tsx"],
        "workbench": ["WorkbenchPage.tsx", "workbenchConfig.ts"],
        "inspection": ["InspectionPage.tsx"],
        "warehouse_3d": ["Warehouse3DPage.tsx"],
        "builtin": ["BuiltInScreen.tsx"],
        "table": ["StatusBadge.tsx", "DynamicTable.tsx"],
        "form": ["formLayout.ts", "DynamicForm.tsx"],
        "dashboard": ["DashboardPage.tsx"],
        "widget": ["DashboardPage.tsx"],
    }
    directory = Path(__file__).resolve().parents[1] / "static/neo/designer"
    lines = []
    for file in files[kind]:
        source = directory / (file + ".txt")
        if source.is_file():
            lines.extend(["// " + file, *source.read_text(encoding="utf8").splitlines()])
    return lines


def _rank_names(names,query):
    # Match legacy spellings such as inbound_order_lines against inbound_orderlines.
    needle=re.sub(r"[^a-z0-9]","",query.lower().split(".")[-1])
    if not needle:
        return []
    def score(name):
        key=re.sub(r"[^a-z0-9]","",name.lower().split(".")[-1])
        return (key==needle,needle in key,SequenceMatcher(None,needle,key).ratio())
    return sorted(names,key=score,reverse=True)[:6]


SCHEMAS = ("wms", "engine")


def search_schema(query):
    with db.engine.connect() as conn:
        result=conn.execute(text("""
            SELECT table_schema,table_name,column_name,data_type FROM information_schema.columns
            WHERE table_schema IN ('wms','engine') ORDER BY table_schema,table_name,ordinal_position
        """))
        tables={}
        for schema,name,column,kind in result:
            tables.setdefault(schema+"."+name,{})[column]=kind
    matches={}
    for name in _rank_names(tables,query):
        matches[name]=tables[name]
        if _size(matches)>max(6000,budget()//40):
            break
    return matches


MODEL_FILES = ("Web/models.py", "Web/printing/models.py")


def _model_blocks():
    root = Path(__file__).resolve().parents[2]
    for relative in MODEL_FILES:
        path = root / relative
        if not path.is_file():
            continue
        lines = path.read_text(encoding="utf8").splitlines()
        starts = [i for i, line in enumerate(lines) if re.match(r"(class|def) \w", line)] + [len(lines)]
        for start, end in zip(starts, starts[1:]):
            match = re.match(r"class (\w+)", lines[start])
            if not match:
                continue
            body = "\n".join(lines[start:end]).rstrip()
            table = re.search(r"__tablename__\s*=\s*['\"]([\w.]+)['\"]", body)
            yield f"{relative}:{start + 1} {match.group(1)}", match.group(1), table.group(1) if table else "", body


def read_models(query):
    """Return SQLAlchemy model definitions whose class, table or body matches the query."""
    needle = re.sub(r"[^a-z0-9]", "", query.lower().split(".")[-1])
    if not needle:
        return "Give a model class, table name or column keyword."
    ranked = []
    for key, name, table, body in _model_blocks():
        names = {re.sub(r"[^a-z0-9]", "", n.lower()) for n in (name, table) if n}
        score = (
            needle in names,
            any(needle in n for n in names),
            query.lower() in body.lower(),
            max((SequenceMatcher(None, needle, n).ratio() for n in names), default=0),
        )
        ranked.append((score, key, body))
    ranked.sort(key=lambda item: item[0], reverse=True)
    found = {}
    for score, key, body in ranked[:4]:
        if not any(score[:3]) and score[3] < 0.6:
            continue
        found[key] = body[: max(6000, budget() // 40)]
        if _size(found) > max(14000, budget() // 10):
            break
    return found or "No matching model. Try search_schema for the live tables."


SEQUENCE_PATTERN = (
    "Pages take the next number in load_sql, e.g. WITH s AS (SELECT sr.prefix, sr.suffix, sr.pad_width, sr.pad_char, "
    "nextval(format('%I.%I', sr.db_schema, sr.db_sequence_name)::regclass) AS v FROM engine.sequence_registry sr "
    "WHERE sr.code = '<code>' AND sr.is_active) SELECT s.prefix || CASE WHEN s.pad_width > 0 THEN "
    "lpad(s.v::text, s.pad_width, s.pad_char) ELSE s.v::text END || s.suffix AS \"<alias>\" FROM s. "
    "Each page load takes one number. Previews read the next value without consuming it."
)


def list_sequences(query):
    with db.engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT code, description, prefix, suffix, pad_width, pad_char, db_schema, db_sequence_name
            FROM engine.sequence_registry WHERE is_active ORDER BY code
        """)).mappings().all()
    terms = _words(query or "")
    sequences = {
        row["code"]: {k: row[k] for k in ("description", "prefix", "suffix", "pad_width", "pad_char", "db_schema", "db_sequence_name")}
        for row in rows
        if not terms or query.strip().lower() == "all" or terms & _words(" ".join(str(row[k] or "") for k in ("code", "description", "prefix")))
        or any(t in str(row["code"]).lower() for t in terms)
    }
    return {"sequences": sequences or {row["code"]: row["prefix"] for row in rows}, "usage": SEQUENCE_PATTERN}


def search_lookups(query):
    with db.engine.connect() as conn:
        codes=conn.scalars(select(LookupSources.code).where(LookupSources.is_active.is_(True)).order_by(LookupSources.code)).all()
    return {"closest_active_lookup_codes":_rank_names(codes,query)}


_NEXTVAL = re.compile(r"\bnextval\s*\(", re.I)


def preview_safe_sql(sql):
    """Replace nextval(x) with the value it would return, so read-only previews neither fail nor consume numbers."""
    out, i = [], 0
    while True:
        match = _NEXTVAL.search(sql, i)
        if not match:
            out.append(sql[i:])
            return "".join(out)
        depth, j, quote = 1, match.end(), None
        while j < len(sql) and depth:
            char = sql[j]
            if quote:
                quote = None if char == quote else quote
            elif char in "'\"":
                quote = char
            elif char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            j += 1
        if depth:
            out.append(sql[i:])
            return "".join(out)
        argument = sql[match.end(): j - 1]
        out.append(sql[i: match.start()])
        out.append(
            "(SELECT COALESCE(ps.last_value + ps.increment_by, ps.start_value) FROM pg_catalog.pg_sequences ps "
            f"WHERE format('%I.%I', ps.schemaname, ps.sequencename)::regclass = ({argument})::regclass)"
        )
        i = j


def param_values(config, page_params):
    """Cast declared page parameters from the page URL, falling back to their defaults."""
    from flask import current_app, has_app_context
    from Web.page_system.rendering.helpers.param_utils import _cast

    logger = current_app.logger if has_app_context() else None
    supplied = page_params if isinstance(page_params, dict) else {}
    values = {}
    for key, spec in _items(_items(config).get("parameters")).items():
        spec = _items(spec)
        raw = supplied.get(key, spec.get("default", ""))
        values[key] = _cast(key, raw, spec.get("type", "string"), logger)
    return values


def _run_preview(sql, values):
    """Return columns, the first row and the parameters used. The row is None when nothing matched.

    Queries on private tables are described without reading a row, reported by the last value.
    """
    checked = preview_safe_sql(normalize_rule_sql(sql))
    query = f"SELECT * FROM (\n{checked}\n) AS designer_check LIMIT "
    required = set(text(query + "1").compile().params)
    bound = {name: values.get(name) for name in required}
    with db.engine.connect() as conn, conn.begin() as tx:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        conn.exec_driver_sql("SET LOCAL statement_timeout = '2500ms'")
        private = assistant_sql.reads_private_data(conn, query + "1", bound)
        result = conn.execute(text(query + ("0" if private else "1")), bound)
        columns = list(result.keys())
        row = None if private else next((dict(row) for row in result.mappings()), None)
        result.close()
        tx.rollback()
    return columns, row, required, private


def check_select(query, parameters, values=None):
    """Ask PostgreSQL to run a SELECT against one real row. Never returns anything from that row."""
    try:
        sql = normalize_rule_sql(query)
        required = set(text(f"SELECT * FROM ({sql}) AS q").compile().params)
        missing = required - set(parameters)
        if missing:
            return {"error": "Undeclared parameters", "missing": sorted(missing)}
        columns, row, required, private = _run_preview(sql, values or {})
        found = {"rowFound": row is not None}
        if private:
            found = {"note": "Columns are valid. Rows were not read because the query uses private tables."}
        return {"columns": columns, "parameters": sorted(required), **found}
    except ValueError as exc:
        return {"error": str(exc)[:240]}
    except SQLAlchemyError as exc:
        return assistant_sql.describe_error(exc)


def preview_form(config, values):
    """Load the form as the page would and report which fields stay empty, never what they hold."""
    fields = [f for f in _items(config).get("form_structure") or [] if isinstance(f, dict)]
    expected = {f["name"]: f["autoPopulateColumn"] for f in fields if f.get("name") and f.get("autoPopulateColumn")}
    sql = config.get("load_sql")
    if not sql:
        return {"issues": [f"{name}: autoPopulateColumn '{col}' but there is no load_sql" for name, col in expected.items()]}
    try:
        columns, row, _, private = _run_preview(sql, values)
    except ValueError as exc:
        return {"error": str(exc)[:240], "issues": ["load_sql: " + str(exc)[:240]]}
    except SQLAlchemyError as exc:
        error = assistant_sql.describe_error(exc)
        return {**error, "issues": ["load_sql failed: " + error["error"]]}
    issues = []
    states = {}
    lowered = {c.lower(): c for c in columns}
    for name, column in expected.items():
        states[name] = "not checked" if private else "filled" if row and row.get(column) is not None else "empty"
        if column not in columns:
            hint = ""
            if column.lower() in lowered:
                hint = f' (PostgreSQL lower-cases unquoted aliases: alias it as "{column}")'
            issues.append(f"{name}: autoPopulateColumn '{column}' is not a load_sql column{hint}")
        elif private:
            continue
        elif row is None:
            issues.append(f"{name}: load_sql returned no row for the current parameters ({', '.join(values) or 'none'})")
        elif row[column] is None:
            issues.append(f"{name}: load_sql column '{column}' is null")
    return {
        "parameters": {k: "supplied" if v not in (None, "") else "empty" for k, v in values.items()},
        "columns": columns,
        "fields": states,
        "issues": issues,
    }


def _resolve(spec, schema, depth=0):
    schema = _items(schema)
    if "$ref" in schema and depth < 8:
        group, name = schema["$ref"].split("/")[-2:]
        return _resolve(spec, _items(spec.get("components", {}).get(group, {})).get(name), depth + 1)
    if "allOf" in schema and depth < 8:
        merged = {"properties": {}, "required": []}
        for part in schema["allOf"]:
            part = _resolve(spec, part, depth + 1)
            merged["properties"].update(_items(part.get("properties")))
            merged["required"] += list(part.get("required") or [])
            if part.get("additionalProperties") is False:
                merged["additionalProperties"] = False
        return merged
    return schema


def _template(url):
    return re.sub(r"\{[^}]+\}", "{}", url.split("?")[0].rstrip("/"))


def _request_controls(config):
    table = _items(_items(config.get("elements")).get("table"))
    controls = [*(config.get("form_structure") or []), *_items(table.get("buttons")).values()]
    for control in controls:
        action = _items(_items(control).get("action"))
        request = _items(action.get("request"))
        if action.get("type") == "request" and request.get("url"):
            yield control.get("name") or control.get("id") or control.get("button_label"), request


def check_actions(config, spec):
    """Compare each request action with the API it calls."""
    config = _items(config)
    fields = {f.get("name") for f in config.get("form_structure") or [] if isinstance(f, dict)}
    columns = set(_items(_items(_items(config.get("elements")).get("table")).get("columns")))
    paths = {(_template(path), method.upper()): op for path, methods in _items(_items(spec).get("paths")).items()
             for method, op in _items(methods).items() if isinstance(op, dict)}
    report = {}
    for name, request in _request_controls(config):
        issues = []
        url, method = str(request["url"]), str(request.get("method") or "GET").upper()
        json_map, path_map = _items(request.get("json_mapping")), _items(request.get("path_mapping"))
        for group, mapping in (("json_mapping", json_map), ("path_mapping", path_map)):
            for key, source in mapping.items():
                source = _items(source)
                kind, value = source.get("type"), source.get("value")
                if kind == "form_field" and fields and value not in fields:
                    issues.append(f"{group}.{key} uses unknown form field '{value}'")
                if kind == "table_column" and columns and value not in columns:
                    issues.append(f"{group}.{key} uses unknown table column '{value}'")
        for placeholder in re.findall(r"\{([^}]+)\}", url):
            if placeholder not in path_map:
                issues.append(f"URL placeholder {{{placeholder}}} has no path_mapping")
        op = paths.get((_template(url), method))
        if op is None:
            issues.append(f"No API operation matches {method} {url}")
        else:
            body = _resolve(spec, _items(_items(_items(op.get("requestBody")).get("content")).get("application/json")).get("schema"))
            properties = _items(body.get("properties"))
            writable = {k for k, v in properties.items() if not _items(v).get("readOnly")}
            missing = sorted(set(body.get("required") or []) - set(json_map))
            if missing:
                issues.append("json_mapping is missing required API fields: " + ", ".join(missing))
            if properties:
                unknown = sorted(set(json_map) - writable)
                if unknown:
                    issues.append(
                        "json_mapping sends fields the API does not accept: " + ", ".join(unknown)
                        + ". Accepted: " + ", ".join(sorted(writable))
                    )
        report[f"{name} · {method} {url}"] = issues
    return report


def action_issues(report):
    return [f"{action}: {issue}" for action, issues in report.items() for issue in issues]


def search_page_json(pages, query):
    """Find live pages whose configuration contains the text, e.g. nextval, sequence_registry or an API path."""
    needle = query.strip().lower()
    if len(needle) < 3:
        return "Search for at least three characters."
    found = {}
    for name, (title, kind, _, data) in pages.items():
        raw = json.dumps(data, separators=(",", ":"))
        lowered = raw.lower()
        hits, start = [], 0
        while len(hits) < 3:
            index = lowered.find(needle, start)
            if index < 0:
                break
            snippet = raw[max(0, index - 160): index + len(needle) + 160]
            hits.append("[redacted]" if CREDENTIAL.search(snippet) else snippet)
            start = index + len(needle)
        if hits:
            found[name] = {"title": title, "type": kind, "matches": hits}
            if len(found) >= 12 or _size(found) > max(8000, budget() // 20):
                break
    return found or "No live page contains that text."


def inbound_parameters(pages, current):
    """Parameters other live pages pass when they link to this page."""
    names = set()
    for name, (_, _, _, data) in pages.items():
        if name == current:
            continue
        for target, params, _ in _links(data):
            if str(target).lstrip("/") == current and isinstance(params, dict):
                names.update(params)
    return names


def available_tools(context, body, pages):
    from flask import current_app, has_app_context

    tools = {}
    config = _items(context.get("config"))
    page_params = body.get("pageParams") if isinstance(body.get("pageParams"), dict) else {}
    get_spec = current_app.extensions.get("designer_openapi") if has_app_context() else None
    if body.get("includeDatabase") is True and ("config" in context or body.get("includeSql") is True):
        parameters=_items(config.get("parameters",context.get("parameters")))
        tools["search_schema"]=("Table name or keywords. Returns closest real wms and engine tables/views with columns and types.",search_schema)
        tools["read_models"]=("Model class, table name or column keyword. Returns the SQLAlchemy definitions from Web/models.py: columns, keys, relationships and comments.",read_models)
        tools["list_sequences"]=("Keyword or 'all'. Returns numbering sequences from engine.sequence_registry (code, prefix, padding) and the load_sql pattern that takes the next number.",list_sequences)
        tools["search_lookups"]=("Lookup code or keywords. Returns closest active lookup_source codes.",search_lookups)
        tools["check_sql"]=("Proposed SELECT with declared :parameters. Runs it read-only against one real row using the page's parameters; returns result columns or the PostgreSQL error.",lambda q:check_select(q,parameters,param_values(config,page_params)))
        if "config" in context and context.get("type") == "form":

            def preview_page(query):
                overrides = {}
                if query.strip() not in ("", "{}", "current"):
                    try:
                        overrides = json.loads(query)
                    except ValueError:
                        return "Pass a JSON object of parameter values, or 'current'."
                return preview_form(config, param_values(config, {**page_params, **_items(overrides)}))

            tools["preview_page"]=("'current' or a JSON object of parameter values. Loads the current form config as the page would and reports whether each field is filled or empty. Values are never shown.",preview_page)
    if pages is not None:

        def search_pages(query):
            result = {"prompt": query, "type": context["type"]}
            add_context(result, pages, context["currentPage"], context["config"])
            return result["library"]

        def inspect_page(name):
            if name not in pages:
                return "Unknown published page. Search first."
            title, kind, params, data = pages[name]
            result = {"title": title, "type": kind, "parameters": params, "layout": _layout(data)}
            if CREDENTIAL.search(json.dumps(data)):
                result["note"] = "Full config withheld because it may contain credentials."
            else:
                result["config"] = data
            return result

        tools["search_pages"] = ("keywords or exact page name", search_pages)
        tools["inspect_page"] = ("exact page name. Returns its full config (load_sql, fields, actions, links), parameters and layout.", inspect_page)
        tools["search_page_json"] = ("text to find in live page configs, e.g. nextval, sequence_registry, an API path or a field type. Returns matching pages with snippets.", lambda q: search_page_json(pages, q))
    if body.get("includeApi") is True and get_spec:
        tools["lookup_api"] = (
            "keywords or exact API path for operations and schemas",
            lambda q: api_docs(get_spec(), q, max(7500, budget() // 20)),
        )
        if "config" in context:
            tools["check_actions"] = (
                "'all'. Compares every request button in the current config with its API: unknown form fields, missing required fields, fields the API rejects, unmapped URL placeholders.",
                lambda q: check_actions(config, get_spec()),
            )
    if body.get("includeRenderer") is True or body.get("renderer"):
        lines = renderer_lines(context["type"])
        if lines:

            def search_code(query):
                return dict([(i, line[:220]) for i, line in enumerate(lines, 1) if query.lower() in line.lower()][:16])

            def read_code(query):
                if not query.isdecimal() or len(query) > 6 or not 1 <= int(query) <= len(lines):
                    return "Choose a line from 1 to " + str(len(lines))
                start = int(query)
                result = {}
                for i in range(start, min(start + 60, len(lines) + 1)):
                    if _size(result) + _size(lines[i - 1]) > 7000:
                        break
                    result[i] = lines[i - 1]
                return result

            tools["search_code"] = ("literal text in this page's renderer, returns matching line numbers", search_code)
            tools["read_code"] = (f"starting line number (1-{len(lines)}) for up to 60 lines", read_code)
    return tools


LONG_QUERY_TOOLS = {"check_sql", "preview_page"}
NOTICE = "designer_notice"


def _notice(message):
    """A protocol warning for the model, carried in toolResults like a lookup result."""
    return {"name": NOTICE, "query": "", "result": message}


def _digest(entry):
    """Keep addresses and diagnostic hints so the model can retrieve exact details again."""
    if entry.get("compacted"):
        return entry
    name = entry.get("name")
    data = _items(entry.get("result"))
    if not data:
        return entry
    if name in ("check_sql", "check_actions"):
        return {**entry,"query":str(entry["query"])[:140],"compacted":True}
    if name == "preview_page":
        facts = {"issues": data.get("issues"), "error": data.get("error")}
    elif name in ("search_schema", "read_models"):
        facts={key:list(_items(value))[:20] if isinstance(value, dict) else str(value)[:300] for key,value in list(data.items())[:3]}
    elif name == "list_sequences":
        facts = list(_items(data.get("sequences")))[:20]
    elif name == "lookup_api":
        facts = [key for key in data if not key.startswith("#")][:5]
    elif name == "search_pages":
        facts = list(_items(data.get("pages")))[:10]
    elif name == "search_page_json":
        facts = list(data)[:12]
    elif name == "inspect_page":
        facts = {key: data.get(key) for key in ("type", "parameters")}
        facts["loadedFields"] = _items(data.get("layout")).get("loadedFields", {})
        load_sql = _items(data.get("config")).get("load_sql")
        if load_sql:
            facts["load_sql"] = str(load_sql)[:240]
    else:
        # Prefer validation and declaration lines over surrounding JSX.
        lines = list(data.items())
        hints = [
            pair for pair in lines if re.search(r"throw |function |interface |required|validation", str(pair[1]), re.I)
        ]
        facts = {str(k): str(v).strip()[:130] for k, v in (hints or lines)[:4]}
    if _size(facts) > 900:
        facts = {"keys": list(data)[:8]}
    short = {**entry, "result": facts, "compacted": True}
    return short if _size(short) < _size(entry) else entry


def compact_history(context, history, *, review=False):
    # Compact once lookups approach the model's window, in batches to avoid thrashing near the limit.
    limit = budget()
    used = _size(context) + 3000
    room = min(max(limit - used, HISTORY_FLOOR), window() - used)
    available = max(0, min(limit * 5 // 8, room))
    if not history or (not review and _size(history) <= available):
        return history
    target = min(available, 6000) if review else max(available * 2 // 3, min(available, 8600))
    remaining = target - 2
    kept = []
    for index, entry in enumerate(reversed(history)):
        if review or index >= 2 or _size(entry) + 1 > remaining:
            entry = _digest(entry)
        cost = _size(entry) + 1
        if cost <= remaining:
            kept.append(entry)
            remaining -= cost
    return kept[::-1]


def run_with_tools(context, body, pages, generate):
    """Use the same structured lookup protocol across all supported providers."""
    tools = available_tools(context, body, pages)
    model = body.get("model", "openai")
    # The browser requests one provider turn at a time so Stop prevents further calls.
    history = body.get("lookupResults", [])
    if not isinstance(history, list) or _size(history) > window() or not all(isinstance(x, dict) for x in history):
        raise ValueError("Invalid designer lookup history.")
    history = compact_history(context, history, review=body.get("compactLookups") is True)
    seen = {(str(x.get("name")), str(x.get("query")).casefold()) for x in history if not x.get("compacted")}
    trace = []
    closed_retries = 0
    while True:
        request = dict(context)
        if history:
            request["toolResults"] = history
        if tools and not body.get("finishLookups") and _size(request) < window() - 1000:
            request["tools"] = {name: description for name, (description, _) in tools.items()}
        else:
            request.pop("tools", None)
        answer, used = generate(request, model)
        calls = answer.get("calls")
        if not calls:
            return answer, used, trace
        if "tools" not in request or not isinstance(calls, list):
            # Lookups are closed for this turn. Use any edits; otherwise ask again rather than failing.
            if answer.get("edits") or closed_retries >= 2:
                return {**answer, "calls": [], "edits": answer.get("edits") or [], "summary": str(answer.get("summary") or "No edits returned.")}, used, trace
            closed_retries += 1
            history = list(history) + [_notice("Lookups are closed for this turn. Return calls=[] and your edits now, using the toolResults you already have.")]
            tools = {}
            continue
        history = list(history)
        if answer.get("edits"):
            history.append(_notice(
                "Your previous response mixed edits with lookups. The lookups below ran but the edits were NOT applied. "
                "Return the edits again (with calls=[]) once you have what you need."
            ))
        for call in calls:
            name, query = (_items(call).get(k) for k in ("name", "query"))
            if not isinstance(name, str) or name not in tools:
                history.append(_notice(f"Unknown or disabled lookup {str(name)[:60]!r}. Available: {', '.join(tools)}."))
                continue
            limit = 100000 if name in LONG_QUERY_TOOLS else 4000
            if not isinstance(query, str) or not 1 <= len(query.strip()) <= limit:
                history.append(_notice(f"{name} needs a query of 1-{limit} characters."))
                continue
            query = query.strip()
            if (name, query.casefold()) in seen:
                continue
            seen.add((name, query.casefold()))
            try:
                result = tools[name][1](query)
            except SQLAlchemyError:
                result={"error":"Database metadata unavailable."}
            entry = {"name": name, "query": query, "result": result}
            if _size(result) > max(8500, budget() // 8):
                entry["result"] = "Result too large. Narrow the search."
            history = [
                x for x in history if (x.get("name"), str(x.get("query")).casefold()) != (name, query.casefold())
            ]
            history.append(entry)
            if name=="check_sql":
                trace.append("check_sql · "+str(result.get("error") or "Columns verified")[:120]+" · "+str(len(history)))
            else:
                trace.append(f"{name} · {query[:120]}")
        reduced = compact_history(context, history)
        compacted = reduced != history
        history = reduced
        if body.get("stepLookups"):
            return (
                {
                    "lookupResults": history,
                    "resources": trace,
                    "finishLookups": not trace or not history,
                    "compacted": compacted,
                },
                used,
                trace,
            )
        # Older clients cannot resume a lookup. Finish with the available results.
        tools = {}
