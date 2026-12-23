from __future__ import annotations

from copy import deepcopy
import re
from typing import Any, Dict


def _slugify_action_id(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower())
    cleaned = cleaned.strip("_")
    return cleaned or "action"


def _derive_button_id(field: Dict[str, Any], index: int, used_ids: set[str]) -> str:
    candidates = [
        field.get("id"),
        field.get("name"),
        field.get("_id"),
        field.get("button_label"),
        field.get("label"),
        f"action_{index + 1}",
    ]

    base = "action"
    for candidate in candidates:
        if isinstance(candidate, str) and candidate.strip():
            base = _slugify_action_id(candidate)
            break

    next_id = base
    suffix = 2
    while next_id in used_ids:
        next_id = f"{base}_{suffix}"
        suffix += 1
    used_ids.add(next_id)
    return next_id


def normalize_page_config_for_storage(config: Dict[str, Any]) -> Dict[str, Any]:
    """Remove editor-only field metadata and ensure buttons have submit IDs."""
    normalized = deepcopy(config or {})
    form_structure = normalized.get("form_structure")
    if not isinstance(form_structure, list):
        return normalized

    used_button_ids: set[str] = set()
    next_structure = []
    for index, field in enumerate(form_structure):
        if not isinstance(field, dict):
            next_structure.append(field)
            continue

        next_field = dict(field)
        next_field.pop("_id", None)

        if next_field.get("type") == "button":
            if isinstance(field.get("id"), str) and field["id"].strip():
                next_field["id"] = field["id"]
                used_button_ids.add(field["id"])
            else:
                next_field["id"] = _derive_button_id(field, index, used_button_ids)

        next_structure.append(next_field)

    normalized["form_structure"] = next_structure
    return normalized
