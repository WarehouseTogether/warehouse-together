"""Profile the live Orders table SQL using the renderer's query wrappers."""

from __future__ import annotations

import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tests.performance.seed_orders import connect


def plan_hotspots(plan):
    nodes = []

    def visit(node):
        loops = node.get("Actual Loops", 0)
        total_ms = node.get("Actual Total Time", 0) * loops
        nodes.append(
            {
                "node": node["Node Type"],
                "relation": node.get("Relation Name"),
                "index": node.get("Index Name"),
                "rows": node.get("Actual Rows"),
                "loops": loops,
                "total_ms_across_loops": round(total_ms, 3),
                "sort_method": node.get("Sort Method"),
                "sort_space_kb": node.get("Sort Space Used"),
                "sort_space_type": node.get("Sort Space Type"),
            }
        )
        for child in node.get("Plans", []):
            visit(child)

    visit(plan)
    return sorted(nodes, key=lambda node: node["total_ms_across_loops"], reverse=True)[:6]


def plan_summary(cursor, sql):
    cursor.execute(f"EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) {sql}")
    document = cursor.fetchone()[0][0]
    plan = document["Plan"]
    return {
        "planning_ms": round(document["Planning Time"], 3),
        "execution_ms": round(document["Execution Time"], 3),
        "root_node": plan["Node Type"],
        "actual_rows": plan.get("Actual Rows"),
        "shared_hit_blocks": plan.get("Shared Hit Blocks", 0),
        "shared_read_blocks": plan.get("Shared Read Blocks", 0),
        "temp_read_blocks": plan.get("Temp Read Blocks", 0),
        "temp_written_blocks": plan.get("Temp Written Blocks", 0),
        "hotspots": plan_hotspots(plan),
    }


def main():
    with connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT pv.data
                FROM engine.pages p
                JOIN engine.page_versions pv ON pv.page_id = p.id
                WHERE p.name = 'order_headers'
                  AND pv.live_version IS TRUE
                """
            )
            row = cursor.fetchone()
            if row is None:
                raise SystemExit("The live order_headers page was not found")
            config = row[0]
            base_sql = config["elements"]["table"]["sql"].strip().rstrip(";")
            sorted_sql = (
                f'SELECT * FROM ({base_sql}) AS ordered_query '
                'ORDER BY "order_id" DESC'
            )
            scenarios = {
                "count": f"SELECT COUNT(*) FROM ({base_sql}) AS count_query",
                "first_page": f"SELECT * FROM ({base_sql}) AS paginated_query OFFSET 0 LIMIT 20",
                "deep_page": f"SELECT * FROM ({base_sql}) AS paginated_query OFFSET 100000 LIMIT 20",
                "sort_count": f"SELECT COUNT(*) FROM ({sorted_sql}) AS count_query",
                "sort_first_page": f"SELECT * FROM ({sorted_sql}) AS paginated_query OFFSET 0 LIMIT 20",
            }
            report = {name: plan_summary(cursor, sql) for name, sql in scenarios.items()}
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
