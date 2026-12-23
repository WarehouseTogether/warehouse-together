from typing import Optional, Tuple
from .sql_rule_common import normalize_rule_sql, normalize_timeout_ms, wrap_rule_sql_for_execution  # noqa: F401  shared with the directed move routes


ALLOWED_SUBJECT_TYPES = {"container", "inventory", "either"}


def normalize_subject_type(subject_type: Optional[str]) -> str:
    value = (subject_type or "either").strip().lower()
    if value not in ALLOWED_SUBJECT_TYPES:
        raise ValueError(f"subject_type must be one of {sorted(ALLOWED_SUBJECT_TYPES)}")
    return value


def validate_move_subject(container_id: Optional[str], inventory_id: Optional[int]) -> Tuple[str, str]:
    container_value = (container_id or "").strip() if container_id is not None else ""
    has_container = bool(container_value)
    has_inventory = inventory_id is not None

    if has_container == has_inventory:
        raise ValueError("Exactly one of container_id or inventory_id must be provided")

    if has_container:
        return "container", container_value

    return "inventory", str(inventory_id)


def enforce_rule_subject_type(rule_subject_type: str, request_subject_type: str) -> None:
    if rule_subject_type == "either":
        return
    if rule_subject_type != request_subject_type:
        raise ValueError(
            f"Rule requires subject_type='{rule_subject_type}' but request used '{request_subject_type}'"
        )
