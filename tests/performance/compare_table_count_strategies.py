"""Read-only Orders renderer POC: two queries vs window count vs materialized CTE.

Calls the real renderer for the baseline, without starting or modifying the app.
All strategies use the unchanged live SQL, filters, and serialization. The Orders
default ordering is explicitly checked: this is not a generic SQL rewriter.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from flask import Flask, request
from sqlalchemy import create_engine, text

from tests.performance.seed_orders import connect
from Web.page_system.routes.tables import renderer as renderer_module


SOURCE_ORDER = """CASE WHEN UPPER(COALESCE(o.status, 'NEW')) IN ('SHIPPED', 'CANCELLED') THEN 1 ELSE 0 END,
o.ship_by_date ASC NULLS LAST,
CASE UPPER(COALESCE(o.status, 'NEW'))
WHEN 'PICKING' THEN 1 WHEN 'PACKING' THEN 2 WHEN 'RELEASED' THEN 3
WHEN 'ALLOCATING' THEN 4 WHEN 'ALLOCATED' THEN 5 WHEN 'NEW' THEN 6
WHEN 'PICKED' THEN 7 WHEN 'SHIPPED' THEN 8 WHEN 'CANCELLED' THEN 9 ELSE 10 END,
o.creation_date ASC, o.id ASC"""
RESULT_ORDER = SOURCE_ORDER.replace("o.id", "order_id").replace("o.", "")
STRATEGIES = ("existing_renderer", "window_count", "materialized_cte")


class CountedConnection:
    def __init__(self, connection):
        self.connection = connection
        self.statements = 0

    def execute(self, statement, parameters=None):
        self.statements += 1
        return self.connection.execute(statement, parameters or {})


def quoted(name):
    return '"' + name.replace('"', '""') + '"'


def prepared_query(renderer):
    """Use the renderer's actual parameter and filter compilers."""
    sql = renderer.table_json["sql"].strip().rstrip(";")
    parameters = renderer.extract_parameters(request)
    if parameters.get("filters"):
        sql, binds = renderer.apply_filters(sql, parameters["filters"], timezone="UTC")
        parameters.update(binds)
    order = RESULT_ORDER
    index = request.args.get("order[0][column]", type=int)
    columns = list(renderer.columns)
    if index is not None and 0 <= index < len(columns):
        direction = request.args.get("order[0][dir]", "asc").lower()
        direction = direction if direction in ("asc", "desc") else "asc"
        order = f"{quoted(columns[index])} {direction}"
        sql = f"SELECT * FROM ({sql}) AS ordered_query ORDER BY {order}"
    parameters.update(
        _start=request.args.get("start", 0, type=int),
        _length=request.args.get("length", 20, type=int),
    )
    return sql, parameters, order


def candidate(renderer, connection, strategy, headers):
    sql, parameters, order = prepared_query(renderer)
    if strategy == "window_count":
        result = connection.execute(text(f"""
            SELECT q.*, COUNT(*) OVER () AS __poc_total
            FROM ({sql}) AS q
            ORDER BY {order} OFFSET :_start LIMIT :_length
        """), parameters)
        values = result.fetchall()
        if values:
            total = values[0][-1]
            rows = [tuple(row[:-1]) for row in values]
        else:
            # An out-of-range page has no row carrying the window count.
            # Include the correct fallback and its cost in the measurement.
            total = connection.execute(
                text(f"SELECT COUNT(*) FROM ({sql}) AS count_query"), parameters
            ).scalar_one()
            rows = []
    elif strategy == "materialized_cte":
        projection = ", ".join(f"p.{quoted(name)}" for name in headers)
        result = connection.execute(text(f"""
            WITH __poc_results AS MATERIALIZED ({sql})
            SELECT totals.__poc_total, p.__poc_present, {projection}
            FROM (SELECT COUNT(*) AS __poc_total FROM __poc_results) AS totals
            LEFT JOIN LATERAL (
                SELECT TRUE AS __poc_present, r.* FROM __poc_results AS r
                ORDER BY {order} OFFSET :_start LIMIT :_length
            ) AS p ON TRUE
            ORDER BY {order}
        """), parameters)
        values = result.fetchall()
        total = values[0][0]
        rows = [tuple(row[2:]) for row in values if row[1]]
    else:
        raise ValueError(strategy)
    data = [dict(zip(headers, row)) for row in rows]
    # Match the live renderer's date/Decimal serialization and response shape.
    data = json.loads(json.dumps(data, default=renderer.custom_serializer))
    return {"draw": 1, "recordsTotal": total, "recordsFiltered": total, "data": data}


