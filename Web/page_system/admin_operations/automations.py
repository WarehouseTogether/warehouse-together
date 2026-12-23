"""Page operations for the admin data automation pages.

Trigger and function saves, apply, disable, toggle and delete go through the
existing ``/gui/admin/automations`` endpoints as ``request`` actions. Only the
move up/down buttons need an operation: they swap one function with its
neighbour and renumber the trigger's functions with the same helper the
reorder endpoint uses.
"""

from __future__ import annotations

from typing import Any, Dict, Mapping

from Web.database import db
from Web.models import AutomationFunctions


def _whole_number(params: Mapping[str, Any], name: str, label: str) -> int:
    try:
        return int(str(params.get(name)).strip())
    except (TypeError, ValueError):
        raise ValueError(f"{label} is required") from None


def move_function(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    from Web.admin.automations.main import reorder_trigger_functions

    function_id = _whole_number(params, "function_id", "Function")
    direction = _whole_number(params, "direction", "Direction")
    if direction not in (-1, 1):
        raise ValueError("Direction must be -1 (up) or 1 (down)")
    function = db.session.get(AutomationFunctions, function_id)
    if function is None:
        raise ValueError("This function no longer exists; refresh and try again")

    # Same order as the functions table: display sequence, then id for ties.
    siblings = sorted(
        AutomationFunctions.query.filter_by(trigger_id=function.trigger_id).all(),
        key=lambda fn: (fn.display_sequence is None, fn.display_sequence or 0, fn.id),
    )
    ids = [fn.id for fn in siblings]
    index = ids.index(function.id)
    target = index + direction
    if not 0 <= target < len(ids):
        raise ValueError("This function is already " + ("first" if direction < 0 else "last"))
    ids[index], ids[target] = ids[target], ids[index]
    reorder_trigger_functions(function.trigger_id, ids)
    db.session.commit()
    return {"trigger_id": function.trigger_id, "ordered_ids": ids}


OPERATIONS = {
    "automations.move_function": move_function,
}
