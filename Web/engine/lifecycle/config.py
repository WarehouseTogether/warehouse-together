"""Lifecycle configuration storage.

The lifecycle config is a single JSON document stored in
``engine.global_settings`` under the key ``lifecycle_config``. We keep it as
one document (rather than spreading rules across rows) so it can be edited
atomically and version-controlled by users who want to copy a known-good
config between environments.

The shape of the document is intentionally flat and additive. Adding a new
status only requires adding a new rule. Renaming a status, reordering rules,
or removing one are all valid edits.

Schema (validated by ``validate_lifecycle_config``):

    {
      "wave": {
        "terminal_statuses": ["COMPLETE", "CANCELLED"],
        "rules": [
          {"status": "<NAME>", "when": {"<signal>": <bool>, ...}},
          ...
        ]
      },
      "order": { same shape }
    }

Rule evaluation is "last match wins": rules are processed top-to-bottom, and
the most progressed rule that fully matches is selected. Empty ``when`` always
matches, which makes the first rule a safe fall-through default.
"""

from __future__ import annotations

import copy
import json
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from Web.database import db
from Web.models import GlobalSettings


LIFECYCLE_CONFIG_KEY = "lifecycle_config"


# ---------------------------------------------------------------------------
# Signals exposed to rules
# ---------------------------------------------------------------------------
# Keep these in sync with engine.lifecycle.signals. We surface the names here
# so the admin UI can show a picker without importing the signal computation
# module (which depends on ORM models).

WAVE_SIGNAL_NAMES: Tuple[str, ...] = (
    "released",
    "cancelled",
    "has_orders",
    "clustering_requested",
    "any_orderline_in_queue",
    "any_orderline_allocated",
    "all_orderlines_allocated",
    "any_pick_task_exists",
    "all_orderlines_have_pick_task",
    "any_pick_task_started",
    "any_pick_task_in_progress",
    "all_pick_tasks_terminal",
    "all_orderlines_picked",
    "any_fulfilment_shortfall",
    "all_fulfilment_zero",
    "any_orderline_shipped",
    "all_orderlines_shipped",
    "any_shipment_open",
    "closed",
    "all_assignments_finished",
)


ORDER_SIGNAL_NAMES: Tuple[str, ...] = (
    "cancelled",
    "in_released_wave",
    "any_orderline_in_queue",
    "any_orderline_allocated",
    "all_orderlines_allocated",
    "any_pick_task_exists",
    "all_orderlines_have_pick_task",
    "any_pick_task_started",
    "any_pick_task_in_progress",
    "all_pick_tasks_terminal",
    "all_orderlines_picked",
    "any_fulfilment_shortfall",
    "all_fulfilment_zero",
    "any_orderline_shipped",
    "all_orderlines_shipped",
    "any_shipment_open",
)


# ---------------------------------------------------------------------------
# Default config
# ---------------------------------------------------------------------------
# These defaults are conservative: they reflect a typical pick-pack-ship flow
# and are designed so existing waves/orders don't unexpectedly regress when
# the service is first switched on.

