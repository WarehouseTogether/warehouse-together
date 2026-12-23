"""Page operations for the selection rule admin pages.

Allocation search rule preview: the same function as
``POST /api/engine/allocation-search-rules/<code>/preview`` (rule must exist and
be active, the queue row must exist, read-only SQL under the rule's timeout,
an ``inventory_id`` column), returned as table rows.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping

PREVIEW_MAX_RESULTS = 50


def _required_text(params: Mapping[str, Any], name: str, label: str) -> str:
    value = str(params.get(name) or "").strip()
    if not value:
        raise ValueError(f"{label} is required")
    return value


def _queue_id(params: Mapping[str, Any]) -> int:
    value = params.get("allocation_queue_id")
    try:
        queue_id = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError("Enter a valid allocation queue ID") from None
    if queue_id < 1:
        raise ValueError("Enter a valid allocation queue ID")
    return queue_id


def allocation_search_preview(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    """Run a saved allocation search rule against an allocation queue row.

    Used as the row source of ``admin_allocation_search_rule_preview`` and by the
    edit form's Run Preview button (which checks the preview runs before opening
    the results, so errors show as a message on the form).
    """
    from Web.api.allocation_search_engine import (
        AllocationSearchRulePreviewError,
        preview_allocation_search_rule,
    )

    code = _required_text(params, "code", "Rule code")
    queue_id = _queue_id(params)
    try:
        result = preview_allocation_search_rule(code, queue_id, PREVIEW_MAX_RESULTS)
    except AllocationSearchRulePreviewError as error:
        raise ValueError(error.message) from None

    rows: List[Dict[str, Any]] = []
    for position, raw in enumerate(result.get("rows") or [], start=1):
        rows.append(
            {
                "position": position,
                "inventory_id": int(raw.get("inventory_id")),
                "row_json": json.dumps(raw, default=str),
                "elapsed_ms": result["elapsed_ms"],
            }
        )
    return {
        "rows": rows,
        "status": result["status"],
        "elapsed_ms": result["elapsed_ms"],
        "candidates": len(rows),
    }


OPERATIONS = {
    "selection_rules.allocation_search_preview": allocation_search_preview,
}
