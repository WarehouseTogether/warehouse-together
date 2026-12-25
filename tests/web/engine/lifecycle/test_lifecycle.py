"""Tests for the lifecycle service.

The pure-Python rule evaluation and config validation paths are exercised
without a live database. Recompute behaviour is tested with a small in-memory
fake session that stands in for ``db.session``, mirroring the pattern used in
``engine.tasks.test_service``.
"""

from __future__ import annotations

import copy
import json
import sys
import unittest
import unittest.mock
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional


WEB_ROOT = Path(__file__).resolve().parents[4] / "Web"
if str(WEB_ROOT) not in sys.path:
    sys.path.insert(0, str(WEB_ROOT))


from Web.engine.lifecycle import (  # noqa: E402  (sys.path setup above)
    DEFAULT_LIFECYCLE_CONFIG,
)
from Web.engine.lifecycle.config import (  # noqa: E402
    LifecycleConfigError,
    validate_lifecycle_config,
)
from Web.engine.lifecycle.service import (  # noqa: E402
    _is_terminal,
    _resolve_status_from_rules,
)


class ResolveStatusFromRulesTests(unittest.TestCase):
    """The rule evaluator is the heart of the lifecycle service - it must be
    deterministic, last-match-wins, and treat empty ``when`` as always
    matching so users can write a safe fall-through default rule."""

    def test_returns_fallback_when_no_rule_matches(self):
        rules = [{"status": "X", "when": {"a": True}}]
        signals = {"a": False}
        self.assertEqual(_resolve_status_from_rules(rules, signals, fallback="OLD"), "OLD")

    def test_empty_when_always_matches(self):
        rules = [{"status": "BASE", "when": {}}]
        self.assertEqual(_resolve_status_from_rules(rules, {}, fallback=None), "BASE")

    def test_last_matching_rule_wins(self):
        rules = [
            {"status": "CREATED", "when": {}},
            {"status": "ALLOCATING", "when": {"queued": True}},
            {"status": "READY", "when": {"allocated": True}},
        ]
        signals = {"queued": True, "allocated": True}
        self.assertEqual(
            _resolve_status_from_rules(rules, signals, fallback=None),
            "READY",
        )

    def test_unknown_signal_treated_as_false(self):
        # Unknown signals must not raise - they evaluate as falsey so the rule
        # simply does not match. This keeps a misnamed signal from breaking
        # all recomputes.
        rules = [
            {"status": "DEFAULT", "when": {}},
            {"status": "WANTED", "when": {"never_present": True}},
        ]
        self.assertEqual(
            _resolve_status_from_rules(rules, {}, fallback=None),
            "DEFAULT",
        )

    def test_status_is_uppercased(self):
        rules = [{"status": "  packing  ", "when": {}}]
        self.assertEqual(
            _resolve_status_from_rules(rules, {}, fallback=None),
            "PACKING",
        )


class IsTerminalTests(unittest.TestCase):
    def test_terminal_match_is_case_insensitive(self):
        self.assertTrue(_is_terminal("complete", ["COMPLETE", "CANCELLED"]))
        self.assertTrue(_is_terminal("CANCELLED", ["complete", "cancelled"]))

    def test_non_terminal(self):
        self.assertFalse(_is_terminal("RELEASED", ["COMPLETE", "CANCELLED"]))

    def test_blank_or_none(self):
        self.assertFalse(_is_terminal(None, ["COMPLETE"]))
        self.assertFalse(_is_terminal("", ["COMPLETE"]))