DEFAULT_LIFECYCLE_CONFIG: Dict[str, Any] = {
    "wave": {
        "terminal_statuses": ["COMPLETE", "COMPLETE_WITH_SHORTS", "CANCELLED"],
        "rules": [
            {"status": "CREATED", "when": {}},
            {"status": "ALLOCATING", "when": {"any_orderline_in_queue": True}},
            {
                "status": "ALLOCATED",
                "when": {
                    "all_orderlines_allocated": True,
                    "clustering_requested": False,
                    "any_pick_task_exists": False,
                },
            },
            {
                "status": "CLUSTERING",
                "when": {
                    "all_orderlines_allocated": True,
                    "clustering_requested": True,
                },
            },
            {
                "status": "CLUSTERED",
                "when": {
                    "all_orderlines_allocated": True,
                    "clustering_requested": False,
                    "any_pick_task_exists": True,
                },
            },
            {
                "status": "READY",
                "when": {
                    "all_orderlines_allocated": True,
                    "clustering_requested": False,
                    "all_orderlines_have_pick_task": True,
                },
            },
            {"status": "RELEASED", "when": {"released": True}},
            {
                "status": "PICKING",
                "when": {"released": True, "any_pick_task_in_progress": True},
            },
            {"status": "PICKED", "when": {"all_orderlines_picked": True}},
            {
                "status": "PICKED_WITH_SHORTS",
                "when": {
                    "all_orderlines_picked": True,
                    "any_fulfilment_shortfall": True,
                },
            },
            {
                "status": "PACKING",
                "when": {
                    "all_orderlines_picked": True,
                    "any_shipment_open": True,
                },
            },
            {
                "status": "SHIPPED",
                "when": {
                    "all_orderlines_shipped": True,
                    "any_orderline_shipped": True,
                },
            },
            {
                "status": "COMPLETE",
                "when": {"all_assignments_finished": True},
            },
            {
                "status": "COMPLETE_WITH_SHORTS",
                "when": {
                    "all_assignments_finished": True,
                    "any_fulfilment_shortfall": True,
                },
            },
            {"status": "CANCELLED", "when": {"cancelled": True}},
        ],
    },
    "order": {
        "terminal_statuses": ["SHIPPED", "SHIPPED_WITH_SHORTS", "SHORTED", "CANCELLED"],
        "rules": [
            {"status": "NEW", "when": {}},
            {"status": "ALLOCATING", "when": {"any_orderline_in_queue": True}},
            {"status": "ALLOCATED", "when": {"all_orderlines_allocated": True}},
            {
                "status": "RELEASED",
                "when": {"all_orderlines_allocated": True, "in_released_wave": True},
            },
            {
                "status": "PICKING",
                "when": {"any_pick_task_in_progress": True},
            },
            {"status": "PICKED", "when": {"all_orderlines_picked": True}},
            {
                "status": "PICKED_WITH_SHORTS",
                "when": {
                    "all_orderlines_picked": True,
                    "any_fulfilment_shortfall": True,
                },
            },
            {
                "status": "PACKING",
                "when": {
                    "all_orderlines_picked": True,
                    "any_shipment_open": True,
                },
            },
            {
                "status": "SHIPPED",
                "when": {
                    "all_orderlines_shipped": True,
                    "any_orderline_shipped": True,
                },
            },
            {
                "status": "SHIPPED_WITH_SHORTS",
                "when": {
                    "all_orderlines_shipped": True,
                    "any_orderline_shipped": True,
                    "any_fulfilment_shortfall": True,
                },
            },
            {
                "status": "SHORTED",
                "when": {
                    "all_orderlines_picked": True,
                    "all_fulfilment_zero": True,
                    "any_fulfilment_shortfall": True,
                },
            },
            {"status": "CANCELLED", "when": {"cancelled": True}},
        ],
    },
}


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


class LifecycleConfigError(ValueError):
    """Raised when a lifecycle config payload fails validation."""


