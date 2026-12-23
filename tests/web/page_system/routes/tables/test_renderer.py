import sys
import sqlite3
import unittest
from datetime import datetime
from pathlib import Path

from zoneinfo import ZoneInfo


PROJECT_ROOT = Path(__file__).resolve().parents[5]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from Web.page_system.routes.tables.renderer import TableRenderer
from Web.page_system.routes.configuration.views import _sanitize_state


class TableRendererFilterTest(unittest.TestCase):
    def make_renderer(self):
        yaml_content = {
            "elements": {
                "table": {
                    "sql": "SELECT status, qty, created_at FROM sample_table",
                    "columns": {
                        "status": {"type": "text"},
                        "qty": {"type": "integer"},
                        "created_at": {"type": "timestamp"},
                    },
                }
            }
        }
        return TableRenderer(yaml_content, page_object=None, pageversion=None)

    def filtered_ids(self, filters):
        sql, params = self.make_renderer().apply_filters("SELECT * FROM sample_table", filters)
        with sqlite3.connect(":memory:") as connection:
            connection.create_function("BTRIM", 1, lambda value: value.strip() if value is not None else None)
            connection.execute("CREATE TABLE sample_table (id integer, status text, qty integer, created_at text)")
            connection.executemany("INSERT INTO sample_table VALUES (?, ?, ?, ?)", [
                (1, "OPEN", 5, "2026-03-01 12:00:00"),
                (2, "HELD", 15, "2026-03-02 12:00:00"),
                (3, "CLOSED", 20, "2026-03-03 12:00:00"),
                (4, "OPEN", 25, "2026-03-04 12:00:00"),
                (5, None, 30, "2026-03-05 12:00:00"),
            ])
            # Bind datetimes as ISO strings just as the stored sample dates.
            params = {key: value.isoformat(sep=" ") if isinstance(value, datetime) else value
                      for key, value in params.items()}
            return [row[0] for row in connection.execute(sql, params)]

    def test_a_column_of_words_sorts_by_the_column_it_names(self):
        from types import SimpleNamespace

        renderer = self.make_renderer()
        renderer.columns = {"day_label": {"sort_by": "day"}, "day": {}}
        for sent, used in (("day_label", "day"), ("day", "day"), ("unknown", "unknown")):
            request = SimpleNamespace(args=SimpleNamespace(get=lambda *_args, sent=sent, **_kw: sent))
            self.assertEqual(renderer._sort_column(request), used)

    def test_or_conditions_still_require_other_column_filters(self):
        self.assertEqual(self.filtered_ids({
            "status": {"operator": "or", "conditions": [
                {"type": "is-exactly", "value": "OPEN"},
                {"type": "is-exactly", "value": "HELD"},
            ]},
            "qty": {"type": "more-than", "value": 10},
        }), [2, 4])

    def test_and_conditions_can_bound_a_numeric_range(self):
        self.assertEqual(self.filtered_ids({"qty": {"operator": "and", "conditions": [
            {"type": "more-than", "value": 10},
            {"type": "less-than", "value": 25},
        ]}}), [2, 3])

    def test_multiple_column_groups_do_not_overwrite_bind_parameters(self):
        self.assertEqual(self.filtered_ids({
            "status": {"operator": "or", "conditions": [
                {"type": "is-exactly", "value": "OPEN"},
                {"type": "is-exactly", "value": "CLOSED"},
            ]},
            "qty": {"operator": "and", "conditions": [
                {"type": "more-than", "value": 10},
                {"type": "less-than", "value": 25},
            ]},
        }), [3])

    def test_date_range_or_date_stays_grouped_with_other_columns(self):
        self.assertEqual(self.filtered_ids({
            "created_at": {"operator": "or", "conditions": [
                {"type": "between-dates", "value": {"from": "2026-03-01", "to": "2026-03-02"}},
                {"type": "on-date", "value": "2026-03-04"},
            ]},
            "qty": {"type": "more-than", "value": 10},
        }), [2, 4])

    def test_blank_condition_can_be_combined_with_a_value(self):
        self.assertEqual(self.filtered_ids({"status": {"operator": "or", "conditions": [
            {"type": "is-blank", "value": ""},
            {"type": "is-exactly", "value": "HELD"},
        ]}}), [2, 5])

    def test_condition_values_are_bound_not_interpolated(self):
        value = "OPEN' OR 1=1 --"
        filters = {"status": {"operator": "or", "conditions": [
            {"type": "is-exactly", "value": value},
            {"type": "is-exactly", "value": "HELD"},
        ]}}
        sql, params = self.make_renderer().apply_filters("SELECT * FROM sample_table", filters)
        self.assertNotIn(value, sql)
        self.assertIn(value, params.values())
        self.assertEqual(self.filtered_ids(filters), [2])

    def test_saved_groups_round_trip_with_legacy_conditions(self):
        filters = {
            "status": {"operator": "or", "conditions": [
                {"type": "is-exactly", "value": "OPEN"},
                {"type": "is-exactly", "value": "HELD"},
            ]},
            "qty": {"type": "more-than", "value": 10},
        }
        state = _sanitize_state({"filters": filters}, self.make_renderer().columns)
        self.assertEqual(state["filters"], filters)
        self.assertEqual(self.filtered_ids(state["filters"]), [2, 4])

    def test_rejects_malformed_or_nested_groups_for_queries_and_saving(self):
        condition = {"type": "is-exactly", "value": "OPEN"}
        for group in [
            {"operator": "or", "conditions": []},
            {"operator": "or", "conditions": [condition] * 21},
            {"operator": "or", "conditions": [None]},
            {"operator": "or", "conditions": [{"value": "OPEN"}]},
            {"operator": "or", "conditions": "OPEN"},
            {"operator": "or", "conditions": [{"operator": "and", "conditions": [condition]}]},
            {"operator": "or 1=1 --", "conditions": [condition]},
        ]:
            with self.subTest(group=group):
                with self.assertRaises(ValueError):
                    self.make_renderer().apply_filters("SELECT * FROM sample_table", {"status": group})
                with self.assertRaises(ValueError):
                    _sanitize_state({"filters": {"status": group}}, self.make_renderer().columns)

    def test_rejects_incomplete_group_instead_of_silently_dropping_conditions(self):
        with self.assertRaises(ValueError):
            self.filtered_ids({"status": {"operator": "or", "conditions": [
                {"type": "is-exactly", "value": "OPEN"},
                {"type": "is-exactly", "value": ""},
            ]}})

    def test_ignores_unknown_filter_columns(self):
        renderer = self.make_renderer()

        sql, bind_params = renderer.apply_filters(
            "SELECT * FROM sample_table",
            {"unknown": {"type": "is-like", "value": "OPEN"}},
        )

        self.assertEqual(sql, "SELECT * FROM sample_table")
        self.assertEqual(bind_params, {})

    def test_supports_string_negation_and_blank_operators(self):
        renderer = self.make_renderer()

        sql, bind_params = renderer.apply_filters(
            "SELECT * FROM sample_table",
            {
                "status": {"type": "is-not-like", "value": "OPEN"},
                "qty": {"type": "is-blank", "value": ""},
            },
        )

        self.assertIn('CAST("status" AS TEXT) NOT ILIKE :_f_0_like', sql)
        self.assertIn('NULLIF(BTRIM(CAST("qty" AS TEXT)), \'\') IS NULL', sql)
        self.assertEqual(bind_params["_f_0_like"], "%OPEN%")

    def test_supports_numeric_not_equal_filters(self):
        renderer = self.make_renderer()

        sql, bind_params = renderer.apply_filters(
            "SELECT * FROM sample_table",
            {"qty": {"type": "not-equal-to", "value": 5}},
        )

        self.assertIn('"qty" != :_f_0_num', sql)
        self.assertEqual(bind_params["_f_0_num"], 5)

    def test_supports_negative_date_filters(self):
        renderer = self.make_renderer()

        sql, bind_params = renderer.apply_filters(
            "SELECT * FROM sample_table",
            {"created_at": {"type": "not-on-date", "value": "2026-03-01"}},
        )

        self.assertIn('("created_at" < :_f_0_from OR "created_at" >= :_f_0_to)', sql)
        self.assertEqual(bind_params["_f_0_from"].isoformat(), "2026-03-01T00:00:00")
        self.assertEqual(bind_params["_f_0_to"].isoformat(), "2026-03-02T00:00:00")

    def test_supports_relative_date_filters(self):
        renderer = self.make_renderer()
        now = datetime(2026, 3, 1, 12, 30, tzinfo=ZoneInfo("UTC"))

        sql, bind_params = renderer.apply_filters(
            "SELECT * FROM sample_table",
            {
                "created_at": {
                    "type": "relative-date",
                    "value": {"mode": "this", "amount": 1, "unit": "days", "include_today": True},
                }
            },
            timezone="UTC",
            now=now,
        )

        self.assertIn('"created_at" >= :_f_0_from AND "created_at" < :_f_0_to', sql)
        self.assertEqual(bind_params["_f_0_from"].isoformat(), "2026-03-01T00:00:00")
        self.assertEqual(bind_params["_f_0_to"].isoformat(), "2026-03-02T00:00:00")

    def test_supports_relative_time_filters(self):
        renderer = self.make_renderer()
        now = datetime(2026, 3, 1, 12, 30, tzinfo=ZoneInfo("UTC"))

        sql, bind_params = renderer.apply_filters(
            "SELECT * FROM sample_table",
            {
                "created_at": {
                    "type": "relative-time",
                    "value": {"mode": "next", "amount": 60, "unit": "minutes"},
                }
            },
            timezone="UTC",
            now=now,
        )

        self.assertIn('"created_at" >= :_f_0_from AND "created_at" < :_f_0_to', sql)
        self.assertEqual(bind_params["_f_0_from"].isoformat(), "2026-03-01T12:30:00")
        self.assertEqual(bind_params["_f_0_to"].isoformat(), "2026-03-01T13:30:00")


if __name__ == "__main__":
    unittest.main()