def summary(samples):
    output = {}
    scenarios = sorted({sample["scenario"] for sample in samples if not sample["warmup"]})
    for scenario in scenarios:
        output[scenario] = {}
        for strategy in STRATEGIES:
            group = [s for s in samples if not s["warmup"]
                     and s["scenario"] == scenario and s["strategy"] == strategy]
            if not group:
                continue
            values = [s["elapsed_ms"] for s in group]
            output[scenario][strategy] = {
                "runs": len(group), "median_ms": round(statistics.median(values), 3),
                "min_ms": min(values), "max_ms": max(values),
                "statement_counts": sorted({s["statements"] for s in group}),
            }
        baseline = output[scenario].get("existing_renderer", {}).get("median_ms")
        if baseline:
            for record in output[scenario].values():
                record["saving_percent"] = round(100 * (1 - record["median_ms"] / baseline), 2)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=Path,
                        default=ROOT / "output/performance-analysis/count-strategies.json")
    args = parser.parse_args()
    if not 1 <= args.repeats <= 10:
        parser.error("--repeats must be between 1 and 10")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    report = {"started_at": datetime.now(timezone.utc).isoformat(), "samples": [],
              "complete": False, "scope": "local renderer + SQL + serialization; excludes HTTP/browser",
              "isolation": "one read-only repeatable-read snapshot; sequential, not a concurrency test"}

    def save():
        report["summary"] = summary(report["samples"])
        args.output.write_text(json.dumps(report, indent=2) + "\n")

    engine = create_engine("postgresql+psycopg2://", creator=connect)
    app = Flask("table-count-poc")
    try:
        with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
            with connection.begin():
                connection.execute(text("SET TRANSACTION READ ONLY"))
                connection.execute(text("SET LOCAL application_name = 'warehouse_table_count_poc'"))
                connection.execute(text("SET LOCAL search_path = public, wms, engine"))
                connection.execute(text("SET LOCAL statement_timeout = '60s'"))
                row = connection.execute(text("""
                    SELECT pv.id, pv.version, pv.data FROM engine.pages p
                    JOIN engine.page_versions pv ON pv.page_id = p.id
                    WHERE p.name = 'order_headers' AND pv.live_version IS TRUE
                """)).one()
                config = row.data if isinstance(row.data, dict) else json.loads(row.data)
                sql = config["elements"]["table"]["sql"].strip().rstrip(";")
                normalize = lambda value: " ".join(value.lower().split())
                if not normalize(sql).endswith(normalize("ORDER BY " + SOURCE_ORDER)):
                    raise ValueError("Live Orders default ordering changed; review POC order mapping first")
                if config.get("parameters"):
                    raise ValueError("This POC expects the unparameterized Orders page")
                renderer = renderer_module.TableRenderer(config, None, None)
                headers = list(connection.execute(text(f"SELECT * FROM ({sql}) q LIMIT 0")).keys())
                if any(name.startswith("__poc_") for name in headers):
                    raise ValueError("Reserved POC column name collision")
                report.update(page_version_id=row.id, page_version=row.version,
                              sql_sha256=hashlib.sha256(sql.encode()).hexdigest(),
                              live_sql=sql, explicit_result_order=RESULT_ORDER,
                              database_version=connection.execute(text("SHOW server_version")).scalar_one(),
                              work_mem=connection.execute(text("SHOW work_mem")).scalar_one())
                order_id = connection.execute(text("SELECT id FROM orders ORDER BY id LIMIT 1")).scalar_one()
                common = {"start": 0, "length": 20, "draw": 1, "timezone": "UTC"}
                def filtered(column, operator, value, **extra):
                    return {**common, "filters": json.dumps({column: {"type": operator, "value": value}}), **extra}
                scenarios = {
                    "first_page": common,
                    "deep_page_100000": {**common, "start": 100000},
                    "sort_order_id_desc": {**common, "order[0][column]": list(renderer.columns).index("order_id"),
                                           "order[0][dir]": "desc"},
                    "filter_status_new": filtered("status", "is-exactly", "NEW"),
                    "filter_total_lines": filtered("number_of_orderlines", "more-than", 3),
                    "empty_filter": filtered("number_of_orderlines", "less-than", 0),
                    "past_end_existing_order": filtered("order_id", "is-exactly", order_id, start=1),
                }
                report["scenario_parameters"] = scenarios
                counted = CountedConnection(connection)
                expected = {}

                def run(scenario, strategy, round_number, warmup=False):
                    counted.statements = 0
                    with app.test_request_context("/", query_string=scenarios[scenario]):
                        with patch.object(renderer_module, "db", SimpleNamespace(session=counted)):
                            start = time.perf_counter()
                            payload = (renderer.handle_json(request) if strategy == "existing_renderer"
                                       else candidate(renderer, counted, strategy, headers))
                            elapsed = (time.perf_counter() - start) * 1000
                    if scenario not in expected:
                        if strategy != "existing_renderer":
                            raise AssertionError("Baseline must establish expected output first")
                        expected[scenario] = payload
                    if payload != expected[scenario]:
                        raise AssertionError(f"Count, row order, values, or serialization mismatch: {scenario}/{strategy}")
                    sample = {"scenario": scenario, "strategy": strategy, "round": round_number,
                              "warmup": warmup, "elapsed_ms": round(elapsed, 3),
                              "statements": counted.statements, "total": payload["recordsTotal"],
                              "returned_rows": len(payload["data"]), "matches_baseline": True}
                    report["samples"].append(sample)
                    save()
                    print(json.dumps(sample), flush=True)

                # Untimed-for-summary first-page runs warm every strategy. Other
                # scenarios rotate method order once their baseline is established.
                for strategy in STRATEGIES:
                    run("first_page", strategy, -1, warmup=True)
                for round_number in range(args.repeats):
                    for scenario in scenarios:
                        shift = round_number % len(STRATEGIES)
                        methods = STRATEGIES[shift:] + STRATEGIES[:shift]
                        if scenario not in expected:
                            methods = STRATEGIES
                        for strategy in methods:
                            run(scenario, strategy, round_number)
                report["complete"] = True
                report["finished_at"] = datetime.now(timezone.utc).isoformat()
                save()
    except Exception as exc:
        report["error"] = str(exc)
        save()
        raise
    finally:
        engine.dispose()
    print(json.dumps(report["summary"], indent=2), flush=True)


if __name__ == "__main__":
    main()