class PickedQuantitySignalTests(unittest.TestCase):
    def test_short_actuals_and_completed_repicks_both_count_as_picked(self):
        from Web.engine.lifecycle import signals as lifecycle_signals

        class CaptureQuery:
            def __init__(self, scalar_value):
                self.filters = []
                self.scalar_value = scalar_value

            def join(self, *_args, **_kwargs):
                return self

            def outerjoin(self, *_args, **_kwargs):
                return self

            def filter(self, *expressions):
                self.filters.extend(expressions)
                return self

            def scalar(self):
                return self.scalar_value

        class CaptureSession:
            def __init__(self):
                self.query_results = []

            def query(self, *_args, **_kwargs):
                query_result = CaptureQuery(7 if not self.query_results else 0)
                self.query_results.append(query_result)
                return query_result

        session = CaptureSession()
        with unittest.mock.patch.object(lifecycle_signals.db, "session", session):
            picked_quantity = lifecycle_signals._picked_quantity_total(["OL-1"])

        status_filter = next(
            expression
            for expression in session.query_results[0].filters
            if getattr(getattr(expression, "left", None), "name", None) == "status"
        )
        self.assertEqual(set(status_filter.right.value), {"COMPLETE", "SHORT"})
        self.assertEqual(picked_quantity, 7)

    def test_zero_target_requires_terminal_pick_work(self):
        from Web.engine.lifecycle import signals as lifecycle_signals

        class RowsQuery:
            def __init__(self, rows):
                self.rows = rows

            def join(self, *_args, **_kwargs):
                return self

            def outerjoin(self, *_args, **_kwargs):
                return self

            def filter(self, *_args, **_kwargs):
                return self

            def group_by(self, *_args, **_kwargs):
                return self

            def all(self):
                return self.rows

        class RowsSession:
            def __init__(self, results):
                self.results = iter(results)

            def query(self, *_args, **_kwargs):
                return RowsQuery(next(self.results))

        with unittest.mock.patch.object(
            lifecycle_signals.db,
            "session",
            RowsSession([[('OL-1', 0)], []]),
        ):
            worked = lifecycle_signals._picked_line_summary(
                ["OL-1"],
                {"OL-1": 0},
            )
        self.assertEqual(worked["lines_fully_picked"], 1)

        with unittest.mock.patch.object(
            lifecycle_signals.db,
            "session",
            RowsSession([[], []]),
        ):
            untouched = lifecycle_signals._picked_line_summary(
                ["OL-1"],
                {"OL-1": 0},
            )
        self.assertEqual(untouched["lines_fully_picked"], 0)