def _validate_section(
    section_name: str,
    section: Any,
    valid_signals: Iterable[str],
) -> Dict[str, Any]:
    if not isinstance(section, dict):
        raise LifecycleConfigError(f"'{section_name}' must be an object")

    rules = section.get("rules")
    if not isinstance(rules, list) or not rules:
        raise LifecycleConfigError(f"'{section_name}.rules' must be a non-empty list")

    valid_signal_set: Set[str] = set(valid_signals)
    cleaned_rules: List[Dict[str, Any]] = []
    for index, raw_rule in enumerate(rules):
        if not isinstance(raw_rule, dict):
            raise LifecycleConfigError(f"'{section_name}.rules[{index}]' must be an object")
        status = raw_rule.get("status")
        if not isinstance(status, str) or not status.strip():
            raise LifecycleConfigError(f"'{section_name}.rules[{index}].status' must be a non-empty string")
        when = raw_rule.get("when", {}) or {}
        if not isinstance(when, dict):
            raise LifecycleConfigError(f"'{section_name}.rules[{index}].when' must be an object")
        cleaned_when: Dict[str, bool] = {}
        for signal_name, expected in when.items():
            if signal_name not in valid_signal_set:
                raise LifecycleConfigError(
                    f"'{section_name}.rules[{index}].when' references unknown signal '{signal_name}'. "
                    f"Valid signals: {sorted(valid_signal_set)}"
                )
            if not isinstance(expected, bool):
                raise LifecycleConfigError(f"'{section_name}.rules[{index}].when.{signal_name}' must be a boolean")
            cleaned_when[signal_name] = expected
        cleaned_rules.append(
            {
                "status": status.strip().upper(),
                "when": cleaned_when,
            }
        )

    terminal = section.get("terminal_statuses", [])
    if not isinstance(terminal, list):
        raise LifecycleConfigError(f"'{section_name}.terminal_statuses' must be a list")
    cleaned_terminal: List[str] = []
    for index, status in enumerate(terminal):
        if not isinstance(status, str) or not status.strip():
            raise LifecycleConfigError(f"'{section_name}.terminal_statuses[{index}]' must be a non-empty string")
        cleaned_terminal.append(status.strip().upper())

    return {
        "terminal_statuses": cleaned_terminal,
        "rules": cleaned_rules,
    }


def validate_lifecycle_config(payload: Any) -> Dict[str, Any]:
    """Return a normalized copy of ``payload`` or raise ``LifecycleConfigError``.

    Normalization upper-cases all status names and discards unknown top-level
    keys, so the persisted shape is predictable.
    """
    if not isinstance(payload, dict):
        raise LifecycleConfigError("Lifecycle config must be a JSON object")

    cleaned = {
        "wave": _validate_section("wave", payload.get("wave"), WAVE_SIGNAL_NAMES),
        "order": _validate_section("order", payload.get("order"), ORDER_SIGNAL_NAMES),
    }
    return cleaned


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------


def _read_setting_row() -> Optional[GlobalSettings]:
    return db.session.query(GlobalSettings).filter(GlobalSettings.key == LIFECYCLE_CONFIG_KEY).first()


def is_using_default_config() -> bool:
    """Return True when no admin override has been saved."""
    return _read_setting_row() is None


def get_lifecycle_config() -> Dict[str, Any]:
    """Return the currently active lifecycle config (override or default)."""
    row = _read_setting_row()
    if row is None or not row.value:
        return copy.deepcopy(DEFAULT_LIFECYCLE_CONFIG)
    try:
        parsed = json.loads(row.value)
    except (TypeError, ValueError):
        # Saved value is corrupt - fall back to default rather than crashing
        # the whole pipeline. The admin UI will still surface the broken value
        # so it can be fixed.
        return copy.deepcopy(DEFAULT_LIFECYCLE_CONFIG)
    try:
        return validate_lifecycle_config(parsed)
    except LifecycleConfigError:
        return copy.deepcopy(DEFAULT_LIFECYCLE_CONFIG)


def set_lifecycle_config(payload: Any) -> Dict[str, Any]:
    """Validate and persist ``payload`` as the new lifecycle config."""
    cleaned = validate_lifecycle_config(payload)
    serialized = json.dumps(cleaned, indent=2, sort_keys=True)
    row = _read_setting_row()
    if row is None:
        row = GlobalSettings(
            key=LIFECYCLE_CONFIG_KEY,
            value=serialized,
            description=(
                "Configurable wave/order lifecycle rules used by "
                "engine.lifecycle.service. See engine/lifecycle/config.py for "
                "the schema and available signals."
            ),
        )
        db.session.add(row)
    else:
        row.value = serialized
        if not row.description:
            row.description = "Configurable wave/order lifecycle rules used by engine.lifecycle.service."
    db.session.commit()
    return cleaned


def reset_lifecycle_config() -> Dict[str, Any]:
    """Remove any admin override so the in-code defaults take effect."""
    row = _read_setting_row()
    if row is not None:
        db.session.delete(row)
        db.session.commit()
    return copy.deepcopy(DEFAULT_LIFECYCLE_CONFIG)
