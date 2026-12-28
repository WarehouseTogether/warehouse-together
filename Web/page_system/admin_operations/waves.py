"""Page operations for waves.

Manage Wave, its picker and its pop-ups use these. The rules are the engine's
(``Web.engine.waves.commands``), the same ones ``/api/waves`` applies.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping, Optional

from Web.database import db
from Web.page_system.rendering.helpers.page_operations import recorded

ORDERS_PER_COMMAND = 500
PREVIEW_LINES = 200


def _wave_id(params: Mapping[str, Any]) -> int:
    try:
        return int(str(params.get("wave_id") or "").strip())
    except ValueError:
        raise ValueError("Wave not found") from None


def _order_ids(params: Mapping[str, Any]) -> List[str]:
    from Web.engine.waves.service import normalize_order_ids

    values = params.get("order_ids")
    ids = normalize_order_ids(values if isinstance(values, (list, tuple)) else [values])
    if not ids:
        raise ValueError("Select at least one order")
    return ids


def _orders(count: int) -> str:
    return "1 order" if count == 1 else f"{count:,} orders"


def record(params: Mapping[str, Any], change_source: str) -> Optional[Dict[str, Any]]:
    from Web.engine.waves.overview import wave_overview

    try:
        return wave_overview(_wave_id(params))
    except ValueError:
        return None


def available_orders(params: Mapping[str, Any], change_source: str) -> List[Dict[str, Any]]:
    """Orders the wave's profile selects that still have units to wave."""
    from Web.engine.waves.service import serialize_available_orders, wave_membership_error
    from Web.models import Waves

    wave = db.session.get(Waves, _wave_id(params))
    if wave is None:
        raise ValueError("Wave not found")
    error = wave_membership_error(wave)
    if error:
        raise ValueError(error)
    rows = serialize_available_orders(profile=wave.wave_profile, exclude_wave_id=wave.id)
    return [{**row, "order_id": row["id"]} for row in rows]


@recorded
def create(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    from Web.engine.waves.commands import create_wave

    return create_wave(params.get("name"), params.get("wave_profile_id"), priority=params.get("priority") or 0)


def _change_orders(params: Mapping[str, Any], *, remove: bool) -> List[str]:
    """Add or remove any number of orders. The caller commits, so it is all of them or none."""
    from Web.engine.waves.commands import change_membership

    wave_id, order_ids, changed = _wave_id(params), _order_ids(params), []
    options = {"remove": True, "deallocate": params.get("deallocate") is True} if remove else {}
    for start in range(0, len(order_ids), ORDERS_PER_COMMAND):
        result = change_membership(wave_id, order_ids[start : start + ORDERS_PER_COMMAND], **options)
        changed.extend(result["removed_order_ids" if remove else "added_order_ids"])
    return changed


@recorded
def add_orders(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    added, asked = _change_orders(params, remove=False), len(_order_ids(params))
    if not added:
        raise ValueError("None of these orders still have units to wave. Refresh the list and try again")
    summary = f"{_orders(len(added))} added."
    if len(added) < asked:
        summary = f"{len(added):,} of {_orders(asked)} added. The others no longer have units to wave."
    return {"wave_id": _wave_id(params), "order_ids": added, "order_count": len(added), "summary": summary}


@recorded
def remove_orders(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    removed = _change_orders(params, remove=True)
    return {
        "wave_id": _wave_id(params), "order_ids": removed, "order_count": len(removed),
        "deallocated": params.get("deallocate") is True, "summary": f"{_orders(len(removed))} removed.",
    }  # fmt: skip


@recorded
def allocate(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    from Web.engine.waves.commands import queue_wave

    return queue_wave(_wave_id(params), retry_failed=True)


def _status_command(status: str):
    @recorded
    def command(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
        from Web.engine.waves.commands import change_status

        return change_status(_wave_id(params), status)

    return command


def _preview(params: Mapping[str, Any], status: str, reason: str) -> Dict[str, Any]:
    """What would leave the wave, and the versions that must still hold when it is confirmed."""
    from Web.engine.waves.commands import change_status
    from Web.models import Orderlines

    preview = change_status(_wave_id(params), status, preview=True)
    # The preview locks the wave as the command would. Let go of it: the user may read this for a while.
    db.session.rollback()
    changes = [change for change in preview["changes"] if change["quantity"]]
    shown = changes[:PREVIEW_LINES]
    lines = {
        line.id: line
        for line in db.session.query(Orderlines.id, Orderlines.order_id, Orderlines.product_id).filter(
            Orderlines.id.in_([change["orderline_id"] for change in shown])
        )
    }
    text = [
        f"Order {lines[change['orderline_id']].order_id}, item {lines[change['orderline_id']].product_id}: {change['quantity']:,}"
        for change in shown
    ]
    if len(changes) > len(shown):
        text.append(f"and {len(changes) - len(shown):,} more lines")
    return {
        "deferred_units": sum(change["quantity"] for change in changes),
        "lines": "\n".join(text) or "None",
        "reason": reason,
        "expected_versions": json.dumps(preview["expected_versions"]),
    }


def defer_preview(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    return _preview(params, "DEFER_REMAINDER", "Balance deferred")


def finish_preview(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    return _preview(params, "FINISH", "Wave finished with remainder deferred")


def _confirm(params: Mapping[str, Any], status: str) -> Dict[str, Any]:
    from Web.engine.waves.commands import change_status

    try:
        versions = json.loads(str(params.get("expected_versions") or ""))
    except ValueError:
        versions = None
    if not isinstance(versions, dict):
        raise ValueError("Close this and open it again to see what will be deferred")
    return change_status(
        _wave_id(params), status, expected_versions=versions, reason=str(params.get("reason") or "").strip() or None
    )


@recorded
def defer(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    return _confirm(params, "DEFER_REMAINDER")


@recorded
def finish(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    return _confirm(params, "FINISH")


OPERATIONS = {
    "waves.record": record,
    "waves.available_orders": available_orders,
    "waves.create": create,
    "waves.add_orders": add_orders,
    "waves.remove_orders": remove_orders,
    "waves.allocate": allocate,
    "waves.cluster": _status_command("CLUSTERING"),
    "waves.release": _status_command("RELEASED"),
    "waves.cancel": _status_command("CANCELLED"),
    "waves.defer_preview": defer_preview,
    "waves.defer": defer,
    "waves.finish_preview": finish_preview,
    "waves.finish": finish,
}