class ValidateLifecycleConfigTests(unittest.TestCase):
    def test_default_config_round_trips(self):
        normalized = validate_lifecycle_config(copy.deepcopy(DEFAULT_LIFECYCLE_CONFIG))
        self.assertIn("wave", normalized)
        self.assertIn("order", normalized)
        wave_statuses = [rule["status"] for rule in normalized["wave"]["rules"]]
        # Defaults explicitly cover the post-RELEASED states the user asked
        # about, so guard against accidental regressions.
        for required in ("CREATED", "RELEASED", "PICKING", "PICKED", "PACKING", "SHIPPED", "COMPLETE"):
            self.assertIn(required, wave_statuses)
        for required in ("ALLOCATED", "CLUSTERING", "CLUSTERED", "READY"):
            self.assertIn(required, wave_statuses)
        self.assertIn("COMPLETE_WITH_SHORTS", wave_statuses)

        order_statuses = [rule["status"] for rule in normalized["order"]["rules"]]
        for required in ("PICKED_WITH_SHORTS", "SHIPPED_WITH_SHORTS", "SHORTED"):
            self.assertIn(required, order_statuses)

    def test_deployment_manifest_seeds_the_code_default(self):
        manifest_path = WEB_ROOT.parent / "deployment" / "engine_setup" / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        lifecycle_row = next(
            row
            for row in manifest["global_settings"]
            if row["key"] == "lifecycle_config"
        )

        self.assertEqual(
            validate_lifecycle_config(json.loads(lifecycle_row["value"])),
            validate_lifecycle_config(copy.deepcopy(DEFAULT_LIFECYCLE_CONFIG)),
        )

    def test_default_order_rules_resolve_full_accepted_short(self):
        signals = {
            "all_orderlines_picked": True,
            "all_fulfilment_zero": True,
            "any_fulfilment_shortfall": True,
            "all_orderlines_shipped": True,
            "any_orderline_shipped": False,
        }

        self.assertEqual(
            _resolve_status_from_rules(
                DEFAULT_LIFECYCLE_CONFIG["order"]["rules"],
                signals,
                fallback="PICKING",
            ),
            "SHORTED",
        )

    def test_default_order_rules_report_shipped_partial_short(self):
        signals = {
            "all_orderlines_picked": True,
            "all_fulfilment_zero": False,
            "any_fulfilment_shortfall": True,
            "all_orderlines_shipped": True,
            "any_orderline_shipped": True,
        }

        self.assertEqual(
            _resolve_status_from_rules(
                DEFAULT_LIFECYCLE_CONFIG["order"]["rules"],
                signals,
                fallback="PACKING",
            ),
            "SHIPPED_WITH_SHORTS",
        )

    def test_default_wave_rules_cover_clustering_progression(self):
        rules = DEFAULT_LIFECYCLE_CONFIG["wave"]["rules"]

        base_signals = {
            "any_orderline_in_queue": False,
            "all_orderlines_allocated": True,
            "clustering_requested": False,
            "any_pick_task_exists": False,
            "all_orderlines_have_pick_task": False,
            "released": False,
        }
        self.assertEqual(
            _resolve_status_from_rules(rules, base_signals, fallback=None),
            "ALLOCATED",
        )

        clustering_signals = dict(base_signals, clustering_requested=True)
        self.assertEqual(
            _resolve_status_from_rules(rules, clustering_signals, fallback=None),
            "CLUSTERING",
        )

        clustered_signals = dict(base_signals, any_pick_task_exists=True)
        self.assertEqual(
            _resolve_status_from_rules(rules, clustered_signals, fallback=None),
            "CLUSTERED",
        )

        ready_signals = dict(
            clustered_signals,
            all_orderlines_have_pick_task=True,
        )
        self.assertEqual(
            _resolve_status_from_rules(rules, ready_signals, fallback=None),
            "READY",
        )

    def test_rejects_unknown_signal(self):
        bad = copy.deepcopy(DEFAULT_LIFECYCLE_CONFIG)
        bad["wave"]["rules"][0]["when"] = {"this_signal_does_not_exist": True}
        with self.assertRaises(LifecycleConfigError):
            validate_lifecycle_config(bad)

    def test_rejects_non_boolean_signal_value(self):
        bad = copy.deepcopy(DEFAULT_LIFECYCLE_CONFIG)
        bad["order"]["rules"][1]["when"]["any_orderline_in_queue"] = "yes"
        with self.assertRaises(LifecycleConfigError):
            validate_lifecycle_config(bad)

    def test_rejects_empty_rules(self):
        bad = {"wave": {"rules": []}, "order": {"rules": []}}
        with self.assertRaises(LifecycleConfigError):
            validate_lifecycle_config(bad)

    def test_normalises_status_casing_and_terminal(self):
        cfg = {
            "wave": {
                "terminal_statuses": ["complete"],
                "rules": [{"status": " created ", "when": {}}],
            },
            "order": {
                "terminal_statuses": [],
                "rules": [{"status": "new", "when": {}}],
            },
        }
        normalized = validate_lifecycle_config(cfg)
        self.assertEqual(normalized["wave"]["rules"][0]["status"], "CREATED")
        self.assertEqual(normalized["wave"]["terminal_statuses"], ["COMPLETE"])
        self.assertEqual(normalized["order"]["rules"][0]["status"], "NEW")


# ---------------------------------------------------------------------------
# Recompute behaviour with a fake session
# ---------------------------------------------------------------------------


class _FakeQuery:
    def __init__(self, result):
        self._result = result

    def filter(self, *args, **kwargs):
        return self

    def with_for_update(self):
        return self

    def populate_existing(self):
        return self

    def first(self):
        return self._result

    def all(self):
        return self._result if isinstance(self._result, list) else []


class _FakeSession:
    """Minimal session that returns a single Wave row by id and otherwise
    stays out of the way. This is enough to exercise terminal-status
    stickiness and the "no signals, fallback to fallback status" path."""

    def __init__(self, wave):
        self._wave = wave

    def query(self, model):
        return _FakeQuery(self._wave)


