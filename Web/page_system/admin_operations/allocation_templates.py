"""Page operations for the admin allocation template pages.

A template's steps are saved as one ordered list (the PATCH body of
``/api/engine/allocation-templates/<id>``). The step pages edit one step at a
time, so each operation rebuilds that list from the saved steps, changes one
step, numbers the steps 1..n in order and saves through the same function the
PATCH endpoint uses. That keeps its checks (search rule exists, progression
mode, unique order) and reopens the template's failed allocation requests.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping

from Web.database import db
from Web.models import AllocationTemplates, AllocationTemplateSequences


def _whole_number(params: Mapping[str, Any], name: str, label: str) -> int:
    value = params.get(name)
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError(f"{label} is required") from None
    return number


def _flag(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def _template(template_id: int) -> AllocationTemplates:
    template = db.session.get(AllocationTemplates, template_id)
    if template is None:
        raise ValueError(f"Allocation template id '{template_id}' not found")
    return template


def _step(params: Mapping[str, Any]) -> AllocationTemplateSequences:
    step_id = _whole_number(params, "step_id", "Step")
    step = db.session.get(AllocationTemplateSequences, step_id)
    if step is None:
        raise ValueError("This step no longer exists; refresh and try again")
    return step


def _payloads(template: AllocationTemplates) -> List[Dict[str, Any]]:
    """The template's saved steps, in order, as PATCH step payloads."""
    return [
        {
            "id": step.id,
            "step_name": step.step_name,
            "allocation_search_rule_id": step.allocation_search_rule_id,
            "progression_mode": step.progression_mode,
            "must_fully_allocate": bool(step.must_fully_allocate),
        }
        for step in sorted(template.sequences, key=lambda item: (item.sequence, item.id or 0))
    ]


def _step_fields(params: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        "step_name": params.get("step_name"),
        "allocation_search_rule_id": _whole_number(params, "allocation_search_rule_id", "Allocation search rule"),
        "progression_mode": params.get("progression_mode") or "CONTINUE_IF_REMAINING",
        "must_fully_allocate": _flag(params.get("must_fully_allocate")),
    }


def _save(template: AllocationTemplates, steps: List[Dict[str, Any]]) -> Dict[str, Any]:
    from Web.api.allocation_templates_engine import apply_allocation_template_update

    sequences = [
        {**{key: value for key, value in step.items() if key != "id"}, "sequence": index}
        for index, step in enumerate(steps, start=1)
    ]
    apply_allocation_template_update(template, {"sequences": sequences})
    db.session.commit()
    return {"template_id": template.id, "steps": len(sequences)}


def add_step(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    template = _template(_whole_number(params, "template_id", "Template"))
    steps = _payloads(template)
    steps.append(_step_fields(params))
    return _save(template, steps)


def update_step(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    step = _step(params)
    template = _template(step.allocation_template_id)
    steps = [
        {**payload, **_step_fields(params)} if payload["id"] == step.id else payload
        for payload in _payloads(template)
    ]
    return _save(template, steps)


def remove_step(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    step = _step(params)
    template = _template(step.allocation_template_id)
    steps = [payload for payload in _payloads(template) if payload["id"] != step.id]
    return _save(template, steps)


def move_step(params: Mapping[str, Any], change_source: str) -> Dict[str, Any]:
    from Web.api.allocation_templates_engine import apply_allocation_template_update

    step = _step(params)
    direction = _whole_number(params, "direction", "Direction")
    if direction not in (-1, 1):
        raise ValueError("Direction must be -1 (up) or 1 (down)")
    template = _template(step.allocation_template_id)
    steps = sorted(template.sequences, key=lambda item: item.sequence)
    target = steps.index(step) + direction
    if not 0 <= target < len(steps):
        raise ValueError("This step is already " + ("first" if direction < 0 else "last"))
    # Swap in place, so both steps keep their ids and the table its selection. The
    # spare number avoids breaking the unique (template, sequence) rule on the way.
    other = steps[target]
    sequence, other_sequence = step.sequence, other.sequence
    for item, value in ((step, steps[-1].sequence + 1), (other, sequence), (step, other_sequence)):
        item.sequence = value
        db.session.flush()
    apply_allocation_template_update(template, {})
    db.session.commit()
    return {"template_id": template.id, "steps": len(steps)}


OPERATIONS = {
    "allocation_templates.add_step": add_step,
    "allocation_templates.update_step": update_step,
    "allocation_templates.remove_step": remove_step,
    "allocation_templates.move_step": move_step,
}
