"""Page operations for the admin lifecycle pages.

They call the same engine functions as the ``/api/lifecycle`` endpoints, in
process: the config editor holds the config as JSON text, which a ``request``
action cannot send as the endpoint's ``{wave, order}`` body, and a full
recompute can outlast a request action's 15 second limit.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping, Tuple

from Web.database import db

KINDS = ("wave", "order")


def _parse_config(params: Mapping[str, Any]) -> Dict[str, Any]:
    text = str(params.get("config_json") or "").strip()
    if not text:
        raise ValueError("Enter the lifecycle config as JSON")
    try:
        parsed = json.loads(text)
    except ValueError as exc:
        raise ValueError(f"Invalid JSON: {exc}") from None
    if not isinstance(parsed, dict):
        raise ValueError("Config must be a JSON object")
    return parsed


def _config_text(config: Mapping[str, Any]) -> str:
    return json.dumps(config, indent=2)


def config(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    """The active config (saved override or built-in default), as the editor shows it."""
    from Web.engine.lifecycle import get_lifecycle_config, is_using_default_config

    return {"config_json": _config_text(get_lifecycle_config()), "is_default": is_using_default_config()}


def default_config(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    from Web.engine.lifecycle import DEFAULT_LIFECYCLE_CONFIG

    return {"config_json": _config_text(DEFAULT_LIFECYCLE_CONFIG)}


def validate_config(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    from Web.engine.lifecycle import validate_lifecycle_config

    # LifecycleConfigError is a ValueError, so its message reaches the user.
    return {"config_json": _config_text(validate_lifecycle_config(_parse_config(params)))}


def save_config(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    from Web.engine.lifecycle import set_lifecycle_config

    return {"config_json": _config_text(set_lifecycle_config(_parse_config(params)))}


def reset_config(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    from Web.engine.lifecycle import reset_lifecycle_config

    return {"config_json": _config_text(reset_lifecycle_config())}


def recompute_all(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    from Web.engine.lifecycle import recompute_all as recompute

    counts = recompute()
    db.session.commit()
    return counts


def signals(params: Mapping[str, Any], change_source: str) -> List[Dict[str, Any]]:
    from Web.engine.lifecycle.config import ORDER_SIGNAL_NAMES, WAVE_SIGNAL_NAMES

    rows = [("Wave", name) for name in WAVE_SIGNAL_NAMES] + [("Order", name) for name in ORDER_SIGNAL_NAMES]
    return [{"position": index, "kind": kind, "signal": name} for index, (kind, name) in enumerate(rows, start=1)]


def _target(params: Mapping[str, Any]) -> Tuple[str, Any]:
    kind = str(params.get("kind") or "").strip().lower()
    if kind not in KINDS:
        raise ValueError("Choose Wave or Order")
    # The diagnose form has a field per type; the diagnosis page passes record_id.
    record_id = str(params.get("record_id") or params.get(f"{kind}_id") or "").strip()
    if not record_id:
        raise ValueError("Enter an ID to diagnose")
    if kind == "wave":
        try:
            return kind, int(record_id)
        except ValueError:
            raise ValueError("Wave id must be numeric") from None
    return kind, record_id


def _diagnosis(params: Mapping[str, Any]) -> Tuple[str, Any, Dict[str, Any]]:
    from Web.engine.lifecycle import diagnose_order, diagnose_wave

    kind, record_id = _target(params)
    result = diagnose_wave(record_id) if kind == "wave" else diagnose_order(record_id)
    if result is None:
        raise ValueError(f"{kind.capitalize()} not found")
    return kind, record_id, result


def diagnose(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    """Check the diagnose form's input; the result page shows the diagnosis."""
    kind, record_id, result = _diagnosis(params)
    return {"kind": kind, "record_id": str(record_id), "is_terminal": "true" if result.get("is_terminal") else "false"}


def diagnosis(params: Mapping[str, Any], change_source: str) -> List[Dict[str, Any]]:
    """Rows for the diagnosis table: summary, signals, then matched rules."""
    kind, record_id, result = _diagnosis(params)
    rows: List[Tuple[str, str, str]] = [
        ("Summary", "Current status", result.get("current_status") or "-"),
        ("Summary", "Computed status", result.get("computed_status") or "-"),
        ("Summary", "Terminal (sticky)", "Yes" if result.get("is_terminal") else "No"),
    ]
    if result.get("released_at"):
        rows.append(("Summary", "Released at", result["released_at"]))
    if result.get("cancelled_at"):
        rows.append(("Summary", "Cancelled at", result["cancelled_at"]))
    for name, value in (result.get("signals") or {}).items():
        rows.append(("Signals", name, str(value).lower() if isinstance(value, bool) else str(value)))
    rules_section = "Matched rules (top to bottom; last match wins)"
    matched = result.get("matched_rules") or []
    if not matched:
        rows.append((rules_section, "No rules matched", ""))
    for index, rule in enumerate(matched, start=1):
        when = rule.get("when") or {}
        rows.append((rules_section, f"{index}. {rule.get('status')}", json.dumps(when) if when else "(always)"))
    return [
        {"position": position, "section": section, "item": item, "value": value}
        for position, (section, item, value) in enumerate(rows, start=1)
    ]


def recalculate(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    """Recalculate the diagnosed order or wave, as the recompute endpoints do."""
    from Web.engine.lifecycle import recompute_order_status, recompute_wave_status

    kind, record_id, result = _diagnosis(params)
    if result.get("is_terminal"):
        raise ValueError(f"This {kind} has a terminal (sticky) status and is not recalculated")
    status = recompute_wave_status(record_id) if kind == "wave" else recompute_order_status(record_id)
    if status is None:
        raise ValueError(f"{kind.capitalize()} not found")
    db.session.commit()
    return {"id": record_id, "status": status}


OPERATIONS = {
    "lifecycle.config": config,
    "lifecycle.default_config": default_config,
    "lifecycle.validate_config": validate_config,
    "lifecycle.save_config": save_config,
    "lifecycle.reset_config": reset_config,
    "lifecycle.recompute_all": recompute_all,
    "lifecycle.signals": signals,
    "lifecycle.diagnose": diagnose,
    "lifecycle.diagnosis": diagnosis,
    "lifecycle.recalculate": recalculate,
}