class _FakeWave:
    def __init__(self, *, status="RELEASED", released_at=None, cancelled_at=None, clustering_requested_at=None):
        self.id = 1
        self.status = status
        self.released_at = released_at
        self.cancelled_at = cancelled_at
        self.clustering_requested_at = clustering_requested_at
        self.auto_cluster = False
        self.auto_release = False


class RecomputeWaveStatusBehaviourTests(unittest.TestCase):
    def test_terminal_status_is_sticky(self):
        from Web.engine.lifecycle import service as lifecycle_service

        wave = _FakeWave(status="COMPLETE")
        config = {
            "wave": {
                "terminal_statuses": ["COMPLETE", "CANCELLED"],
                "rules": [{"status": "RELEASED", "when": {}}],
            },
            "order": {
                "terminal_statuses": [],
                "rules": [{"status": "NEW", "when": {}}],
            },
        }

        with unittest.mock.patch.object(
            lifecycle_service, "db",
            type("_DB", (), {"session": _FakeSession(wave)})(),
        ), unittest.mock.patch.object(
            lifecycle_service, "compute_wave_signals", return_value={"released": True}
        ):
            new_status = lifecycle_service.recompute_wave_status(1, config=config)

        self.assertEqual(new_status, "COMPLETE")
        self.assertEqual(wave.status, "COMPLETE")

    def test_status_changes_when_rules_promote(self):
        from Web.engine.lifecycle import service as lifecycle_service

        wave = _FakeWave(status="CREATED")
        config = {
            "wave": {
                "terminal_statuses": ["COMPLETE", "CANCELLED"],
                "rules": [
                    {"status": "CREATED", "when": {}},
                    {"status": "RELEASED", "when": {"released": True}},
                    {"status": "PICKING", "when": {"any_pick_task_in_progress": True}},
                ],
            },
            "order": {
                "terminal_statuses": [],
                "rules": [{"status": "NEW", "when": {}}],
            },
        }

        with unittest.mock.patch.object(
            lifecycle_service, "db",
            type("_DB", (), {"session": _FakeSession(wave)})(),
        ), unittest.mock.patch.object(
            lifecycle_service, "compute_wave_signals",
            return_value={"released": True, "any_pick_task_in_progress": True, "all_assignments_finished": False},
        ):
            new_status = lifecycle_service.recompute_wave_status(1, config=config)

        self.assertEqual(new_status, "PICKING")
        self.assertEqual(wave.status, "PICKING")

    def test_update_wave_header_applies_changes_and_recomputes(self):
        from Web.engine.lifecycle import service as lifecycle_service

        wave = _FakeWave(status="ALLOCATED")
        config = {
            "wave": {
                "terminal_statuses": ["COMPLETE", "CANCELLED"],
                "rules": [
                    {"status": "CREATED", "when": {}},
                    {"status": "CLUSTERING", "when": {"clustering_requested": True}},
                ],
            },
            "order": {
                "terminal_statuses": [],
                "rules": [{"status": "NEW", "when": {}}],
            },
        }

        with unittest.mock.patch.object(
            lifecycle_service, "db",
            type("_DB", (), {"session": _FakeSession(wave)})(),
        ), unittest.mock.patch.object(
            lifecycle_service, "get_lifecycle_config", return_value=config
        ), unittest.mock.patch.object(
            lifecycle_service, "compute_wave_signals",
            return_value={"clustering_requested": True, "all_assignments_finished": False},
        ):
            updated = lifecycle_service.update_wave_header(
                1,
                {"clustering_requested_at": "now"},
            )

        self.assertIs(updated, wave)
        self.assertEqual(wave.clustering_requested_at, "now")
        self.assertEqual(wave.status, "CLUSTERING")

    def test_update_wave_header_rejects_unknown_fields(self):
        from Web.engine.lifecycle import service as lifecycle_service

        with self.assertRaises(ValueError):
            lifecycle_service.update_wave_header(1, {"not_a_header_field": True})


if __name__ == "__main__":
    unittest.main()
