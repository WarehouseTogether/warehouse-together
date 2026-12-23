from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional, Tuple

from flask import g, has_request_context
from flask_security import current_user
from sqlalchemy import func

from Web.database import db
from Web.models import Allocations, Inventory, Locations, LocationLocks, TaskDetail
from Web.engine.reason_codes import REASON_CODE_TYPE_LOCATION_LOCK, validate_active_reason_code


LOCATION_LOCK_RECORD_STATUS_ACTIVE = "ACTIVE"
LOCATION_LOCK_RECORD_STATUS_RELEASED = "RELEASED"

TERMINAL_TASK_DETAIL_STATUSES = {"COMPLETE", "CANCELLED", "SHORT"}
from Web.engine.allocation_statuses import ACTIVE_ALLOCATION_STATUSES  # noqa: E402


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_text(value: Optional[object]) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _normalize_block_flag(value: object, field_name: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{field_name} must be a boolean")
    return value


def _normalize_lock_directions(in_lock: object, out_lock: object) -> Tuple[bool, bool]:
    normalized_in_lock = _normalize_block_flag(in_lock, "in_lock")
    normalized_out_lock = _normalize_block_flag(out_lock, "out_lock")
    if not normalized_in_lock and not normalized_out_lock:
        raise ValueError("At least one of in_lock or out_lock must be true")
    return normalized_in_lock, normalized_out_lock


def _normalize_location_ids(location_ids: Optional[Iterable[object]]) -> List[str]:
    if not isinstance(location_ids, Iterable) or isinstance(location_ids, (str, bytes)):
        raise ValueError("location_ids must be a list of location identifiers")

    normalized_ids: List[str] = []
    seen = set()
    for raw_value in location_ids:
        location_id = _normalize_text(raw_value)
        if location_id is None:
            raise ValueError("location_ids must not contain blank values")
        if location_id in seen:
            continue
        seen.add(location_id)
        normalized_ids.append(location_id)

    if not normalized_ids:
        raise ValueError("location_ids must contain at least one location")
    return normalized_ids


def _normalize_reason_code(reason_code: Optional[object]) -> str:
    normalized = _normalize_text(reason_code)
    if normalized is None:
        raise ValueError("reason_code is required")
    return normalized.upper()


def _normalize_comment(comment: Optional[object]) -> str:
    normalized = _normalize_text(comment)
    if normalized is None:
        raise ValueError("comment is required")
    return normalized


def _validate_active_reason_code(session, reason_code: Optional[object]) -> str:
    return validate_active_reason_code(
        session,
        reason_code,
        type_code=REASON_CODE_TYPE_LOCATION_LOCK,
    )


def _resolve_actor() -> Tuple[Optional[int], Optional[str]]:
    if has_request_context():
        actor = getattr(g, "audit_actor", None)
        if isinstance(actor, dict):
            return actor.get("user_id"), actor.get("username")

    try:
        if getattr(current_user, "is_authenticated", False):
            return getattr(current_user, "id", None), (
                _normalize_text(getattr(current_user, "username", None))
                or _normalize_text(getattr(current_user, "email", None))
            )
    except Exception:
        pass

    if has_request_context():
        handset_user = getattr(g, "handset_user", None)
        if handset_user is not None:
            return getattr(handset_user, "id", None), (
                _normalize_text(getattr(handset_user, "username", None))
                or _normalize_text(getattr(handset_user, "email", None))
            )
        api_key_name = _normalize_text(getattr(g, "api_key_name", None))
        if api_key_name:
            return None, f"api_key:{api_key_name}"

    return None, None


def _get_active_location_lock(location: Optional[Locations]) -> Optional[LocationLocks]:
    if location is None:
        return None
    location_lock_id = getattr(location, "location_lock_id", None)
    location_lock = getattr(location, "location_lock", None)
    if location_lock_id is None:
        if location_lock is not None:
            raise ValueError(f"Location {location.id} has a location lock relationship but no location_lock_id")
        return None
    if location_lock is None:
        raise ValueError(f"Location {location.id} references missing location lock {location_lock_id}")
    if str(getattr(location_lock, "status", "")).upper() != LOCATION_LOCK_RECORD_STATUS_ACTIVE:
        raise ValueError(f"Location {location.id} references a non-active location lock")
    return location_lock


def location_lock_blocks_in(location_lock: Optional[LocationLocks]) -> bool:
    return bool(location_lock is not None and getattr(location_lock, "in_lock", False))


def location_lock_blocks_out(location_lock: Optional[LocationLocks]) -> bool:
    return bool(location_lock is not None and getattr(location_lock, "out_lock", False))


def location_lock_blocks_allocation(location_lock: Optional[LocationLocks]) -> bool:
    return location_lock_blocks_out(location_lock)


def _lock_scope_description(location_lock: LocationLocks) -> str:
    if location_lock_blocks_in(location_lock) and location_lock_blocks_out(location_lock):
        return "IN and OUT"
    if location_lock_blocks_in(location_lock):
        return "IN"
    return "OUT"


def _assert_location_row_consistent(location: Locations) -> None:
    _get_active_location_lock(location)


def _get_location(session, location_id: str) -> Locations:
    location = session.query(Locations).filter(Locations.id == location_id).first()
    if location is None:
        raise ValueError("Location not found")
    _assert_location_row_consistent(location)
    return location


def assert_location_allows_in(session, location_id: str, *, operation: Optional[str] = None) -> None:
    location = _get_location(session, location_id)
    location_lock = _get_active_location_lock(location)
    if location_lock_blocks_in(location_lock):
        action = _normalize_text(operation) or "increase stock in this location"
        raise ValueError(f"Location {location_id} has an {_lock_scope_description(location_lock)} lock; cannot {action}")


def assert_location_allows_out(session, location_id: str, *, operation: Optional[str] = None) -> None:
    location = _get_location(session, location_id)
    location_lock = _get_active_location_lock(location)
    if location_lock_blocks_out(location_lock):
        action = _normalize_text(operation) or "decrease stock from this location"
        raise ValueError(f"Location {location_id} has an {_lock_scope_description(location_lock)} lock; cannot {action}")


def assert_location_allows_allocation(session, location_id: str, *, operation: Optional[str] = None) -> None:
    location = _get_location(session, location_id)
    location_lock = _get_active_location_lock(location)
    if location_lock_blocks_allocation(location_lock):
        action = _normalize_text(operation) or "allocate stock from this location"
        raise ValueError(f"Location {location_id} has an {_lock_scope_description(location_lock)} lock; cannot {action}")


def _load_locations_for_update(session, location_ids: List[str]) -> List[Locations]:
    locations = (
        session.query(Locations)
        .filter(Locations.id.in_(location_ids))
        .with_for_update()
        .all()
    )
    by_id = {location.id: location for location in locations}
    missing_ids = [location_id for location_id in location_ids if location_id not in by_id]
    if missing_ids:
        raise ValueError(f"Locations not found: {', '.join(missing_ids)}")

    ordered_locations = [by_id[location_id] for location_id in location_ids]
    for location in ordered_locations:
        _assert_location_row_consistent(location)
    return ordered_locations


def _validate_locations_available_for_lock(locations: List[Locations]) -> None:
    for location in locations:
        if getattr(location, "location_lock_id", None) is not None:
            raise ValueError(f"Location {location.id} is already locked")


def _prepare_out_lock_allocations(session, location_ids: List[str]) -> List[int]:
    active_allocations = (
        session.query(Allocations)
        .join(Inventory, Allocations.inventory_id == Inventory.id)
        .filter(
            Inventory.location_id.in_(location_ids),
            Allocations.status.in_(list(ACTIVE_ALLOCATION_STATUSES)),
        )
        .with_for_update()
        .all()
    )
    if not active_allocations:
        return []

    allocation_ids = [int(allocation.id) for allocation in active_allocations]
    open_task_count = (
        session.query(func.count(TaskDetail.id))
        .filter(
            TaskDetail.allocation_id.in_(allocation_ids),
            TaskDetail.status.notin_(list(TERMINAL_TASK_DETAIL_STATUSES)),
        )
        .scalar()
        or 0
    )
    if int(open_task_count) > 0:
        raise ValueError(
            "Cannot apply an OUT lock while open task details exist for allocations in the target locations"
        )

    from Web.engine.inventory.service import SHORT_HOLD_ALLOCATION_TYPE, release_allocations

    # A short-pick hold stays: the units are still pending a count, and an OUT
    # lock is not one. Committed (picked or packed) stock belongs to its order.
    # Everything else is released, and the orders queued to allocate elsewhere.
    releasable = [
        allocation for allocation in active_allocations
        if allocation.allocation_type != SHORT_HOLD_ALLOCATION_TYPE and str(allocation.status).upper() == "ALLOCATED"
    ]
    released = release_allocations(session, [(allocation, None) for allocation in releasable])
    return released["released_allocation_ids"]


def _serialize_location_lock(location_lock: LocationLocks) -> Dict[str, object]:
    return {
        "id": int(location_lock.id),
        "reason_code": str(location_lock.reason_code),
        "comment": str(location_lock.comment),
        "reference": location_lock.reference,
        "in_lock": bool(location_lock.in_lock),
        "out_lock": bool(location_lock.out_lock),
        "status": str(location_lock.status),
        "created_at": location_lock.created_at,
        "created_by_user_id": location_lock.created_by_user_id,
        "created_by_username": location_lock.created_by_username,
        "released_at": location_lock.released_at,
        "released_by_user_id": location_lock.released_by_user_id,
        "released_by_username": location_lock.released_by_username,
    }


def apply_location_lock(
    *,
    location_ids: Iterable[object],
    in_lock: object,
    out_lock: object,
    reason_code: object,
    comment: object,
    reference: Optional[object] = None,
    auto_commit: bool = True,
) -> Dict[str, object]:
    session = db.session
    normalized_location_ids = _normalize_location_ids(location_ids)
    normalized_in_lock, normalized_out_lock = _normalize_lock_directions(
        in_lock,
        out_lock,
    )
    normalized_reason_code = _validate_active_reason_code(session, reason_code)
    normalized_comment = _normalize_comment(comment)
    normalized_reference = _normalize_text(reference)

    locations = _load_locations_for_update(session, normalized_location_ids)
    _validate_locations_available_for_lock(locations)

    released_allocation_ids: List[int] = []
    if normalized_out_lock:
        released_allocation_ids = _prepare_out_lock_allocations(session, normalized_location_ids)

    created_by_user_id, created_by_username = _resolve_actor()
    location_lock = LocationLocks(
        reason_code=normalized_reason_code,
        comment=normalized_comment,
        reference=normalized_reference,
        in_lock=normalized_in_lock,
        out_lock=normalized_out_lock,
        status=LOCATION_LOCK_RECORD_STATUS_ACTIVE,
        created_at=_utc_now(),
        created_by_user_id=created_by_user_id,
        created_by_username=created_by_username,
    )
    session.add(location_lock)
    session.flush()

    for location in locations:
        location.location_lock_id = int(location_lock.id)

    if auto_commit:
        session.commit()
        session.refresh(location_lock)
    else:
        session.flush()

    return {
        "location_lock": _serialize_location_lock(location_lock),
        "location_ids": normalized_location_ids,
        "in_lock": normalized_in_lock,
        "out_lock": normalized_out_lock,
        "released_allocation_ids": released_allocation_ids,
        "released_allocation_count": len(released_allocation_ids),
        # The caller passes these to reallocate_orderlines() after this commits.
        "requeued_orderline_ids": sorted({
            str(orderline_id)
            for (orderline_id,) in session.query(Allocations.orderline_id).filter(
                Allocations.id.in_(released_allocation_ids or [-1]), Allocations.orderline_id.isnot(None),
            ).all()
        }),
    }


def _release_location_lock_if_unused(session, location_lock_id: int) -> Optional[int]:
    remaining_count = (
        session.query(func.count(Locations.id))
        .filter(Locations.location_lock_id == location_lock_id)
        .scalar()
        or 0
    )
    if int(remaining_count) > 0:
        return None

    location_lock = (
        session.query(LocationLocks)
        .filter(LocationLocks.id == location_lock_id)
        .with_for_update()
        .first()
    )
    if location_lock is None:
        return None

    released_by_user_id, released_by_username = _resolve_actor()
    location_lock.status = LOCATION_LOCK_RECORD_STATUS_RELEASED
    location_lock.released_at = _utc_now()
    location_lock.released_by_user_id = released_by_user_id
    location_lock.released_by_username = released_by_username
    return int(location_lock.id)


def unlock_locations(
    *,
    location_ids: Optional[Iterable[object]] = None,
    location_lock_id: Optional[object] = None,
    auto_commit: bool = True,
) -> Dict[str, object]:
    session = db.session
    normalized_location_lock_id = _normalize_text(location_lock_id)
    if bool(location_ids) == bool(normalized_location_lock_id):
        raise ValueError("Exactly one of location_ids or location_lock_id must be provided")

    if normalized_location_lock_id:
        try:
            location_lock_id_int = int(normalized_location_lock_id)
        except (TypeError, ValueError) as exc:
            raise ValueError("location_lock_id must be an integer") from exc
        locations = (
            session.query(Locations)
            .filter(Locations.location_lock_id == location_lock_id_int)
            .with_for_update()
            .all()
        )
        if not locations:
            raise ValueError(f"No locked locations found for location_lock_id {location_lock_id_int}")
    else:
        normalized_location_ids = _normalize_location_ids(location_ids)
        locations = _load_locations_for_update(session, normalized_location_ids)

    affected_location_ids: List[str] = []
    affected_location_lock_ids = set()
    for location in locations:
        _assert_location_row_consistent(location)
        if location.location_lock_id is None:
            continue
        affected_location_ids.append(str(location.id))
        affected_location_lock_ids.add(int(location.location_lock_id))
        location.location_lock_id = None

    if not affected_location_ids:
        raise ValueError("No locked locations found to unlock")

    from Web.engine.allocation.opportunities import register_allocation_opportunity
    register_allocation_opportunity(
        session, f"Location lock lifted on {', '.join(affected_location_ids[:5])}"
        + (f" and {len(affected_location_ids) - 5} more" if len(affected_location_ids) > 5 else ""),
        location_ids=affected_location_ids,
    )

    session.flush()

    released_location_lock_ids: List[int] = []
    for affected_location_lock_id in sorted(affected_location_lock_ids):
        released_location_lock_id = _release_location_lock_if_unused(session, affected_location_lock_id)
        if released_location_lock_id is not None:
            released_location_lock_ids.append(released_location_lock_id)

    if auto_commit:
        session.commit()
    else:
        session.flush()

    return {
        "location_ids": affected_location_ids,
        "released_location_lock_ids": released_location_lock_ids,
        "unlocked_count": len(affected_location_ids),
    }
