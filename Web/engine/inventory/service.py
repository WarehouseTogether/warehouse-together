from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime
from typing import Any, Optional, Dict, Iterable, List, Sequence, Set, Tuple

from sqlalchemy.orm import Session, joinedload
from sqlalchemy.exc import OperationalError
from sqlalchemy import and_, false as sa_false, func, or_, text, update

from Web.audit import push_audit_context, set_inventory_audit_action
from Web.database import db
from Web.models import (
    Allocations,
    Containers,
    GlobalSettings,
    Inventory,
    InventoryLots,
    Locations,
    LocationTypes,
    Products,
    Orderlines,
    Orders,
    Receipts,
    TaskDetail,
    TaskHeader,
    utc_now,
)
from Web.engine.reason_codes import (
    REASON_CODE_TYPE_ADJUSTMENT_NEGATIVE,
    REASON_CODE_TYPE_ADJUSTMENT_POSITIVE,
    validate_active_reason_code,
)
from Web.engine.ownership import (
    ensure_product_owner_alignment,
    ensure_single_owner_per_product_in_location,
    resolve_owner,
)
from Web.engine.location_lock import (
    assert_location_allows_in,
    assert_location_allows_out,
)
from Web.engine.quantities import whole_quantity as _require_whole_int
from Web.engine.inventory.locking import (
    _locked_rows,
    LockContentionError,
    lock_locations as _lock_move_locations,
    lock_lots,
    refresh_locked as _refresh_locked_query,
)
from Web.engine.inventory.retirement import retire_inventory_row, retire_inventory_rows
from Web.engine.inventory import serials as serial_rules
from Web.engine.inventory.traceability import (
    TRACEABILITY_UPDATE_UNSET,
    prepare_receipt_traceability,
    update_inventory_traceability as apply_inventory_traceability_update,
)


# Picked or packed (COMMITTED) units belong to the order: adjustments and
# counts never take them; ALLOCATED stock, task or not, is taken back.
from Web.engine.allocation_statuses import (  # noqa: E402  (re-exported)
    ACTIVE_ALLOCATION_STATUSES,
    ALLOCATED_STATUS,
    COMMITTED_STATUS,
)
# Units a picker reported missing: an active allocation with no order line,
# so the stock stays in its location but cannot be allocated. A committing
# count of the location releases it (see release_location_short_holds).
SHORT_HOLD_ALLOCATION_TYPE = "SHORT_HOLD"
DEALLOCATION_TARGET_STATUSES = {"RELEASED", "CANCELLED"}
TERMINAL_TASK_DETAIL_STATUSES = {"COMPLETE", "CANCELLED", "SHORT"}
CONTAINER_MOVE_POLICY_ALLOW_ALL = "allow_all_stock_moves"
CONTAINER_MOVE_POLICY_DISALLOW_ALLOCATED = "disallow_if_container_contains_allocated_stock"
CONTAINER_MOVE_ALLOCATION_POLICIES = {
    CONTAINER_MOVE_POLICY_ALLOW_ALL,
    CONTAINER_MOVE_POLICY_DISALLOW_ALLOCATED,
}
DEFAULT_CONTAINER_MOVE_ALLOCATION_POLICY = CONTAINER_MOVE_POLICY_DISALLOW_ALLOCATED
ADJUSTMENT_SELECTION_MODES = {"STRICT", "FIFO", "FEFO", "LIFO", "LEFO"}
ADJUSTMENT_RECONCILIATION_MODES = {"DIRECT", "SUSPEND"}
INVENTORY_ADJUSTMENT_SUSPENSE_SETTING_KEY = "inventory_adjustment_suspense_location_id"
CHANGE_TYPE_SUSPENSE_MOVE = "SUSPENSE_MOVE"
CHANGE_TYPE_RECONCILIATION_ADJUSTMENT = "RECONCILIATION_ADJUSTMENT"


def _normalize_change_value(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _normalize_selection_mode(selection_mode: Optional[str]) -> str:
    normalized = (selection_mode or "STRICT").strip().upper()
    if normalized not in ADJUSTMENT_SELECTION_MODES:
        raise ValueError(
            f"Invalid selection_mode '{selection_mode}'. Must be one of {sorted(ADJUSTMENT_SELECTION_MODES)}"
        )
    return normalized


def _normalize_reconciliation_mode(reconciliation_mode: Optional[str]) -> str:
    normalized = _normalize_change_value(reconciliation_mode)
    if normalized is None:
        raise ValueError("reconciliation_mode is required")

    normalized = normalized.upper()
    if normalized not in ADJUSTMENT_RECONCILIATION_MODES:
        raise ValueError(
            f"Invalid reconciliation_mode '{reconciliation_mode}'. Must be one of {sorted(ADJUSTMENT_RECONCILIATION_MODES)}"
        )
    return normalized


def _normalize_reason_code(reason_code: Optional[str]) -> Optional[str]:
    normalized = _normalize_change_value(reason_code)
    return normalized.upper() if normalized else None


def _coerce_adjustment_date(value: Any, field_name: str) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    normalized = _normalize_change_value(value)
    if normalized is None:
        return None
    try:
        return date.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError(f"{field_name} must be a valid ISO date (YYYY-MM-DD)") from exc


def _creation_sort_token(row: Inventory) -> Tuple[int, str, int]:
    creation_date = getattr(row, "creation_date", None)
    return (
        0 if creation_date is not None else 1,
        creation_date.isoformat() if creation_date is not None else "",
        int(getattr(row, "id", 0) or 0),
    )


def _expiry_sort_token(row: Inventory) -> Tuple[int, str]:
    expiry_date = getattr(row, "expiry_date", None)
    return (
        0 if expiry_date is not None else 1,
        expiry_date.isoformat() if expiry_date is not None else "",
    )


def get_inventory_adjustment_suspense_location(session: Optional[Session] = None) -> Optional[str]:
    session = session or db.session
    row = (
        session.query(GlobalSettings)
        .filter(GlobalSettings.key == INVENTORY_ADJUSTMENT_SUSPENSE_SETTING_KEY)
        .first()
    )
    return _normalize_change_value(getattr(row, "value", None))


def _validate_configured_suspense_location(
    session: Session,
    suspense_location_id: Optional[str],
) -> str:
    normalized_location_id = _normalize_change_value(suspense_location_id)
    if normalized_location_id is None:
        raise ValueError(
            "inventory_adjustment_suspense_location_id must be configured when reconciliation_mode is SUSPEND"
        )

    location = session.query(Locations.id).filter(Locations.id == normalized_location_id).scalar()
    if location is None:
        raise ValueError(
            f"Configured inventory_adjustment_suspense_location_id '{normalized_location_id}' was not found"
        )
    return normalized_location_id


def _derive_change_source(
    change_source: Optional[str],
    *,
    default_source: str,
    suffix: Optional[str] = None,
) -> str:
    base = _normalize_change_value(change_source) or default_source
    if suffix:
        suffix = suffix.strip(". ")
        if suffix and not base.endswith(f".{suffix}"):
            base = f"{base}.{suffix}"
    return base


def _normalize_deallocation_target(status: Optional[str]) -> str:
    target = (status or "RELEASED").strip().upper()
    if target not in DEALLOCATION_TARGET_STATUSES:
        raise ValueError(
            f"Invalid deallocation status '{status}'. Must be one of {sorted(DEALLOCATION_TARGET_STATUSES)}"
        )
    return target


def _normalize_container_move_policy(policy: Optional[str]) -> str:
    if policy is None:
        return DEFAULT_CONTAINER_MOVE_ALLOCATION_POLICY

    normalized = str(policy).strip().lower()
    direct_map = {
        CONTAINER_MOVE_POLICY_ALLOW_ALL: CONTAINER_MOVE_POLICY_ALLOW_ALL,
        CONTAINER_MOVE_POLICY_DISALLOW_ALLOCATED: CONTAINER_MOVE_POLICY_DISALLOW_ALLOCATED,
    }
    if normalized in direct_map:
        return direct_map[normalized]

    aliases = {
        "allow": CONTAINER_MOVE_POLICY_ALLOW_ALL,
        "allow_all": CONTAINER_MOVE_POLICY_ALLOW_ALL,
        "none": CONTAINER_MOVE_POLICY_ALLOW_ALL,
        "off": CONTAINER_MOVE_POLICY_ALLOW_ALL,
        "allocated": CONTAINER_MOVE_POLICY_DISALLOW_ALLOCATED,
        "allocated_only": CONTAINER_MOVE_POLICY_DISALLOW_ALLOCATED,
        "strict": CONTAINER_MOVE_POLICY_DISALLOW_ALLOCATED,
    }
    if normalized in aliases:
        return aliases[normalized]

    raise ValueError(
        f"Invalid allocation_policy '{policy}'. Must be one of {sorted(CONTAINER_MOVE_ALLOCATION_POLICIES)}"
    )


def _upsert_container(session: Session, container_id: str, *, touch_existing: bool = True) -> None:
    """
    Upsert a container record when moving inventory.
    If container exists, touch its updated_at. If not, create it.
    """
    if not container_id:
        return
    
    container = session.query(Containers).filter(Containers.id == container_id).first()
    if container:
        if touch_existing:
            container.updated_at = utc_now()
    else:
        # Create new container record
        new_container = Containers(
            id=container_id,
            created_at=utc_now()
        )
        session.add(new_container)


def _get_location(session: Session, location_id: str) -> Locations:
    location = session.query(Locations).filter(Locations.id == location_id).first()
    if location is None:
        raise ValueError("Location not found")
    return location


def _get_location_type(session: Session, location: Locations) -> LocationTypes:
    location_type = (
        session.query(LocationTypes)
        .filter(LocationTypes.id == location.location_type_id)
        .first()
    )
    if location_type is None:
        raise ValueError(f"Location {location.id} has unknown location type {location.location_type_id}")
    return location_type


def _ensure_negative_inventory_allowed(
    session: Session,
    *,
    location_id: str,
    error_prefix: Optional[str] = None,
) -> None:
    location = _get_location(session, location_id)
    location_type = _get_location_type(session, location)
    if bool(getattr(location_type, "allow_negative_inventory", False)):
        return

    prefix = (error_prefix or f"Location {location_id}").strip()
    raise ValueError(f"{prefix} does not allow negative inventory")


def _validate_reconciliation_location(session: Session) -> str:
    suspense_location_id = _validate_configured_suspense_location(
        session,
        get_inventory_adjustment_suspense_location(session),
    )
    _ensure_negative_inventory_allowed(
        session,
        location_id=suspense_location_id,
        error_prefix=(
            f"Configured inventory_adjustment_suspense_location_id '{suspense_location_id}'"
        ),
    )
    return suspense_location_id


def _sum_active_allocations(session: Session, inventory_id: int) -> int:
    return (
        session.query(func.coalesce(func.sum(Allocations.quantity), 0))
        .filter(
            Allocations.inventory_id == inventory_id,
            Allocations.status.in_(list(ACTIVE_ALLOCATION_STATUSES)),
        )
        .scalar()
        or 0
    )


def _inventory_merge_attributes_key(row: Inventory) -> Tuple[Tuple[str, object], ...]:
    return ()


def _inventory_quantity_sign_bucket(quantity: Optional[int]) -> int:
    return -1 if int(quantity or 0) < 0 else 1


def _inventory_adjustment_group_key(row: Inventory) -> Tuple[object, ...]:
    return (
        row.product_id,
        row.owner_id,
        row.location_id,
        row.container_id,
        row.receipt_id,
        row.lot_id,
        row.expiry_date,
        getattr(row, "condition_code", "GOOD"),
        getattr(row, "serial_number", None),
    )


def _resolve_effective_ordering_mode(rows: List[Inventory], selection_mode: str) -> str:
    if selection_mode == "FEFO" and not any(getattr(row, "expiry_date", None) is not None for row in rows):
        return "FIFO"
    if selection_mode == "LEFO" and not any(getattr(row, "expiry_date", None) is not None for row in rows):
        return "LIFO"
    return selection_mode


def _sort_rows_for_selection(rows: List[Inventory], selection_mode: str) -> List[Inventory]:
    effective_mode = _resolve_effective_ordering_mode(rows, selection_mode)
    reverse = effective_mode in {"LIFO", "LEFO"}
    return sorted(rows, key=_creation_sort_token, reverse=reverse)


def _group_rows_for_adjustment(rows: List[Inventory], selection_mode: str) -> Tuple[List[Dict[str, object]], str]:
    if not rows:
        return [], _resolve_effective_ordering_mode(rows, selection_mode)

    groups: Dict[Tuple[object, ...], List[Inventory]] = {}
    for row in rows:
        groups.setdefault(_inventory_adjustment_group_key(row), []).append(row)

    if selection_mode == "STRICT" and len(groups) > 1:
        raise ValueError("Inventory selector matched multiple stock layers")

    effective_mode = _resolve_effective_ordering_mode(rows, selection_mode)
    entries: List[Dict[str, object]] = []
    for key, group_rows in groups.items():
        ordered_rows = _sort_rows_for_selection(group_rows, effective_mode)
        entries.append(
            {
                "key": key,
                "rows": ordered_rows,
                "first_row": ordered_rows[0],
            }
        )

    def sort_key(entry: Dict[str, object]) -> Tuple[object, ...]:
        first_row = entry["first_row"]
        if effective_mode in {"FEFO", "LEFO"}:
            return _expiry_sort_token(first_row) + _creation_sort_token(first_row)
        return _creation_sort_token(first_row)

    entries.sort(key=sort_key, reverse=effective_mode in {"LIFO", "LEFO"})
    return entries, effective_mode


def _validate_adjustment_snapshot(
    entries: List[Dict[str, object]],
    *,
    inventory_id: Optional[int],
    expected_quantity: Optional[int],
) -> None:
    """Reject an adjustment when its exact inventory-row snapshot is stale."""
    if expected_quantity is None:
        return
    if inventory_id is None:
        raise ValueError("inventory_id is required when expected_quantity is supplied")

    selected_row = next(
        (
            row
            for entry in entries
            for row in entry.get("rows", [])
            if int(row.id) == int(inventory_id)
        ),
        None,
    )
    if selected_row is None:
        raise ValueError(
            "The selected stock layer no longer matches the adjustment details; refresh and try again"
        )
    if int(selected_row.quantity or 0) != _require_whole_int(
        expected_quantity,
        "expected_quantity",
    ):
        raise ValueError(
            "The selected stock layer quantity changed after the page was loaded; refresh and try again"
        )


def _validate_adjustment_scope_snapshot(
    session: Session,
    *,
    expected_scope_quantity: Optional[int],
    product: Products,
    owner_id: str,
    location_id: str,
    container_id: Optional[str],
    receipt_id: Optional[str],
    lot_code: Optional[str],
    expiry_date: Optional[date],
    condition_code: str,
) -> None:
    """Reject a count-derived adjustment when the scope's stock moved since it was read.

    A counted quantity is posted as a difference against the on-hand the
    caller saw; if a pick or move changed that scope in between, applying
    the stale difference would leave the wrong quantity.
    """
    if expected_scope_quantity is None:
        return
    expected = _require_whole_int(expected_scope_quantity, "expected_scope_quantity")
    query = (
        session.query(Inventory)
        .with_for_update()
        .filter(
            Inventory.product_id == product.id,
            Inventory.owner_id == owner_id,
            Inventory.location_id == location_id,
            Inventory.condition_code == condition_code,
        )
    )
    if container_id is not None:
        query = query.filter(Inventory.container_id == container_id)
    else:
        query = query.filter(Inventory.container_id.is_(None))
    if receipt_id is not None:
        query = query.filter(Inventory.receipt_id == receipt_id)
    if lot_code is not None:
        lot_id = session.query(InventoryLots.id).filter_by(
            product_id=product.id, owner_id=owner_id, lot_code=lot_code,
        ).scalar()
        if lot_id is None:
            query = query.filter(sa_false())
        else:
            query = query.filter(Inventory.lot_id == lot_id)
    if expiry_date is not None:
        query = query.filter(Inventory.expiry_date == expiry_date)
    current = sum(int(row.quantity or 0) for row in _refresh_locked_query(query).all())
    if current != expected:
        raise ValueError(
            f"Stock changed since it was counted: expected {expected} on hand, now {current}; "
            "recount and try again"
        )


def _resolve_requested_owner_id(rows: List[Inventory], requested_owner_id: Optional[str]) -> str:
    distinct_owner_ids = {
        str(getattr(row, "owner_id", "") or "").strip()
        for row in rows
        if getattr(row, "owner_id", None) is not None
    }
    distinct_owner_ids.discard("")

    normalized_requested_owner_id = _normalize_change_value(requested_owner_id)
    if normalized_requested_owner_id:
        if normalized_requested_owner_id not in distinct_owner_ids:
            raise ValueError(
                f"No inventory found for owner {normalized_requested_owner_id} at the requested source scope"
            )
        return normalized_requested_owner_id

    if not distinct_owner_ids:
        raise ValueError("Inventory rows do not have an owner_id")
    if len(distinct_owner_ids) > 1:
        raise ValueError("Multiple owners hold this product in the source location; owner_id is required")
    return next(iter(distinct_owner_ids))


def _validate_destination_owner_scope(
    session: Session,
    rows: List[Inventory],
    to_location_id: str,
    *,
    exclude_inventory_ids: Optional[List[int]] = None,
) -> None:
    owner_by_product: Dict[str, str] = {}
    for row in rows:
        product_key = str(getattr(row, "product_id", "") or "")
        owner_key = str(getattr(row, "owner_id", "") or "")
        existing_owner = owner_by_product.get(product_key)
        if existing_owner is not None and existing_owner != owner_key:
            raise ValueError(
                f"Cannot place product {product_key} for multiple owners into location {to_location_id}"
            )
        owner_by_product[product_key] = owner_key

    for product_id, owner_id in owner_by_product.items():
        ensure_single_owner_per_product_in_location(
            location_id=to_location_id,
            product_id=product_id,
            owner_id=owner_id,
            exclude_inventory_ids=exclude_inventory_ids,
            session=session,
        )


def _validate_negative_rows_can_move_to_location(
    session: Session,
    rows: List[Inventory],
    *,
    to_location_id: str,
) -> None:
    if not any(int(getattr(row, "quantity", 0) or 0) < 0 for row in rows):
        return
    _ensure_negative_inventory_allowed(
        session,
        location_id=to_location_id,
        error_prefix=f"Destination location {to_location_id}",
    )


def _get_product(session: Session, product_id: str) -> Products:
    product = session.query(Products).filter(Products.id == product_id).first()
    if product is None:
        raise ValueError("Product not found")
    return product


def _validate_active_reason_code(
    session: Session,
    reason_code: Optional[str],
    *,
    type_code: Optional[str] = None,
) -> str:
    return validate_active_reason_code(session, reason_code, type_code=type_code)


def _validate_receipt_reference(
    session: Session,
    receipt_id: Optional[str],
    *,
    product_id: str,
    owner_id: str,
) -> Optional[str]:
    normalized_receipt_id = _normalize_change_value(receipt_id)
    if normalized_receipt_id is None:
        return None

    receipt = session.query(Receipts).filter(Receipts.id == normalized_receipt_id).first()
    if receipt is None:
        raise ValueError(f"Receipt {normalized_receipt_id} not found")
    if str(receipt.product_id) != str(product_id):
        raise ValueError(f"Receipt {normalized_receipt_id} does not belong to product {product_id}")
    if str(receipt.owner_id) != str(owner_id):
        raise ValueError(f"Receipt {normalized_receipt_id} does not belong to owner {owner_id}")
    return normalized_receipt_id


def _validate_adjustment_traceability_inputs(
    product: Products,
    *,
    lot_code: Optional[str],
    expiry_date: Any,
    lot_attributes: Optional[Dict[str, Any]],
) -> Tuple[Optional[str], Optional[date]]:
    normalized_lot_code = _normalize_change_value(lot_code)
    normalized_expiry_date = _coerce_adjustment_date(expiry_date, "expiry_date")

    if not isinstance(lot_attributes or {}, dict):
        raise ValueError("lot_attributes must be an object")

    if bool(getattr(product, "lot_tracked", False)):
        if normalized_lot_code is None:
            raise ValueError("lot_code is required for this product")
    else:
        if normalized_lot_code is not None:
            raise ValueError("lot_code is not tracked for this product")
        if lot_attributes:
            raise ValueError("lot_attributes are only allowed for lot-tracked products")

    if bool(getattr(product, "expiry_tracked", False)):
        if normalized_expiry_date is None:
            raise ValueError("expiry_date is required for this product")
    elif normalized_expiry_date is not None:
        raise ValueError("expiry_date is not tracked for this product")

    return normalized_lot_code, normalized_expiry_date


def _validate_adjustment_receipt_requirement(
    product: Products,
    *,
    receipt_id: Optional[str],
) -> None:
    if bool(getattr(product, "receipt_tracked", False)) and receipt_id is None:
        raise ValueError("receipt_id is required for this product")


def _select_adjustment_groups(
    session: Session,
    *,
    product: Products,
    owner_id: str,
    location_id: str,
    inventory_id: Optional[int],
    container_id: Optional[str],
    receipt_id: Optional[str],
    lot_code: Optional[str],
    expiry_date: Optional[date],
    selection_mode: str,
    match_container: bool = True,
    condition_code: str = "GOOD",
) -> Tuple[List[Dict[str, object]], str]:
    _get_location(session, location_id)

    query = (
        session.query(Inventory)
        .with_for_update()
        .filter(
            Inventory.product_id == product.id,
            Inventory.owner_id == owner_id,
            Inventory.location_id == location_id,
            Inventory.condition_code == condition_code,
            # Bare quantities never take stock from serial lines.
            Inventory.serial_number.is_(None),
        )
        .order_by(Inventory.creation_date.asc(), Inventory.id.asc())
    )
    if inventory_id is not None:
        query = query.filter(Inventory.id == inventory_id)
    if match_container:
        if container_id is not None:
            query = query.filter(Inventory.container_id == container_id)
        else:
            query = query.filter(Inventory.container_id.is_(None))
    if receipt_id is not None:
        query = query.filter(Inventory.receipt_id == receipt_id)

    if bool(getattr(product, "lot_tracked", False)):
        lot_row = (
            session.query(InventoryLots)
            .filter(
                InventoryLots.owner_id == owner_id,
                InventoryLots.product_id == product.id,
                InventoryLots.lot_code == lot_code,
            )
            .first()
        )
        if lot_row is None:
            return [], _resolve_effective_ordering_mode([], selection_mode)
        query = query.filter(Inventory.lot_id == lot_row.id)
    else:
        query = query.filter(Inventory.lot_id.is_(None))

    if bool(getattr(product, "expiry_tracked", False)):
        query = query.filter(Inventory.expiry_date == expiry_date)
    else:
        query = query.filter(Inventory.expiry_date.is_(None))

    rows = _refresh_locked_query(query).all()
    return _group_rows_for_adjustment(rows, selection_mode)


def _select_reconciliation_restore_groups(
    session: Session,
    *,
    product: Products,
    owner_id: str,
    location_id: str,
    suspense_location_id: str,
    inventory_id: Optional[int],
    container_id: Optional[str],
    receipt_id: Optional[str],
    lot_code: Optional[str],
    expiry_date: Optional[date],
    selection_mode: str,
    condition_code: str = "GOOD",
) -> Tuple[List[Dict[str, object]], List[Dict[str, object]], str]:
    _get_location(session, location_id)
    _get_location(session, suspense_location_id)

    shared_filters = [
        Inventory.product_id == product.id,
        Inventory.owner_id == owner_id,
        Inventory.condition_code == condition_code,
        # Reconciliation by quantity never takes stock from serial lines.
        Inventory.serial_number.is_(None),
    ]
    if receipt_id is not None:
        shared_filters.append(Inventory.receipt_id == receipt_id)

    if bool(getattr(product, "lot_tracked", False)):
        lot_row = (
            session.query(InventoryLots)
            .filter(
                InventoryLots.owner_id == owner_id,
                InventoryLots.product_id == product.id,
                InventoryLots.lot_code == lot_code,
            )
            .first()
        )
        if lot_row is None:
            return [], [], _resolve_effective_ordering_mode([], selection_mode)
        shared_filters.append(Inventory.lot_id == lot_row.id)
    else:
        shared_filters.append(Inventory.lot_id.is_(None))

    if bool(getattr(product, "expiry_tracked", False)):
        shared_filters.append(Inventory.expiry_date == expiry_date)
    else:
        shared_filters.append(Inventory.expiry_date.is_(None))

    target_filters = [Inventory.location_id == location_id]
    if inventory_id is not None:
        target_filters.append(Inventory.id == inventory_id)
    if container_id is not None:
        target_filters.append(Inventory.container_id == container_id)
    else:
        target_filters.append(Inventory.container_id.is_(None))

    rows = (
        session.query(Inventory)
        .with_for_update()
        .filter(
            *shared_filters,
            or_(
                and_(*target_filters),
                Inventory.location_id == suspense_location_id,
            ),
        )
        .order_by(Inventory.location_id.asc(), Inventory.creation_date.asc(), Inventory.id.asc())
        .populate_existing()
        .all()
    )

    target_rows = [row for row in rows if str(getattr(row, "location_id", "")) == str(location_id)]
    suspense_rows = [row for row in rows if str(getattr(row, "location_id", "")) == str(suspense_location_id)]
    target_entries, target_mode = _group_rows_for_adjustment(target_rows, selection_mode)
    suspense_entries, suspense_mode = _group_rows_for_adjustment(suspense_rows, selection_mode)
    effective_mode = suspense_mode if suspense_entries else target_mode
    return target_entries, suspense_entries, effective_mode


def _explode_if_required(
    session: Session, inventory_row: Inventory, dest_location: Locations, *, batch: Optional[Dict[str, Any]] = None,
) -> None:
    if _destination_explodes(session, dest_location, batch=batch):
        inventory_row.container_id = None  # Clear the FK field


def _destination_explodes(
    session: Session, dest_location: Locations, *, batch: Optional[Dict[str, Any]] = None,
) -> bool:
    """Whether stock moved into ``dest_location`` leaves its container."""
    cache = batch["explode"] if batch is not None else {}
    explode = cache.get(dest_location.location_type_id)
    if explode is None:
        dest_type = (
            session.query(LocationTypes)
            .filter(LocationTypes.id == dest_location.location_type_id)
            .first()
        )
        explode = cache[dest_location.location_type_id] = bool(dest_type and dest_type.explode_container)
    return explode


def _create_split_from_row(
    session: Session,
    source: Inventory,
    qty_to_move: int,
    to_location_id: str,
    to_container: Optional[str],
    *,
    serial_number: Optional[str] = None,
) -> Inventory:
    # Copying every column would duplicate the serial; serial lines move whole.
    if source.serial_number is not None:
        raise ValueError(f"Serial line {source.serial_number} cannot be split; move the whole line")
    if serial_number is not None and int(qty_to_move) != 1:
        raise ValueError("A serial can be stamped onto one unit only")
    # The source inventory lock is already held: never wait for a lot editor
    # that holds the lot and is waiting for this stock row.
    lock_lots(session, [source.lot_id], nowait=True)
    # Copy fields except SQLAlchemy state & id
    data = {column.key: getattr(source, column.key) for column in Inventory.__table__.columns if column.key != "id"}
    data["location_id"] = to_location_id
    data["quantity"] = qty_to_move
    data["container_id"] = to_container  # Use the FK field
    data["last_moved"] = utc_now()
    # Set before the row is saved so the audit trigger records the serial arriving.
    data["serial_number"] = serial_number
    new_row = Inventory(**data)
    if getattr(new_row, "id", None) is None:
        bind = session.get_bind()
        if bind is not None and bind.dialect.name == "postgresql":
            new_row.id = session.execute(
                text("select nextval(pg_get_serial_sequence('wms.inventory', 'id'))")
            ).scalar()
    session.add(new_row)
    # Reduce source row
    source.quantity -= qty_to_move
    return new_row


def _move_quantity_from_group_entries(
    session: Session,
    *,
    entries: List[Dict[str, object]],
    to_location_id: str,
    quantity: int,
    to_container: Optional[str] = None,
    preserve_container_when_none: bool = True,
    allow_partial: bool = False,
) -> Dict[str, object]:
    if quantity <= 0:
        return {
            "moved_quantity": 0,
            "remaining_quantity": 0,
            "source_inventory_ids": [],
            "destination_inventory_ids": [],
        }

    dest_location = _get_location(session, to_location_id)
    candidate_rows = [row for entry in entries for row in entry["rows"]]
    if candidate_rows:
        source_location_id = str(candidate_rows[0].location_id)
        if source_location_id != str(to_location_id):
            _validate_destination_owner_scope(
                session,
                candidate_rows,
                to_location_id,
                exclude_inventory_ids=[int(row.id) for row in candidate_rows if getattr(row, "id", None) is not None],
            )

    remaining = int(quantity)
    moved_quantity = 0
    source_inventory_ids: List[int] = []
    destination_inventory_ids: List[int] = []
    moved_rows: List[Inventory] = []
    previous_containers: Dict[int, Optional[str]] = {}

    for entry in entries:
        for row in entry["rows"]:
            if remaining <= 0:
                break

            active_alloc_qty = _sum_active_allocations(session, row.id)
            available = max(0, int(row.quantity) - int(active_alloc_qty))
            if available <= 0:
                continue

            move_qty = min(available, remaining)
            destination_container_id = (
                row.container_id
                if to_container is None and preserve_container_when_none
                else to_container
            )

            if move_qty == int(row.quantity) and active_alloc_qty == 0:
                previous_containers[int(row.id)] = row.container_id
                moved_rows.append(row)
                row.location_id = to_location_id
                row.last_moved = utc_now()
                row.container_id = destination_container_id
                _explode_if_required(session, row, dest_location)
                destination_inventory_ids.append(int(row.id))
            else:
                new_row = _create_split_from_row(
                    session,
                    row,
                    move_qty,
                    to_location_id,
                    destination_container_id,
                )
                _explode_if_required(session, new_row, dest_location)
                session.flush()
                destination_inventory_ids.append(int(new_row.id))

            source_inventory_ids.append(int(row.id))
            moved_quantity += move_qty
            remaining -= move_qty

        if remaining <= 0:
            break

    if remaining > 0 and not allow_partial:
        raise ValueError("Not enough unallocated inventory available to move the requested quantity")

    serial_rules.clear_unpicked_serials(session, moved_rows, previous_containers=previous_containers)

    if to_container:
        _upsert_container(session, to_container)

    return {
        "moved_quantity": moved_quantity,
        "remaining_quantity": remaining,
        "source_inventory_ids": list(dict.fromkeys(source_inventory_ids)),
        "destination_inventory_ids": list(dict.fromkeys(destination_inventory_ids)),
    }


def _retire_if_empty(session: Session, row: Inventory) -> None:
    """An adjustment that leaves a line at zero retires it.

    A zero-quantity line left in the location would still count as stock
    there: it blocks another owner's stock of the product and makes an empty
    trolley or tote look occupied.
    """
    if int(row.quantity or 0) != 0:
        return
    session.flush()
    retire_inventory_row(session, row)


def _apply_negative_adjustment_to_group_entries(
    session: Session,
    *,
    entries: List[Dict[str, object]],
    quantity: int,
) -> Dict[str, object]:
    remaining = int(quantity)
    affected_inventory_ids: List[int] = []

    for entry in entries:
        for row in entry["rows"]:
            if remaining <= 0:
                break

            active_alloc_qty = _sum_active_allocations(session, row.id)
            available = max(0, int(row.quantity) - int(active_alloc_qty))
            if available <= 0:
                continue

            reduce_qty = min(available, remaining)
            row.quantity = int(row.quantity) - reduce_qty
            row.last_moved = utc_now()
            affected_inventory_ids.append(int(row.id))
            remaining -= reduce_qty
            _retire_if_empty(session, row)

        if remaining <= 0:
            break

    if remaining > 0:
        raise ValueError("Cannot reduce allocated quantity; requested adjustment exceeds unallocated amount")

    return {
        "adjusted_quantity": int(quantity),
        "affected_inventory_ids": list(dict.fromkeys(affected_inventory_ids)),
    }


def _find_adjustment_target_row(
    entries: List[Dict[str, object]],
    *,
    prefer_negative: bool,
) -> Optional[Inventory]:
    for entry in entries:
        for row in entry["rows"]:
            quantity = int(getattr(row, "quantity", 0) or 0)
            if prefer_negative and quantity < 0:
                return row
            if not prefer_negative and quantity >= 0:
                return row
    return None


def _build_adjustment_row(
    session: Session,
    *,
    product: Products,
    owner_id: str,
    location_id: str,
    quantity: int,
    container_id: Optional[str],
    receipt_id: Optional[str],
    lot_code: Optional[str],
    expiry_date: Optional[date],
    lot_attributes: Optional[Dict[str, Any]],
    condition_code: str = "GOOD",
    serial_number: Optional[str] = None,
) -> Inventory:
    traceability = prepare_receipt_traceability(
        session,
        product,
        owner_id=owner_id,
        lot=(
            {
                "lot_code": lot_code,
                "attributes": lot_attributes or {},
            }
            if bool(getattr(product, "lot_tracked", False))
            else None
        ),
        expiry_date=expiry_date,
    )

    if container_id:
        _upsert_container(session, container_id)

    new_row = Inventory(
        product_id=product.id,
        owner_id=owner_id,
        location_id=location_id,
        quantity=int(quantity),
        condition_code=condition_code,
        lot_id=traceability["lot"].id if traceability["lot"] is not None else None,
        expiry_date=traceability["expiry_date"],
        receipt_id=receipt_id,
        container_id=container_id,
        serial_number=serial_number,
        creation_date=utc_now(),
        last_moved=utc_now(),
    )
    session.add(new_row)
    session.flush()
    return new_row


def _apply_positive_adjustment(
    session: Session,
    *,
    product: Products,
    owner_id: str,
    location_id: str,
    quantity: int,
    entries: List[Dict[str, object]],
    inventory_id: Optional[int],
    container_id: Optional[str],
    receipt_id: Optional[str],
    lot_code: Optional[str],
    expiry_date: Optional[date],
    lot_attributes: Optional[Dict[str, Any]],
    condition_code: str = "GOOD",
) -> Dict[str, object]:
    if quantity <= 0:
        return {
            "adjusted_quantity": 0,
            "affected_inventory_ids": [],
        }

    if entries:
        target_row = _find_adjustment_target_row(entries, prefer_negative=False) or entries[0]["rows"][0]
        target_row.quantity = int(target_row.quantity) + int(quantity)
        target_row.last_moved = utc_now()
        affected_id = int(target_row.id)
        _retire_if_empty(session, target_row)
        return {
            "adjusted_quantity": int(quantity),
            "affected_inventory_ids": [affected_id],
        }

    if inventory_id is not None:
        raise ValueError("No inventory found matching inventory_id and selector")

    ensure_single_owner_per_product_in_location(
        location_id=location_id,
        product_id=product.id,
        owner_id=owner_id,
        session=session,
    )

    new_row = _build_adjustment_row(
        session,
        condition_code=condition_code,
        product=product,
        owner_id=owner_id,
        location_id=location_id,
        quantity=int(quantity),
        container_id=container_id,
        receipt_id=receipt_id,
        lot_code=lot_code,
        expiry_date=expiry_date,
        lot_attributes=lot_attributes,
    )

    return {
        "adjusted_quantity": int(quantity),
        "affected_inventory_ids": [int(new_row.id)],
    }


def _apply_negative_reconciliation_remainder(
    session: Session,
    *,
    product: Products,
    owner_id: str,
    location_id: str,
    quantity: int,
    entries: List[Dict[str, object]],
    receipt_id: Optional[str],
    lot_code: Optional[str],
    expiry_date: Optional[date],
    lot_attributes: Optional[Dict[str, Any]],
    condition_code: str = "GOOD",
) -> Dict[str, object]:
    if quantity <= 0:
        return {
            "adjusted_quantity": 0,
            "affected_inventory_ids": [],
        }

    target_row = _find_adjustment_target_row(entries, prefer_negative=True)
    if target_row is not None:
        target_row.quantity = int(target_row.quantity) - int(quantity)
        target_row.last_moved = utc_now()
        affected_id = int(target_row.id)
        _retire_if_empty(session, target_row)
        return {
            "adjusted_quantity": int(quantity),
            "affected_inventory_ids": [affected_id],
        }

    new_row = _build_adjustment_row(
        session,
        condition_code=condition_code,
        product=product,
        owner_id=owner_id,
        location_id=location_id,
        quantity=-int(quantity),
        container_id=None,
        receipt_id=receipt_id,
        lot_code=lot_code,
        expiry_date=expiry_date,
        lot_attributes=lot_attributes,
    )
    return {
        "adjusted_quantity": int(quantity),
        "affected_inventory_ids": [int(new_row.id)],
    }


def _collect_descendant_container_ids(session: Session, root_container_id: str, *, nowait: bool = False) -> List[str]:
    """
    Return all descendant container IDs for a given parent container ID.
    Includes children, grandchildren, etc. Excludes the root itself.
    """
    # Locking each parent row prevents a concurrent FK-backed child insert from
    # changing hierarchy membership while the move is collecting descendants.
    lock_options = {"nowait": True} if nowait else {}
    root_query = _refresh_locked_query(
        session.query(Containers.id).with_for_update(**lock_options)
    )
    root_query.filter(Containers.id == root_container_id).order_by(Containers.id).all()
    descendants: List[str] = []
    visited = {root_container_id}
    frontier = [root_container_id]

    while frontier:
        child_query = _refresh_locked_query(
            session.query(Containers.id).with_for_update(**lock_options)
        )
        child_rows = child_query.filter(
            Containers.parent_container_id.in_(frontier)
        ).order_by(Containers.id).all()
        next_frontier: List[str] = []
        for (child_id,) in child_rows:
            if child_id in visited:
                continue
            visited.add(child_id)
            descendants.append(child_id)
            next_frontier.append(child_id)
        frontier = next_frontier

    return descendants


def _lock_container_contents(
    session: Session, container_ids: Iterable[Optional[str]], *, nowait: bool = False,
) -> Dict[str, Set[str]]:
    """Serialize content writers with moves/dispatch, including empty nested cartons.

    Discover ancestors first, lock roots downward, then recheck the discovered
    edges. Callers already holding stock/location locks must use nowait.
    """
    roots = set()
    parents = {}
    for container_id in sorted({str(cid) for cid in container_ids if cid}):
        current_id = container_id
        visited = set()
        while current_id:
            if current_id in visited:
                raise ValueError("Cycle detected in container hierarchy")
            visited.add(current_id)
            row = _refresh_locked_query(session.query(Containers)).filter(Containers.id == current_id).first()
            if row is None:
                raise ValueError(f"Container {current_id} not found")
            parents[current_id] = row.parent_container_id
            if not row.parent_container_id:
                roots.add(current_id)
            current_id = row.parent_container_id

    hierarchies = {}
    locked_ids = set()
    try:
        for root_id in sorted(roots):
            hierarchies[root_id] = {root_id, *_collect_descendant_container_ids(session, root_id, nowait=nowait)}
            locked_ids.update(hierarchies[root_id])
        for container_id, expected_parent in parents.items():
            row = _refresh_locked_query(session.query(Containers)).filter(Containers.id == container_id).first()
            if container_id not in locked_ids or row is None or row.parent_container_id != expected_parent:
                raise ValueError("The container hierarchy changed; refresh and try again")
        # The hierarchy locks also serialize this check with directed loading.
        from Web.engine.journeys.service import assert_container_not_loaded_on_journey
        for root_id in sorted(roots):
            assert_container_not_loaded_on_journey(root_id, nowait=nowait)
    except OperationalError as exc:
        if getattr(exc.orig, "pgcode", None) != "55P03":
            raise
        session.rollback()
        raise LockContentionError("Container is being changed by another operation; refresh and try again") from exc
    return hierarchies


def _validate_container_contents_colocated(session: Session, hierarchies: Dict[str, Set[str]]) -> None:
    """Validate the resulting contents while the hierarchy locks are held."""
    if not hierarchies:
        return
    session.flush()
    for container_ids in hierarchies.values():
        locations = (
            session.query(Inventory.location_id)
            .filter(Inventory.container_id.in_(sorted(container_ids)), Inventory.quantity != 0)
            .distinct().all()
        )
        if len(locations) > 1:
            raise ValueError(
                "Move would split a container hierarchy across locations; "
                "use a different container or move the whole container"
            )


def assert_container_attachment_colocated(
    session: Session, container_id: str, parent_id: Optional[str]
) -> None:
    """Require one physical location across the proposed container hierarchy.

    Empty containers inherit their hierarchy's location, so inspect inventory in
    both subtrees and the proposed parent's ancestors, rather than only stock
    held directly by the two containers.
    """
    if not parent_id:
        return

    root_id = parent_id
    visited = {container_id}
    parent_chain = {}
    while root_id:
        if root_id in visited:
            raise ValueError("Cycle detected in container hierarchy")
        visited.add(root_id)
        # Discover ancestors without locks, then lock from the root downward,
        # matching move_container. Locking a nested parent first can deadlock
        # against a root move that already holds the root and needs that child.
        parent = _refresh_locked_query(
            session.query(Containers)
        ).filter(Containers.id == root_id).first()
        if parent is None:
            raise ValueError("Parent container does not exist")
        parent_chain[root_id] = parent.parent_container_id
        if not parent.parent_container_id:
            break
        root_id = parent.parent_container_id

    container_ids = {root_id, *_collect_descendant_container_ids(session, root_id)}
    if container_id not in container_ids:
        container_ids.add(container_id)
        container_ids.update(_collect_descendant_container_ids(session, container_id))
    for ancestor_id, expected_parent_id in parent_chain.items():
        ancestor = _refresh_locked_query(
            session.query(Containers).with_for_update()
        ).filter(Containers.id == ancestor_id).first()
        if ancestor is None or ancestor.parent_container_id != expected_parent_id:
            raise ValueError("The container hierarchy changed during attachment; refresh and try again")
    inventory_rows = _refresh_locked_query(
        session.query(Inventory).with_for_update()
    ).filter(Inventory.container_id.in_(sorted(container_ids))).order_by(Inventory.id).all()
    locations = {row.location_id for row in inventory_rows if int(row.quantity or 0) > 0}
    if len(locations) > 1:
        raise ValueError(
            "Parent and child container hierarchies must be in the same location before attachment"
        )


def _revalidate_locked_container_hierarchy(
    session: Session,
    root_container_id: str,
    container_ids: List[str],
) -> None:
    """Re-read the locked hierarchy and reject any membership drift."""
    hierarchy_query = _refresh_locked_query(
        session.query(Containers)
        .filter(Containers.id.in_(container_ids))
        .order_by(Containers.id)
        .with_for_update()
    )
    rows = hierarchy_query.all()
    by_id = {str(row.id): row for row in rows}
    expected_ids = {str(container_id) for container_id in container_ids}
    if set(by_id) != expected_ids or str(root_container_id) not in by_id:
        raise ValueError("The container hierarchy changed during the move; refresh and try again")
    if by_id[str(root_container_id)].parent_container_id is not None:
        raise ValueError("The selected container is no longer a root; refresh and try again")

    reachable = {str(root_container_id)}
    while True:
        added = {
            container_id
            for container_id, row in by_id.items()
            if str(row.parent_container_id or "") in reachable
        } - reachable
        if not added:
            break
        reachable.update(added)
    if reachable != expected_ids:
        raise ValueError("The container hierarchy changed during the move; refresh and try again")


def _get_active_allocation_status_counts(session: Session, container_ids: List[str]) -> Dict[str, int]:
    allocation_query = _refresh_locked_query(
        session.query(Allocations)
        .join(Inventory, Allocations.inventory_id == Inventory.id)
        .filter(
            Inventory.container_id.in_(container_ids),
            Allocations.status.in_(list(ACTIVE_ALLOCATION_STATUSES)),
        )
        .order_by(Allocations.id)
        .with_for_update(of=Allocations)
    )
    rows = allocation_query.all()

    counts = {ALLOCATED_STATUS: 0, COMMITTED_STATUS: 0}
    for allocation in rows:
        key = str(allocation.status or "").upper()
        if key in counts:
            counts[key] += 1
    return counts


def _validate_container_move_snapshot(
    rows: List[Inventory],
    *,
    expected_source_location_id: Optional[str] = None,
    expected_inventory_ids: Optional[str] = None,
    expected_total_quantity: Optional[int] = None,
) -> None:
    """Reject a container move when the page snapshot is no longer current."""
    if expected_source_location_id is not None:
        current_locations = sorted({str(row.location_id) for row in rows})
        if current_locations != [str(expected_source_location_id)]:
            raise ValueError(
                "The container location changed after the page was loaded; refresh and try again"
            )

    if expected_inventory_ids is not None:
        current_inventory_ids = ",".join(str(row.id) for row in sorted(rows, key=lambda row: int(row.id)))
        normalized_expected_ids = ",".join(
            sorted(
                (part.strip() for part in str(expected_inventory_ids).split(",") if part.strip()),
                key=int,
            )
        )
        if current_inventory_ids != normalized_expected_ids:
            raise ValueError(
                "The container contents changed after the page was loaded; refresh and try again"
            )

    if expected_total_quantity is not None:
        current_total_quantity = sum(int(row.quantity or 0) for row in rows)
        if current_total_quantity != _require_whole_int(
            expected_total_quantity,
            "expected_total_quantity",
        ):
            raise ValueError(
                "The container quantity changed after the page was loaded; refresh and try again"
            )


def move_loose(
    from_location_id: str,
    product_id: str,
    to_location_id: str,
    quantity_to_move: int,
    owner_id: Optional[str] = None,
    from_container: Optional[str] = None,
    to_container: Optional[str] = None,
    change_source: Optional[str] = None,
    reason_code: Optional[str] = None,
    auto_commit: bool = True,
    inventory_id: Optional[int] = None,
    expected_quantity: Optional[int] = None,
    expected_available_quantity: Optional[int] = None,
    expected_receipt_id: Optional[str] = None,
    expected_lot_id: Optional[str] = None,
    require_fulfillable: bool = False,
    match_layer: bool = False,
    lot_id: Optional[int] = None,
    expiry_date: Any = None,
    condition_code: Optional[str] = None,
    merge_after_move: bool = False,
) -> Dict:
    """
    Move only UNALLOCATED quantity from one location to another.

    - Locks source inventory rows (FOR UPDATE)
    - Can target one exact stock layer by inventory ID and reject stale quantities
    - With ``match_layer``, takes only rows of the named lot, expiry and
      condition (``None`` lot or expiry means rows without one), so a move
      of one lot never takes another lot that happens to be older
    - Computes available = quantity - sum(active allocations)
    - Moves up to requested quantity across rows, never touching allocated portions
    - Splits rows when needed; if an entire row has no allocations and is fully moved, it may be updated in place
    - Applies destination explode_container rule
    - Commits atomically when ``auto_commit`` is true
    - Performs allocation-aware merges in the same transaction
    """
    from Web.engine.allocation.opportunities import register_allocation_opportunity
    register_allocation_opportunity(db.session, f"Stock moved into {to_location_id}", location_ids=[to_location_id])
    session = db.session
    operation_source = _derive_change_source(
        change_source,
        default_source="engine.inventory.move_loose",
    )
    set_inventory_audit_action(
        session,
        change_type="MOVE",
        change_source=operation_source,
        reason_code=reason_code,
    )
    requested_quantity = _require_whole_int(quantity_to_move, "quantity_to_move")
    if requested_quantity <= 0:
        raise ValueError("quantity_to_move must be > 0")

    try:
        if to_container:
            _upsert_container(session, to_container, touch_existing=False)
            session.flush()
        container_hierarchies = _lock_container_contents(session, [from_container, to_container], nowait=True)
        locked_locations = _lock_move_locations(session, [from_location_id, to_location_id])
        dest_location = locked_locations[str(to_location_id)]
        if str(from_location_id) != str(to_location_id):
            assert_location_allows_out(
                session,
                from_location_id,
                operation="move stock out of this location",
            )
            assert_location_allows_in(
                session,
                to_location_id,
                operation="move stock into this location",
            )

        # Lock candidate rows after locations so concurrent location locks cannot race the move.
        q = (
            session.query(Inventory)
            .with_for_update()
            .filter(
                Inventory.location_id == from_location_id,
                Inventory.product_id == product_id,
            )
            .order_by(Inventory.creation_date, Inventory.id)
        )
        if from_container is not None:
            q = q.filter(Inventory.container_id == from_container)
        else:
            q = q.filter(Inventory.container_id == None)
        if inventory_id is not None:
            q = q.filter(Inventory.id == int(inventory_id))
        if match_layer:
            q = q.filter(
                Inventory.lot_id.is_(None) if lot_id is None else Inventory.lot_id == int(lot_id),
                Inventory.condition_code == str(condition_code or "GOOD").strip().upper(),
            )
            layer_expiry = _coerce_adjustment_date(expiry_date, "expiry_date")
            q = q.filter(
                Inventory.expiry_date.is_(None) if layer_expiry is None else Inventory.expiry_date == layer_expiry
            )

        q = _refresh_locked_query(q)
        candidate_rows: List[Inventory] = q.all()
        if require_fulfillable:
            from Web.engine.inventory.conditions import is_fulfillable
            candidate_rows = [row for row in candidate_rows if is_fulfillable(session, row)]
        if inventory_id is not None and not candidate_rows:
            raise ValueError("The selected stock layer no longer matches the source details")
        if inventory_id is not None and candidate_rows:
            selected_row = candidate_rows[0]
            if expected_receipt_id is not None and str(selected_row.receipt_id or "") != str(expected_receipt_id):
                raise ValueError("The selected stock receipt changed after the page was loaded; refresh and try again")
            if expected_lot_id is not None and str(selected_row.lot_id or "") != str(expected_lot_id):
                raise ValueError("The selected stock lot changed after the page was loaded; refresh and try again")
        if inventory_id is not None and expected_quantity is not None:
            current_quantity = int(candidate_rows[0].quantity)
            if current_quantity != _require_whole_int(expected_quantity, "expected_quantity"):
                raise ValueError(
                    "The selected stock layer changed after the page was loaded; refresh and try again"
                )
        if inventory_id is not None and expected_available_quantity is not None:
            current_available_quantity = max(
                0,
                int(candidate_rows[0].quantity)
                - int(_sum_active_allocations(session, candidate_rows[0].id)),
            )
            if current_available_quantity != _require_whole_int(
                expected_available_quantity,
                "expected_available_quantity",
            ):
                raise ValueError(
                    "The selected stock layer availability changed after the page was loaded; refresh and try again"
                )
        resolved_owner_id = _resolve_requested_owner_id(candidate_rows, owner_id)
        rows = [row for row in candidate_rows if str(row.owner_id) == str(resolved_owner_id)]
        if not rows:
            raise ValueError("No inventory found at the source location for the specified item code and container")
        if from_location_id != to_location_id:
            _validate_destination_owner_scope(
                session,
                rows,
                to_location_id,
                exclude_inventory_ids=[int(row.id) for row in rows if getattr(row, "id", None) is not None],
            )

        remaining = requested_quantity
        moved_rows: List[int] = []
        moved_whole_rows: List[Inventory] = []
        previous_containers: Dict[int, Optional[str]] = {}
        for row in rows:
            if remaining <= 0:
                break

            active_alloc_qty = _sum_active_allocations(session, row.id)
            available = max(0, int(row.quantity) - int(active_alloc_qty))
            if available <= 0:
                continue

            move_qty = min(available, remaining)

            # If moving the entire row and there are NO allocations, we can update in place
            if move_qty == row.quantity and active_alloc_qty == 0:
                previous_containers[int(row.id)] = row.container_id
                moved_whole_rows.append(row)
                row.location_id = to_location_id
                row.last_moved = utc_now()
                row.container_id = to_container  # Use the FK field
                _explode_if_required(session, row, dest_location)
                moved_rows.append(row.id)
            else:
                new_row = _create_split_from_row(
                    session,
                    row,
                    move_qty,
                    to_location_id,
                    to_container,
                )
                _explode_if_required(session, new_row, dest_location)
                session.flush()  # get new_row.id
                moved_rows.append(new_row.id)

            remaining -= move_qty

        if remaining > 0:
            raise ValueError("Not enough unallocated inventory available to move the requested quantity")

        serial_rules.clear_unpicked_serials(session, moved_whole_rows, previous_containers=previous_containers)

        # Upsert container record if to_container is provided
        if to_container:
            _upsert_container(session, to_container)

        _validate_container_contents_colocated(session, container_hierarchies)

        if auto_commit or merge_after_move:
            merge_source = _derive_change_source(
                operation_source,
                default_source="engine.inventory.merge_inventory_records",
                suffix="merge",
            )
            merge_inventory_records(
                from_location_id,
                change_source=merge_source,
                auto_commit=False,
            )
            if str(to_location_id) != str(from_location_id):
                merge_inventory_records(
                    to_location_id,
                    change_source=merge_source,
                    auto_commit=False,
                )
        if auto_commit:
            session.commit()
        else:
            session.flush()

        return {"moved_inventory_ids": moved_rows, "moved_quantity": requested_quantity}
    except Exception:
        session.rollback()
        raise


_ALLOCATED_MOVE_BATCH: ContextVar[Optional[Dict[str, Any]]] = ContextVar("allocated_move_batch", default=None)


@contextmanager
def allocated_move_batch(
    session: Session,
    *,
    serials_checked: bool = False,
    locked_allocations: Iterable[Allocations] = (),
    locked_stock: Iterable[Inventory] = (),
):
    """Run several ``move_allocated`` calls of one transaction as a batch.

    Carton close moves many allocations (one call per serial) between the same
    containers and locations. Inside the batch, work that holds for every call
    runs once: the container hierarchy and location locks (held until commit,
    so what they guard cannot change), the location IN/OUT and owner checks,
    the destination's location type and the container record. Container
    co-location is validated once, on the final contents, when the batch ends.
    ``serials_checked`` says the caller already checked, under the serial
    locks, that no serial it stamps is on hand. ``locked_allocations`` and
    ``locked_stock`` are rows the caller locked (FOR UPDATE) and refreshed in
    this transaction; allocations split off within the batch join them.
    """
    batch = {
        "session": session,
        "serials_checked": serials_checked,
        "allocations": {int(row.id): row for row in locked_allocations},
        "stock": {int(row.id): row for row in locked_stock},
        "hierarchies": {},
        "locked_containers": set(),
        "locations": {},
        "checked_paths": set(),
        "owner_scope": set(),
        "explode": {},
        "containers": set(),
        "serial_cache": {},
    }
    token = _ALLOCATED_MOVE_BATCH.set(batch)
    try:
        yield batch
        _validate_container_contents_colocated(session, batch["hierarchies"])
    finally:
        _ALLOCATED_MOVE_BATCH.reset(token)


def _current_move_batch(session: Session) -> Optional[Dict[str, Any]]:
    batch = _ALLOCATED_MOVE_BATCH.get()
    return batch if batch is not None and batch["session"] is session else None


def _prepare_allocated_move(
    session: Session,
    batch: Optional[Dict[str, Any]],
    source: Inventory,
    to_location_id: str,
    to_container: Optional[str],
) -> Tuple[Locations, bool, Dict[str, Set[str]]]:
    """Take the locks and run the checks for moving allocated stock off ``source``.

    The allocation and ``source`` are already locked. Returns the locked
    destination, whether ``to_container`` was already registered in the batch,
    and the container hierarchies to validate after the move (none in a batch,
    which validates them when it ends). In a batch, each lock and check runs
    once per container, location pair and product/owner.
    """
    from Web.engine.inventory.conditions import assert_fulfillable
    assert_fulfillable(session, source, operation="pick or pack stock")
    # In a batch, the container record, hierarchy and location locks, and the
    # checks they guard, are taken once: the locks hold until commit.
    container_known = batch is not None and to_container in batch["containers"]
    if to_container and not container_known:
        _upsert_container(session, to_container, touch_existing=False)
        session.flush()
    # Allocation/stock locks are already held, so never wait in reverse order
    # against a concurrent container move or dispatch.
    move_containers = {str(cid) for cid in (source.container_id, to_container) if cid}
    if batch is not None and move_containers <= batch["locked_containers"]:
        container_hierarchies = {}
    else:
        container_hierarchies = _lock_container_contents(session, [source.container_id, to_container], nowait=True)
        if batch is not None:
            batch["hierarchies"].update(container_hierarchies)
            for container_ids in container_hierarchies.values():
                batch["locked_containers"].update(container_ids)
            container_hierarchies = {}  # Validated when the batch ends.
    source_location_id = source.location_id
    move_locations = {str(source_location_id), str(to_location_id)}
    if batch is not None and move_locations <= set(batch["locations"]):
        dest_location = batch["locations"][str(to_location_id)]
    else:
        locked_locations = _lock_move_locations(
            session, [source_location_id, to_location_id], nowait=True,
        )
        dest_location = locked_locations[str(to_location_id)]
        if batch is not None:
            batch["locations"].update(locked_locations)
    path = (str(source.location_id), str(to_location_id))
    if batch is None or path not in batch["checked_paths"]:
        if str(source.location_id) != str(to_location_id):
            assert_location_allows_out(
                session,
                source.location_id,
                operation="move stock out of this location",
            )
            assert_location_allows_in(
                session,
                to_location_id,
                operation="move stock into this location",
            )
        if batch is not None:
            batch["checked_paths"].add(path)
    owner_scope = (str(source.product_id), str(source.owner_id), str(to_location_id))
    if source.location_id != to_location_id and (batch is None or owner_scope not in batch["owner_scope"]):
        # Within a batch the destination lock is held, so once this product
        # and owner pass, later moves of the same product and owner pass too.
        _validate_destination_owner_scope(
            session,
            [source],
            to_location_id,
            exclude_inventory_ids=[int(source.id)],
        )
        if batch is not None:
            batch["owner_scope"].add(owner_scope)
    return dest_location, container_known, container_hierarchies


def move_allocated(
    allocation_id: int,
    quantity_to_move: int,
    to_location_id: str,
    to_container: Optional[str] = None,
    change_source: Optional[str] = None,
    reason_code: Optional[str] = None,
    auto_commit: bool = True,
    serial_number: Optional[str] = None,
) -> Dict:
    """
    Move ALLOCATED quantity tied to a specific Allocation.

    This is the counterpart to `move_loose()`:
    - `move_loose()` explicitly avoids touching allocated quantities
    - `move_allocated()` moves the reserved portion and keeps the reservation
      by re-pointing the Allocation to the moved inventory row.

    Key behaviours:
    - Locks the allocation and its source inventory row (FOR UPDATE)
    - If moving part of an allocation, splits the allocation row
      (moved portion vs remainder)
    - Physically moves the allocation quantity by splitting the inventory row
    - Updates the moved Allocation.inventory_id to the new destination row
    - Applies destination explode_container rule
    - Performs allocation-aware merges after commit
    - ``serial_number`` stamps that serial on the moved unit (quantity 1). The
      unit always moves onto a new line, so the audit log records it arriving
      with its serial.
    """
    session = db.session
    operation_source = _derive_change_source(
        change_source,
        default_source="engine.inventory.move_allocated",
    )
    set_inventory_audit_action(
        session,
        change_type="MOVE",
        change_source=operation_source,
        reason_code=reason_code,
    )

    qty = _require_whole_int(quantity_to_move, "quantity_to_move")
    if qty <= 0:
        raise ValueError("quantity_to_move must be > 0")
    if serial_number is not None and qty != 1:
        raise ValueError("A serial can be stamped onto one unit only")

    batch = _current_move_batch(session)
    if batch is not None and str(to_location_id) in batch["locations"]:
        dest_location = batch["locations"][str(to_location_id)]
    else:
        dest_location = _get_location(session, to_location_id)

    # Lock the allocation row (in a batch, rows locked or created earlier in
    # this transaction are already held and current).
    alloc: Optional[Allocations] = batch["allocations"].get(allocation_id) if batch is not None else None
    if alloc is None:
        alloc = (
            session.query(Allocations)
            .with_for_update()
            .populate_existing()
            .filter(Allocations.id == allocation_id)
            .first()
        )
    if alloc is None:
        raise ValueError("Allocation not found")

    if alloc.status not in ACTIVE_ALLOCATION_STATUSES:
        raise ValueError(f"Allocation {allocation_id} is not active (status={alloc.status})")

    if qty > int(alloc.quantity):
        raise ValueError("Cannot move more than the allocation quantity")

    # Lock the source inventory row referenced by the allocation
    source: Optional[Inventory] = batch["stock"].get(alloc.inventory_id) if batch is not None else None
    if source is None:
        source = (
            session.query(Inventory)
            .with_for_update()
            .populate_existing()
            .filter(Inventory.id == alloc.inventory_id)
            .first()
        )
    if source is None:
        raise ValueError("Allocation source inventory row not found")
    if serial_number is not None and source.serial_number is not None:
        raise ValueError(f"This unit already has serial {source.serial_number}")
    previous_container_id = source.container_id
    source_location_id = source.location_id
    dest_location, container_known, container_hierarchies = _prepare_allocated_move(
        session, batch, source, to_location_id, to_container,
    )

    # Split allocation if moving only part of it
    moved_alloc = alloc
    remaining_alloc_id: Optional[int] = None
    remaining_alloc_qty: Optional[int] = None
    if qty < int(alloc.quantity):
        # Local import avoids module import cycles.
        from Web.engine.allocation.split_allocation import split_allocation

        moved_alloc, remaining_alloc = split_allocation(allocation_id=alloc.id, first_quantity=qty, locked=alloc)
        remaining_alloc_id = int(remaining_alloc.id)
        remaining_alloc_qty = int(remaining_alloc.quantity)
        if batch is not None:
            # Inserted by this transaction, so no other one can see or lock it.
            batch["allocations"][remaining_alloc_id] = remaining_alloc

    try:
        # Physically move the allocation. If this allocation consumes the whole
        # source row, move the row in place; otherwise split a destination row.
        if qty > int(source.quantity):
            raise ValueError("Not enough quantity on the source inventory row for this allocation move")

        if (
            serial_number is None
            and qty == int(source.quantity)
            and _sum_active_allocations(session, source.id) == qty
        ):
            source.location_id = to_location_id
            source.last_moved = utc_now()
            source.container_id = to_container
            _explode_if_required(session, source, dest_location, batch=batch)
            new_row = source
        else:
            if serial_number is not None and not (batch is not None and batch["serials_checked"]):
                serial_rules.assert_serial_not_on_hand(session, source.product_id, serial_number)
            new_row = _create_split_from_row(
                session,
                source,
                qty,
                to_location_id,
                to_container,
                serial_number=serial_number,
            )
            _explode_if_required(session, new_row, dest_location, batch=batch)
            if batch is None or new_row.id is None:
                session.flush()  # ensure new_row.id

        # Re-point allocation to the moved destination inventory row
        moved_alloc.inventory_id = new_row.id
        moved_alloc.last_updated = utc_now()

        # Basic sanity: the remaining allocations should still fit in the remaining source qty.
        remaining_alloc_qty = 0 if new_row is source else _sum_active_allocations(session, source.id)
        if new_row is not source and int(source.quantity) < int(remaining_alloc_qty):
            raise ValueError(
                "Allocation move would leave source inventory below its remaining allocated quantity"
            )

        # Cleanup: if the source row is fully moved and has no remaining allocations, drop it.
        if new_row is not source and int(source.quantity) == 0 and int(remaining_alloc_qty) == 0:
            retire_inventory_row(session, source)

        serial_rules.clear_unpicked_serials(
            session,
            [new_row],
            previous_containers={int(new_row.id): previous_container_id},
            # The moved allocation is active and now points at the new row.
            allocated_ids={int(new_row.id)},
            cache=batch["serial_cache"] if batch is not None else None,
        )

        if to_container and not container_known:
            _upsert_container(session, to_container)
            if batch is not None:
                batch["containers"].add(to_container)

        _validate_container_contents_colocated(session, container_hierarchies)

        if auto_commit:
            merge_source = _derive_change_source(
                operation_source,
                default_source="engine.inventory.merge_inventory_records",
                suffix="merge",
            )
            merge_inventory_records(
                source_location_id,
                change_source=merge_source,
                auto_commit=False,
            )
            if str(to_location_id) != str(source_location_id):
                merge_inventory_records(
                    to_location_id,
                    change_source=merge_source,
                    auto_commit=False,
                )
            session.commit()
        else:
            session.flush()

        return {
            "moved_inventory_id": int(new_row.id),
            "moved_quantity": int(qty),
            "allocation_id": int(moved_alloc.id),
            "remaining_allocation_id": remaining_alloc_id,
            "remaining_allocation_qty": remaining_alloc_qty,
        }
    except Exception:
        session.rollback()
        raise


@contextmanager
def _ensure_move_batch(session: Session):
    """The current allocated-move batch, or a new one for the duration."""
    batch = _current_move_batch(session)
    if batch is not None:
        yield batch
        return
    with allocated_move_batch(session) as batch:
        yield batch


def _lock_allocations_and_lines(
    session: Session, batch: Dict[str, Any], allocation_ids: Iterable[int],
) -> Tuple[Dict[int, Allocations], Dict[int, Inventory]]:
    """Lock the allocations, then their stock lines, each in id order with one query apiece.

    Rows the batch already holds are taken from it; rows locked here join it.
    """
    ids = sorted({int(value) for value in allocation_ids})
    allocations = {i: batch["allocations"][i] for i in ids if i in batch["allocations"]}
    missing = [i for i in ids if i not in allocations]
    if missing:
        for row in (
            session.query(Allocations)
            .filter(Allocations.id.in_(missing))
            .order_by(Allocations.id)
            .with_for_update()
            .populate_existing()
        ):
            allocations[int(row.id)] = batch["allocations"][int(row.id)] = row
    for allocation_id in ids:
        allocation = allocations.get(allocation_id)
        if allocation is None:
            raise ValueError(f"Allocation {allocation_id} not found")
        if allocation.status not in ACTIVE_ALLOCATION_STATUSES:
            raise ValueError(f"Allocation {allocation_id} is not active (status={allocation.status})")
    line_ids = sorted({int(allocation.inventory_id) for allocation in allocations.values()})
    lines = {i: batch["stock"][i] for i in line_ids if i in batch["stock"]}
    missing = [i for i in line_ids if i not in lines]
    if missing:
        for row in (
            session.query(Inventory)
            .filter(Inventory.id.in_(missing))
            .order_by(Inventory.id)
            .with_for_update()
            .populate_existing()
        ):
            lines[int(row.id)] = batch["stock"][int(row.id)] = row
    if any(i not in lines for i in line_ids):
        raise ValueError("Allocation source inventory row not found")
    return allocations, lines


def active_allocation_totals(session: Session, inventory_ids: Iterable[int]) -> Dict[int, int]:
    """Active allocated quantity per stock line, for many lines in one query."""
    ids = sorted({int(value) for value in inventory_ids if value is not None})
    if not ids:
        return {}
    return {
        int(inventory_id): int(total or 0)
        for inventory_id, total in session.query(Allocations.inventory_id, func.sum(Allocations.quantity))
        .filter(Allocations.inventory_id.in_(ids), Allocations.status.in_(list(ACTIVE_ALLOCATION_STATUSES)))
        .group_by(Allocations.inventory_id)
    }


def move_allocated_lines(
    allocation_ids: Iterable[int],
    to_location_id: str,
    to_container: Optional[str] = None,
    *,
    change_source: Optional[str] = None,
    reason_code: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Move whole allocated lines in place, all with one UPDATE.

    Each allocation must reserve its whole line and be that line's only active
    allocation, as for a serial line picked or packed for an order. The lines
    keep their ids, so the allocations follow them untouched. It is the
    set-based form of calling ``move_allocated`` with each allocation's full
    quantity, with the same checks (run once per container, location pair and
    product/owner) and the same result per allocation, in the order given.
    The audit log records each line's move as usual.

    Runs in the current ``allocated_move_batch`` if there is one. Never commits
    and never merges; on error the caller rolls back.
    """
    session = db.session
    ids = [int(value) for value in allocation_ids]
    if not ids:
        return []
    if len(set(ids)) != len(ids):
        raise ValueError("An allocation is listed more than once")
    set_inventory_audit_action(
        session,
        change_type="MOVE",
        change_source=_derive_change_source(change_source, default_source="engine.inventory.move_allocated"),
        reason_code=reason_code,
    )
    with _ensure_move_batch(session) as batch:
        allocations, lines_by_id = _lock_allocations_and_lines(session, batch, ids)
        lines = [lines_by_id[int(allocations[allocation_id].inventory_id)] for allocation_id in ids]
        if len({int(line.id) for line in lines}) != len(lines):
            raise ValueError("Two of these allocations share a stock line; move them with move_allocated")
        totals = active_allocation_totals(session, [line.id for line in lines])
        for allocation_id, line in zip(ids, lines):
            quantity = int(allocations[allocation_id].quantity)
            if quantity != int(line.quantity or 0) or totals.get(int(line.id), 0) != quantity:
                raise ValueError(
                    f"Allocation {allocation_id} does not reserve its whole stock line; move it with move_allocated"
                )
        previous_containers = {int(line.id): line.container_id for line in lines}
        container_known: Optional[bool] = None
        dest_location: Optional[Locations] = None
        for line in lines:
            dest_location, known, _ = _prepare_allocated_move(session, batch, line, to_location_id, to_container)
            if container_known is None:
                container_known = known
                if to_container:
                    # Registered by the first line; touched once below.
                    batch["containers"].add(to_container)
        explode = _destination_explodes(session, dest_location, batch=batch)

        moved_at = utc_now()
        line_ids = [int(line.id) for line in lines]
        push_audit_context(session)
        moved = session.execute(
            update(Inventory)
            .where(Inventory.id.in_(line_ids))
            .values(location_id=to_location_id, container_id=None if explode else to_container, last_moved=moved_at)
            .execution_options(synchronize_session="evaluate")
        )
        if moved.rowcount != len(line_ids):
            raise ValueError("A stock line changed during the move; refresh and try again")
        session.execute(
            update(Allocations)
            .where(Allocations.id.in_(ids))
            .values(last_updated=moved_at)
            .execution_options(synchronize_session="evaluate")
        )

        serial_rules.clear_unpicked_serials(
            session,
            lines,
            previous_containers=previous_containers,
            allocated_ids=line_ids,
            cache=batch["serial_cache"],
        )
        if to_container and not container_known:
            _upsert_container(session, to_container)
        session.flush()
    return [
        {
            "moved_inventory_id": int(line.id),
            "moved_quantity": int(line.quantity),
            "allocation_id": allocation_id,
            "remaining_allocation_id": None,
            "remaining_allocation_qty": 0,
        }
        for allocation_id, line in zip(ids, lines)
    ]


def stamp_allocated_units(
    allocation_id: int,
    serial_numbers: Sequence[str],
    to_location_id: str,
    to_container: Optional[str] = None,
    *,
    change_source: Optional[str] = None,
    reason_code: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Move one unit per serial off an allocation, each onto a new line carrying its serial.

    The set-based form of calling ``move_allocated(allocation_id, 1, ...,
    serial_number=serial)`` once per serial, passing each call's remaining
    allocation to the next. The allocation becomes the first unit, each other
    unit gets its own quantity-1 allocation, and what is left stays on the
    source line as one allocation. The new lines and allocations are inserted
    in batches by a single flush, and the audit log records each unit arriving
    with its serial. Returns one ``move_allocated`` result per serial, in
    order, with its ``serial_number``.

    Runs in the current ``allocated_move_batch`` if there is one. Never commits
    and never merges; on error the caller rolls back.
    """
    from Web.engine.allocation.split_allocation import copy_allocation

    session = db.session
    serials = list(serial_numbers)
    if not serials:
        return []
    count = len(serials)
    set_inventory_audit_action(
        session,
        change_type="MOVE",
        change_source=_derive_change_source(change_source, default_source="engine.inventory.move_allocated"),
        reason_code=reason_code,
    )
    with _ensure_move_batch(session) as batch:
        allocations, lines = _lock_allocations_and_lines(session, batch, [allocation_id])
        allocation = allocations[int(allocation_id)]
        source = lines[int(allocation.inventory_id)]
        if count > int(allocation.quantity):
            raise ValueError("Cannot move more than the allocation quantity")
        if source.serial_number is not None:
            raise ValueError(f"This unit already has serial {source.serial_number}")
        if count > int(source.quantity or 0):
            raise ValueError("Not enough quantity on the source inventory row for this allocation move")
        previous_container_id = source.container_id
        dest_location, container_known, _ = _prepare_allocated_move(
            session, batch, source, to_location_id, to_container,
        )
        if not batch["serials_checked"]:
            on_hand = serial_rules.find_serial_lines(session, source.product_id, serials)
            for index, serial in enumerate(serials):
                if serial_rules.serial_key(serial) in on_hand:
                    raise serial_rules.serial_rejection(
                        f"Serial {serial} is already on hand for product {source.product_id}",
                        serial=serial,
                        index=index,
                    )
        # Allocated on the source line before the units leave it.
        allocated_on_source = _sum_active_allocations(session, source.id)
        if int(source.quantity) - count < allocated_on_source - count:
            raise ValueError("Allocation move would leave source inventory below its remaining allocated quantity")
        # The source lock is held: never wait for a lot editor waiting for it.
        lock_lots(session, [source.lot_id], nowait=True)
        explode = _destination_explodes(session, dest_location, batch=batch)

        moved_at = utc_now()
        data = {column.key: getattr(source, column.key) for column in Inventory.__table__.columns if column.key != "id"}
        data.update(
            location_id=to_location_id,
            container_id=None if explode else to_container,
            quantity=1,
            last_moved=moved_at,
        )
        # Serials are set before the lines are saved, so the audit trigger
        # records each unit arriving with its serial.
        new_lines = [Inventory(**{**data, "serial_number": serial}) for serial in serials]
        source.quantity = int(source.quantity) - count

        remainder_quantity = int(allocation.quantity) - count
        remainder = (
            copy_allocation(allocation, quantity=remainder_quantity, last_updated=moved_at)
            if remainder_quantity else None
        )
        units = [allocation] + [
            copy_allocation(allocation, quantity=1, last_updated=moved_at) for _ in range(count - 1)
        ]
        allocation.quantity = 1
        allocation.last_updated = moved_at
        session.add_all(new_lines)
        session.add_all(units[1:] + ([remainder] if remainder is not None else []))
        for unit, line in zip(units, new_lines):
            unit.inventory = line
        if int(source.quantity) == 0 and allocated_on_source == count:
            retire_inventory_row(session, source)
        # One flush: the lines and allocations go in batched INSERTs.
        session.flush()
        for row in units[1:] + ([remainder] if remainder is not None else []):
            batch["allocations"][int(row.id)] = row
        for line in new_lines:
            batch["stock"][int(line.id)] = line

        serial_rules.clear_unpicked_serials(
            session,
            new_lines,
            previous_containers={int(line.id): previous_container_id for line in new_lines},
            allocated_ids={int(line.id) for line in new_lines},
            cache=batch["serial_cache"],
        )
        if to_container and not container_known:
            _upsert_container(session, to_container)
            batch["containers"].add(to_container)
        session.flush()

    results = []
    for index, (unit, line, serial) in enumerate(zip(units, new_lines, serials)):
        following = units[index + 1] if index + 1 < count else remainder
        results.append({
            "moved_inventory_id": int(line.id),
            "moved_quantity": 1,
            "allocation_id": int(unit.id),
            "remaining_allocation_id": int(following.id) if following is not None else None,
            "remaining_allocation_qty": allocated_on_source - (index + 1),
            "serial_number": serial,
        })
    return results


def commit_allocations(session: Session, allocation_ids: Iterable[int]) -> None:
    """``commit_allocation`` for many allocations, with one UPDATE."""
    ids = sorted({int(value) for value in allocation_ids})
    if not ids:
        return
    committed = session.execute(
        update(Allocations)
        .where(Allocations.id.in_(ids), Allocations.status.in_(list(ACTIVE_ALLOCATION_STATUSES)))
        .values(status=COMMITTED_STATUS, last_updated=utc_now())
        .execution_options(synchronize_session="evaluate")
    )
    if committed.rowcount != len(ids):
        raise ValueError("An allocation is not active and cannot be committed")


def merge_inventory_records(
    location_id: str,
    change_source: Optional[str] = None,
    reason_code: Optional[str] = None,
    auto_commit: bool = True,
) -> None:
    """
    Allocation-aware merge within a location:
    - Group by all attributes except quantity/last_moved/id
    - Prefer keeping a row that has active allocations as the primary
    - Never delete a row that has active allocations
    - Merge only truly identical, unallocated rows
    """
    session = db.session
    operation_source = _derive_change_source(
        change_source,
        default_source="engine.inventory.merge_inventory_records",
    )
    location = session.query(Locations).filter(Locations.id == location_id).first()
    if not location or not location.location_type_id:
        raise ValueError("Invalid location or location type")

    loc_type = session.query(LocationTypes).filter(LocationTypes.id == location.location_type_id).first()
    if not loc_type or not loc_type.merge_inventory_entries:
        return

    # Inventory merges are themselves stock mutations.  Lock every candidate
    # row in a stable order before grouping or reading quantities; otherwise a
    # concurrent adjustment/move can commit after this query and be silently
    # overwritten by the merge's summed quantity or delete.
    # Writers share the location lock, so another transaction may hold rows
    # here (and be merging this location too). Skip them rather than wait:
    # two merges each holding a moved row and waiting for the other's would
    # deadlock. Merging is opportunistic; skipped rows merge next time.
    merge_query = (
        session.query(Inventory)
        .filter(Inventory.location_id == location_id)
        .order_by(Inventory.id)
        .with_for_update(skip_locked=True)
    )
    rows: List[Inventory] = _refresh_locked_query(merge_query).all()
    # Serial lines never merge, whatever the product's current mode.
    rows = [row for row in rows if getattr(row, "serial_number", None) is None]
    if not rows:
        return

    set_inventory_audit_action(
        session,
        change_type="MERGE",
        change_source=operation_source,
        reason_code=reason_code,
    )

    # Build groups by attributes except quantity/last_moved/id
    def key_for(r: Inventory) -> Tuple:
        return (
            r.product_id,
            r.owner_id,
            r.location_id,
            r.container_id,  # Only use FK field
            r.lot_id,
            r.expiry_date,
            r.condition_code,
            r.serial_number,
            _inventory_merge_attributes_key(r),
            r.receipt_id,
            _inventory_quantity_sign_bucket(getattr(r, "quantity", 0)),
        )

    groups: Dict[Tuple, List[Inventory]] = {}
    for r in rows:
        groups.setdefault(key_for(r), []).append(r)

    # One read of the allocations of every row that can merge: active
    # quantities to partition each group, and any reference for retirement.
    merge_ids = sorted(int(r.id) for grp in groups.values() if len(grp) > 1 for r in grp)
    active_by_row: Dict[int, int] = {}
    referenced_ids: Set[int] = set()
    if merge_ids:
        for inventory_id, active_qty in (
            session.query(
                Allocations.inventory_id,
                func.coalesce(
                    func.sum(Allocations.quantity).filter(
                        Allocations.status.in_(list(ACTIVE_ALLOCATION_STATUSES))
                    ),
                    0,
                ),
            )
            .filter(Allocations.inventory_id.in_(merge_ids))
            .group_by(Allocations.inventory_id)
            .all()
        ):
            referenced_ids.add(int(inventory_id))
            active_by_row[int(inventory_id)] = int(active_qty or 0)

    retired: List[Inventory] = []
    try:
        for _, grp in groups.items():
            if len(grp) <= 1:
                continue

            # Partition by has_active_allocations
            with_alloc: List[Inventory] = []
            without_alloc: List[Inventory] = []
            for r in grp:
                active_alloc_qty = active_by_row.get(int(r.id), 0)
                if active_alloc_qty > 0:
                    with_alloc.append(r)
                else:
                    without_alloc.append(r)

            if not without_alloc:
                # Nothing to merge safely if every row has active allocations
                continue

            # Choose primary: if any row has allocations, keep those rows intact and merge unallocated into the first allocated row's bucket is unsafe.
            # Safer: if there is exactly one allocated row, keep it and merge unallocated INTO it by increasing its quantity.
            # If multiple allocated rows exist, do not merge across them; still merge unallocated among themselves into one.
            if len(with_alloc) == 1:
                primary = with_alloc[0]
                total_unalloc_qty = sum(int(r.quantity) for r in without_alloc)
                if total_unalloc_qty > 0:
                    primary.quantity = int(primary.quantity) + total_unalloc_qty
                retired.extend(without_alloc)
            else:
                # Merge unallocated among themselves only
                if len(without_alloc) > 1:
                    keeper = without_alloc[0]
                    keeper.quantity = sum(int(r.quantity) for r in without_alloc)
                    retired.extend(without_alloc[1:])

        retire_inventory_rows(session, retired, referenced_ids)

        if auto_commit:
            session.commit()
        else:
            session.flush()
    except Exception:
        if auto_commit:
            session.rollback()
        raise


def move_container(
    container_id: str,
    to_location_id: str,
    allocation_policy: Optional[str] = None,
    change_source: Optional[str] = None,
    reason_code: Optional[str] = None,
    expected_source_location_id: Optional[str] = None,
    expected_inventory_ids: Optional[str] = None,
    expected_total_quantity: Optional[int] = None,
    auto_commit: bool = True,
) -> Dict:
    """
    Move every inventory row in a container hierarchy (scanned container + descendants)
    to a destination location as a single all-or-nothing operation.

    Allocation policy controls whether move is blocked before any stock is moved:
    - allow_all_stock_moves
    - disallow_if_container_contains_allocated_stock
    If the move proceeds, all rows are moved together (never partial).
    - If destination explodes containers, moved rows lose container_id.
    - Performs allocation-aware merge in the same transaction.
    - Touches the container registry record (location derived from inventory).
    """
    from Web.engine.allocation.opportunities import register_allocation_opportunity
    register_allocation_opportunity(db.session, f"Container {container_id} moved into {to_location_id}", location_ids=[to_location_id])
    session = db.session
    operation_source = _derive_change_source(
        change_source,
        default_source="engine.inventory.move_container",
    )
    set_inventory_audit_action(
        session,
        change_type="MOVE",
        change_source=operation_source,
        reason_code=reason_code,
    )
    move_policy = _normalize_container_move_policy(allocation_policy)
    try:
        child_container_ids = _collect_descendant_container_ids(session, container_id)
        container_ids = [container_id] + child_container_ids
        _revalidate_locked_container_hierarchy(session, container_id, container_ids)

        # Acquire Locations before Inventory, matching move_loose and
        # preventing cross-workflow lock-order deadlocks. The first read only
        # discovers candidate locations; the locked query below is authoritative.
        initial_rows = (
            session.query(Inventory)
            .filter(Inventory.container_id.in_(container_ids))
            .order_by(Inventory.id)
            .all()
        )
        if not initial_rows:
            raise ValueError("No inventory found for the specified container")
        all_source_location_ids = {
            str(row.location_id)
            for row in initial_rows
            if getattr(row, "location_id", None) is not None
        }
        locked_locations = _lock_move_locations(
            session,
            list(all_source_location_ids | {str(to_location_id)}),
        )
        # Allocation relocation uses Allocation -> Inventory. Acquire those
        # rows before Inventory here so concurrent allocation moves cannot
        # deadlock while this move evaluates its strict policy.
        allocation_counts = _get_active_allocation_status_counts(session, container_ids)
        locked_inventory_query = (
            session.query(Inventory)
            .with_for_update()
            .filter(Inventory.container_id.in_(container_ids))
            .order_by(Inventory.id)
        )
        rows = _refresh_locked_query(locked_inventory_query).all()
        if not rows:
            raise ValueError("No inventory found for the specified container")
        current_source_location_ids = {
            str(row.location_id)
            for row in rows
            if getattr(row, "location_id", None) is not None
        }
        if current_source_location_ids != all_source_location_ids:
            raise ValueError("The container location changed during the move; refresh and try again")
        _validate_container_move_snapshot(
            rows,
            expected_source_location_id=expected_source_location_id,
            expected_inventory_ids=expected_inventory_ids,
            expected_total_quantity=expected_total_quantity,
        )
        dest_location = locked_locations[str(to_location_id)]
        dest_type = (
            session.query(LocationTypes)
            .filter(LocationTypes.id == dest_location.location_type_id)
            .first()
        )
        source_location_ids = {
            location_id
            for location_id in all_source_location_ids
            if location_id != str(to_location_id)
        }
        for source_location_id in sorted(source_location_ids):
            assert_location_allows_out(
                session,
                source_location_id,
                operation="move stock out of this location",
            )
        if source_location_ids:
            assert_location_allows_in(
                session,
                to_location_id,
                operation="move stock into this location",
            )

        _validate_negative_rows_can_move_to_location(session, rows, to_location_id=to_location_id)
        if any(str(row.location_id) != str(to_location_id) for row in rows):
            _validate_destination_owner_scope(
                session,
                rows,
                to_location_id,
                exclude_inventory_ids=[int(row.id) for row in rows if getattr(row, "id", None) is not None],
            )

        allocated_count = sum(int(count) for count in allocation_counts.values())

        if move_policy == CONTAINER_MOVE_POLICY_DISALLOW_ALLOCATED and allocated_count > 0:
            raise ValueError(
                f"Move blocked by policy '{move_policy}': container contains allocated stock "
                f"(ALLOCATED={allocated_count})"
            )

        # Revalidate after every relevant row type has been locked and before mutation.
        _revalidate_locked_container_hierarchy(session, container_id, container_ids)
        _validate_container_move_snapshot(
            rows,
            expected_source_location_id=expected_source_location_id,
            expected_inventory_ids=expected_inventory_ids,
            expected_total_quantity=expected_total_quantity,
        )

        moved_ids: List[int] = []
        moved_qty = 0
        exploded = False
        container_id_set = set(container_ids)
        previous_containers = {int(row.id): row.container_id for row in rows}
        for row in rows:
            row.location_id = to_location_id
            row.last_moved = utc_now()
            if dest_type and dest_type.explode_container:
                row.container_id = None
                exploded = True
            moved_ids.append(int(row.id))
            moved_qty += int(row.quantity or 0)

        # Update moved container records in the registry (unless exploded at destination).
        if not exploded:
            moved_container_ids = {
                str(row.container_id)
                for row in rows
                if row.container_id and str(row.container_id) in container_id_set
            }
            for moved_container_id in moved_container_ids:
                _upsert_container(session, moved_container_id)

        # A whole-carton move keeps its lines in the carton, so serials stay.
        serial_rules.clear_unpicked_serials(session, rows, previous_containers=previous_containers)

        merge_inventory_records(
            to_location_id,
            change_source=_derive_change_source(
                operation_source,
                default_source="engine.inventory.merge_inventory_records",
                suffix="merge",
            ),
            auto_commit=False,
        )
        if auto_commit:
            session.commit()
        else:
            session.flush()
        return {
            "moved_inventory_ids": moved_ids,
            "moved_quantity": moved_qty,
            "moved_container_ids": container_ids,
            "allocation_policy": move_policy,
            "active_allocation_counts": allocation_counts,
        }
    except Exception:
        if auto_commit:
            session.rollback()
        raise


def commit_allocation(session: Session, allocation_id: int) -> None:
    """Mark a reservation COMMITTED: a pick moved its units or a carton closed on them."""
    allocation = session.get(Allocations, int(allocation_id))
    if allocation is None or allocation.status not in ACTIVE_ALLOCATION_STATUSES:
        raise ValueError(f"Allocation {allocation_id} is not active and cannot be committed")
    allocation.status = COMMITTED_STATUS
    allocation.last_updated = utc_now()


def release_location_short_holds(session: Session, location_id: str) -> List[int]:
    """Release every short-pick hold on stock in a location; return their ids.

    A committing count decides what is really there, so it releases the holds
    before posting: units found become allocatable again, and missing units
    are no longer reserved, so the count can post them as a loss. Allocation
    rows are locked before stock rows, as for allocation moves.
    """
    holds = _refresh_locked_query(
        session.query(Allocations)
        .join(Inventory, Allocations.inventory_id == Inventory.id)
        .filter(
            Inventory.location_id == str(location_id),
            Allocations.allocation_type == SHORT_HOLD_ALLOCATION_TYPE,
            Allocations.status.in_(list(ACTIVE_ALLOCATION_STATUSES)),
        )
        .order_by(Allocations.id)
        .with_for_update(of=Allocations)
    ).all()
    release_allocations(session, [(hold, None) for hold in holds], requeue=False)
    return [int(hold.id) for hold in holds]


def _lock_reducible_allocations(
    session: Session,
    *,
    location_id: str,
    product_id: str,
    owner_id: str,
) -> List[Allocations]:
    """Lock the active allocations on this stock in the location.

    Taken before any stock row lock, as allocation rows are everywhere else.
    """
    return _refresh_locked_query(
        session.query(Allocations)
        .join(Inventory, Allocations.inventory_id == Inventory.id)
        .filter(
            Inventory.location_id == str(location_id),
            Inventory.product_id == product_id,
            Inventory.owner_id == owner_id,
            Allocations.status.in_(list(ACTIVE_ALLOCATION_STATUSES)),
        )
        .order_by(Allocations.id)
        .with_for_update(of=Allocations)
    ).all()


def refresh_orderline_status(session: Session, orderline_ids: Iterable[str]) -> None:
    """Recalculate order and wave status after their allocations changed.

    Best effort, in a savepoint: the stock change stands even if the derived
    status can't be refreshed (the next event or a full recompute fixes it).
    """
    line_ids = [line_id for line_id in dict.fromkeys(orderline_ids) if line_id]
    if not line_ids:
        return
    from Web.engine.lifecycle import recompute_for_orderlines

    try:
        with session.begin_nested():
            recompute_for_orderlines(line_ids)
    except Exception:
        import logging

        logging.getLogger(__name__).warning("Order status refresh after reallocation failed (non-fatal)", exc_info=True)


def _lock_taken_pick_work(session: Session, allocations: List[Allocations]) -> List[TaskDetail]:
    """Lock the open task details of reservations about to be taken back.

    Picks lock orders, order lines, then details before allocations; this
    caller already holds the allocations, so it never waits: a pick in flight
    makes the adjustment fail with "try again" instead of deadlocking.
    """
    line_ids = sorted({str(a.orderline_id) for a in allocations if a.orderline_id})
    if line_ids:
        _locked_rows(
            session,
            session.query(Orders).join(Orderlines, Orderlines.order_id == Orders.id)
            .filter(Orderlines.id.in_(line_ids)).order_by(Orders.id),
            nowait=True,
            subject="An order on this stock",
        )
        _locked_rows(
            session,
            session.query(Orderlines).filter(Orderlines.id.in_(line_ids)).order_by(Orderlines.id),
            nowait=True,
            subject="An order line on this stock",
        )
    return _locked_rows(
        session,
        session.query(TaskDetail)
        .filter(
            TaskDetail.allocation_id.in_([int(a.id) for a in allocations]),
            TaskDetail.status.notin_(list(TERMINAL_TASK_DETAIL_STATUSES)),
        )
        .order_by(TaskDetail.id),
        nowait=True,
        subject="Pick work on this stock",
    )


def _shrink_task_details(session: Session, details: List[TaskDetail], quantity: int) -> Set[int]:
    """Take ``quantity`` off open task details; returns the headers touched.

    A detail never plans less than it has already picked. One left with
    nothing to do is COMPLETE when part was picked, else CANCELLED.
    """
    from decimal import Decimal

    header_ids: Set[int] = set()
    remaining = Decimal(int(quantity))
    for detail in details:
        if remaining <= 0:
            break
        planned = Decimal(detail.planned_quantity or 0)
        actual = Decimal(detail.actual_quantity or 0)
        cut = min(max(planned - actual, Decimal(0)), remaining)
        if cut <= 0:
            continue
        detail.planned_quantity = planned - cut
        remaining -= cut
        if detail.planned_quantity <= actual:
            detail.actual_quantity = actual
            detail.status = "COMPLETE" if actual > 0 else "CANCELLED"
        header_ids.add(int(detail.task_header_id))
    return header_ids


def _settle_task_headers(session: Session, header_ids: Set[int]) -> None:
    """Close headers left with no open work: CANCELLED when nothing was picked."""
    if not header_ids:
        return
    from Web.engine.tasks.service import finalize_task_header, recompute_for_tasks

    headers = _locked_rows(
        session,
        session.query(TaskHeader).filter(TaskHeader.id.in_(sorted(header_ids))).order_by(TaskHeader.id),
        nowait=True,
        subject="A pick task on this stock",
    )
    session.flush()
    for header in headers:
        statuses = [
            str(status or "").upper()
            for (status,) in session.query(TaskDetail.status).filter(TaskDetail.task_header_id == header.id).all()
        ]
        if any(status not in TERMINAL_TASK_DETAIL_STATUSES for status in statuses):
            continue
        if all(status == "CANCELLED" for status in statuses):
            header.status = "CANCELLED"
        else:
            finalize_task_header(session, header)
    session.flush()
    recompute_for_tasks(sorted(header_ids))


class AllocationCommittedError(ValueError):
    """The allocation was picked or packed; only pick, pack and ship work may change it."""


def release_allocations(
    session: Session,
    plan: Iterable[Tuple[Allocations, Optional[int]]],
    *,
    status: str = "RELEASED",
    requeue: bool = True,
    allow_committed: bool = False,
    reason: Optional[str] = None,
    hold: bool = False,
) -> Dict[str, List]:
    """The one way to release (or reduce) reservations.

    ``reason`` is logged on any queue row the release reopens. With ``hold``
    (a supervisor's deallocation) RELEASED lines are parked as HELD instead
    of reopened, and returned as ``held_orderline_ids``, not requeued.

    ``plan`` pairs locked allocations with the quantity to take back (``None``
    for all of it). For each:

    - COMMITTED stock is refused unless ``allow_committed`` (reserved for an
      explicit unpick or unpack); inactive allocations are refused.
    - Open task details shrink by the quantity taken, never below what was
      picked, and are cancelled (or completed) when nothing is left; headers
      with no open work are closed. Pick work is locked without waiting.
    - Fully released allocations take ``status`` (RELEASED or CANCELLED) and
      lose their serials.
    - With ``requeue``, RELEASED order lines are queued for allocation again.
    - Order status is refreshed for every touched line.

    Returns the released and reduced allocation ids, the requeued order lines
    (for ``reallocate_orderlines`` after commit) and the task headers touched.
    """
    target = _normalize_deallocation_target(status)
    steps: List[Tuple[Allocations, int]] = []
    for allocation, quantity in plan:
        if allocation.status == COMMITTED_STATUS and not allow_committed:
            raise AllocationCommittedError(
                f"Allocation {allocation.id} has been picked or packed; unpick or unpack it instead"
            )
        if allocation.status not in ACTIVE_ALLOCATION_STATUSES:
            raise ValueError(f"Allocation {allocation.id} is not active (status={allocation.status})")
        whole = int(allocation.quantity)
        qty = whole if quantity is None else min(int(quantity), whole)
        if qty > 0:
            steps.append((allocation, qty))
    result: Dict[str, List] = {
        "released_allocation_ids": [], "reduced_allocation_ids": [],
        "requeued_orderline_ids": [], "held_orderline_ids": [], "task_header_ids": [],
    }
    if not steps:
        return result

    tasked = {
        int(allocation_id)
        for (allocation_id,) in session.query(TaskDetail.allocation_id)
        .filter(
            TaskDetail.allocation_id.in_([int(allocation.id) for allocation, _ in steps]),
            TaskDetail.status.notin_(list(TERMINAL_TASK_DETAIL_STATUSES)),
        )
        .all()
    }
    details_by_allocation: Dict[int, List[TaskDetail]] = {}
    with_work = [allocation for allocation, _ in steps if int(allocation.id) in tasked]
    if with_work:
        for detail in _lock_taken_pick_work(session, with_work):
            details_by_allocation.setdefault(int(detail.allocation_id), []).append(detail)

    now = utc_now()
    released: List[Allocations] = []
    header_ids: Set[int] = set()
    # (line, assignment) -> (product, source queue row, released allocation ids)
    requeue_keys: Dict[Tuple[str, Optional[int]], Tuple[str, Optional[int], List[int]]] = {}
    touched_lines: Set[str] = set()
    for allocation, qty in steps:
        if qty >= int(allocation.quantity):
            allocation.status = target
            released.append(allocation)
            result["released_allocation_ids"].append(int(allocation.id))
        else:
            allocation.quantity = int(allocation.quantity) - qty
            result["reduced_allocation_ids"].append(int(allocation.id))
        allocation.last_updated = now
        header_ids |= _shrink_task_details(session, details_by_allocation.get(int(allocation.id), []), qty)
        if allocation.orderline_id:
            touched_lines.add(str(allocation.orderline_id))
            if requeue and target == "RELEASED":
                key = (str(allocation.orderline_id), allocation.wave_assignment_id)
                _, source_id, ids = requeue_keys.get(key, (None, None, []))
                requeue_keys[key] = (
                    allocation.inventory.product_id,
                    source_id or allocation.allocation_queue_id,
                    ids + [int(allocation.id)],
                )
    serial_rules.clear_serials_for_allocations(session, released)
    session.flush()
    _settle_task_headers(session, header_ids)

    # Freed stock may let another FAILED request allocate.
    from Web.engine.allocation.opportunities import register_allocation_opportunity
    for allocation, qty in steps:
        stock = allocation.inventory
        if stock is not None:
            register_allocation_opportunity(
                session, f"{qty} unit(s) freed: allocation {allocation.id} {target.lower()}",
                product_id=stock.product_id, owner_id=stock.owner_id,
            )

    from Web.engine.allocation.requests import QueueStatus, requeue_orderline_shortage

    held, requeued = set(), set()
    for (orderline_id, assignment_id), (product_id, source_id, ids) in sorted(
        requeue_keys.items(), key=lambda item: (item[0][0], item[0][1] or 0)
    ):
        released_text = f"allocation{'s' if len(ids) > 1 else ''} {', '.join(str(i) for i in ids)} released"
        row = requeue_orderline_shortage(
            session, orderline_id=orderline_id, wave_assignment_id=assignment_id, product_id=product_id,
            source_queue_id=source_id, hold=hold,
            reason=f"{reason}; {released_text}" if reason else f"Stock was taken back from this line: {released_text}",
        )
        # A line that was already held stays held, even when no hold was asked for.
        is_held = hold if row is None else row.status == QueueStatus.HELD
        (held if is_held else requeued).add(orderline_id)
    refresh_orderline_status(session, sorted(touched_lines))
    result["requeued_orderline_ids"] = sorted(requeued)
    result["held_orderline_ids"] = sorted(held)
    result["task_header_ids"] = sorted(header_ids)
    return result


def _free_stock_for_reduction(
    session: Session,
    *,
    entries: List[Dict[str, object]],
    quantity: int,
    allocations: List[Allocations],
) -> Dict[str, List[int]]:
    """Make ``quantity`` units of the selected stock free to take away.

    - Short-pick holds go first: held units are the ones presumed missing, so
      a reduction confirms their loss whether or not free stock is left.
    - If free stock still doesn't cover the reduction, ALLOCATED reservations
      are taken back: untasked ones first, then ones with pick work, newest
      first. Their task details shrink or are cancelled, and order lines are
      queued for allocation again.
    - COMMITTED reservations (picked or packed) are never taken: those units
      belong to the order, so the discrepancy is in the pick or pack.
    """
    rows = [row for entry in entries for row in entry["rows"]]
    row_ids = {int(row.id) for row in rows}
    candidates = [
        allocation
        for allocation in allocations
        if int(allocation.inventory_id) in row_ids and allocation.status in ACTIVE_ALLOCATION_STATUSES
    ]
    released_holds: List[int] = []
    hold_plan: List[Tuple[Allocations, int]] = []
    hold_quantity = int(quantity)
    for hold in candidates:
        if hold_quantity <= 0:
            break
        if hold.allocation_type != SHORT_HOLD_ALLOCATION_TYPE:
            continue
        qty = min(int(hold.quantity), hold_quantity)
        hold_plan.append((hold, qty))
        released_holds.append(int(hold.id))
        hold_quantity -= qty
    release_allocations(session, hold_plan, requeue=False)

    free = sum(max(0, int(row.quantity) - int(_sum_active_allocations(session, row.id))) for row in rows)
    shortfall = int(quantity) - free
    reallocated: List[int] = []
    if shortfall <= 0:
        return {"released_short_hold_ids": released_holds, "reallocated_allocation_ids": reallocated, "requeued_orderline_ids": []}

    reservations = [
        allocation
        for allocation in candidates
        if allocation.allocation_type != SHORT_HOLD_ALLOCATION_TYPE and allocation.status == ALLOCATED_STATUS
    ]
    committed_quantity = sum(
        int(allocation.quantity) for allocation in candidates if allocation.status == COMMITTED_STATUS
    )
    tasked = {
        int(allocation_id)
        for (allocation_id,) in session.query(TaskDetail.allocation_id)
        .filter(
            TaskDetail.allocation_id.in_([int(allocation.id) for allocation in reservations] or [-1]),
            TaskDetail.status.notin_(list(TERMINAL_TASK_DETAIL_STATUSES)),
        )
        .all()
    }
    plan: List[Tuple[Allocations, int]] = []
    for allocation in sorted(reservations, key=lambda a: (int(a.id) in tasked, -int(a.id))):
        if shortfall <= 0:
            break
        qty = min(int(allocation.quantity), shortfall)
        plan.append((allocation, qty))
        shortfall -= qty
    if shortfall > 0 and committed_quantity > 0:
        raise ValueError(
            f"Cannot reduce stock that has been picked or packed: {min(shortfall, committed_quantity)} more "
            "unit(s) are committed to orders; correct the pick or pack instead"
        )
    # Any other shortfall is stock that isn't there to take: the caller rejects it.

    released = release_allocations(session, plan)
    return {
        "released_short_hold_ids": released_holds,
        "reallocated_allocation_ids": [int(allocation.id) for allocation, _ in plan],
        # The committing caller passes these to reallocate_orderlines().
        "requeued_orderline_ids": released["requeued_orderline_ids"],
    }


def _accept_cancelled_shortage(session, allocations_and_quantities, *, reason, changed_by_user_id=None):
    """Lower each line's fulfilment target by what a CANCELLED deallocation took.

    A supervisor cancelling a reservation means the line won't get that stock:
    the shortage is accepted, so no queue request or queue manager run opens
    demand for it again. Returns one entry per order line and wave assignment.
    """
    from Web.engine.orders.service import adjust_fulfilment_quantity

    by_key: Dict[Tuple[str, Optional[int]], int] = {}
    for allocation, quantity in allocations_and_quantities:
        if allocation.orderline_id:
            key = (str(allocation.orderline_id), allocation.wave_assignment_id)
            by_key[key] = by_key.get(key, 0) + int(quantity)
    accepted = []
    for (orderline_id, assignment_id), quantity in sorted(by_key.items(), key=lambda item: (item[0][0], item[0][1] or 0)):
        line = session.get(Orderlines, orderline_id)
        if line is None or quantity <= 0:
            continue
        target = max(int(line.fulfilment_quantity or 0) - quantity, 0)
        accepted.append(adjust_fulfilment_quantity(
            orderline_id, target, reason=reason, changed_by_user_id=changed_by_user_id,
            session=session, commit=False, recompute=False, wave_assignment_id=assignment_id,
        ))
    return accepted


def deallocate_allocation(
    allocation_id: int,
    status: str = "RELEASED",
    force: bool = False,
    *,
    reason: Optional[str] = None,
    changed_by_user_id: Optional[int] = None,
) -> Dict:
    """Manually release one allocation.

    - RELEASED: the stock is freed for other lines and this line's request is
      HELD until someone releases it (then it allocates straight away).
    - CANCELLED: the stock is freed and the line's fulfilment target drops by
      the cancelled quantity: the shortage is accepted.
    - Picked or packed (COMMITTED) stock is refused.
    - Open pick work blocks it unless ``force``; forced, the task details are
      shrunk or cancelled like any other take-back.
    """
    session = db.session
    target_status = _normalize_deallocation_target(status)
    try:
        alloc: Optional[Allocations] = session.query(Allocations).filter(Allocations.id == allocation_id).first()
        if alloc is None:
            raise ValueError("Allocation not found")
        if alloc.orderline_id:
            # Orders and lines before allocations, as every stock writer does.
            from Web.engine.waves.demand import lock_line_commitments

            lock_line_commitments(session, [alloc.orderline_id])
        alloc = _refresh_locked_query(
            session.query(Allocations).filter(Allocations.id == allocation_id).with_for_update()
        ).first()
        if alloc is None:
            raise ValueError("Allocation not found")
        open_task_count = _open_task_detail_count(session, [int(alloc.id)])
        if open_task_count > 0 and not force:
            raise ValueError(
                f"Allocation has {int(open_task_count)} open task detail(s); use force=true to deallocate"
            )
        previous_status = alloc.status
        quantity = int(alloc.quantity)
        note = f"Deallocated by a supervisor{': ' + reason if reason else ''}"
        released = release_allocations(session, [(alloc, None)], status=target_status, hold=True, reason=note)
        accepted = (
            _accept_cancelled_shortage(session, [(alloc, quantity)], reason=note, changed_by_user_id=changed_by_user_id)
            if target_status == "CANCELLED" else []
        )
        session.commit()
        return {
            "allocation_id": int(alloc.id),
            "previous_status": previous_status,
            "new_status": target_status,
            "open_task_details": int(open_task_count),
            "requeued_orderline_ids": released["requeued_orderline_ids"],
            "held_orderline_ids": released["held_orderline_ids"],
            "accepted_shortages": accepted,
        }
    except Exception:
        session.rollback()
        raise


def _open_task_detail_count(session: Session, allocation_ids: List[int]) -> int:
    return int(
        session.query(func.count(TaskDetail.id))
        .filter(
            TaskDetail.allocation_id.in_(allocation_ids or [-1]),
            TaskDetail.status.notin_(list(TERMINAL_TASK_DETAIL_STATUSES)),
        )
        .scalar()
        or 0
    )


def deallocate_container_allocations(
    container_id: str,
    status: str = "RELEASED",
    force: bool = False,
    *,
    reason: Optional[str] = None,
    changed_by_user_id: Optional[int] = None,
) -> Dict:
    """Manually release every allocation on stock in a container.

    Same rules as ``deallocate_allocation``: RELEASED holds the lines,
    CANCELLED accepts their shortage; refused when any of them is picked or
    packed, or (without ``force``) has open pick work.
    """
    session = db.session
    target_status = _normalize_deallocation_target(status)
    active = Allocations.status.in_(list(ACTIVE_ALLOCATION_STATUSES))
    try:
        line_ids = [
            line_id for (line_id,) in session.query(Allocations.orderline_id)
            .join(Inventory, Allocations.inventory_id == Inventory.id)
            .filter(Inventory.container_id == container_id, active, Allocations.orderline_id.isnot(None))
            .distinct().all()
        ]
        if line_ids:
            from Web.engine.waves.demand import lock_line_commitments

            lock_line_commitments(session, line_ids)
        active_allocs: List[Allocations] = _refresh_locked_query(
            session.query(Allocations)
            .join(Inventory, Allocations.inventory_id == Inventory.id)
            .filter(Inventory.container_id == container_id, active)
            .order_by(Allocations.id)
            .with_for_update(of=Allocations)
        ).all()
        if not active_allocs:
            session.rollback()
            return {"container_id": container_id, "deallocated_count": 0, "open_task_details": 0,
                    "new_status": target_status, "requeued_orderline_ids": [], "held_orderline_ids": [],
                    "accepted_shortages": []}
        open_task_count = _open_task_detail_count(session, [int(a.id) for a in active_allocs])
        if open_task_count > 0 and not force:
            raise ValueError(
                f"Container allocations have {int(open_task_count)} open task detail(s); use force=true to deallocate"
            )
        quantities = [(alloc, int(alloc.quantity)) for alloc in active_allocs]
        note = f"Container {container_id} deallocated by a supervisor{': ' + reason if reason else ''}"
        released = release_allocations(
            session, [(alloc, None) for alloc in active_allocs], status=target_status, hold=True, reason=note,
        )
        accepted = (
            _accept_cancelled_shortage(session, quantities, reason=note, changed_by_user_id=changed_by_user_id)
            if target_status == "CANCELLED" else []
        )
        session.commit()
        return {
            "container_id": container_id,
            "deallocated_count": len(active_allocs),
            "open_task_details": int(open_task_count),
            "new_status": target_status,
            "requeued_orderline_ids": released["requeued_orderline_ids"],
            "held_orderline_ids": released["held_orderline_ids"],
            "accepted_shortages": accepted,
        }
    except Exception:
        session.rollback()
        raise


BIN_MOVE_UNALLOCATED_ONLY = "UNALLOCATED_ONLY"
BIN_MOVE_BLOCK = "BLOCK"
BIN_MOVE_WITH_ALLOCATIONS = "MOVE"
BIN_MOVE_DEALLOCATE = "DEALLOCATE"
BIN_MOVE_ALLOCATED_POLICIES = (
    BIN_MOVE_UNALLOCATED_ONLY,
    BIN_MOVE_BLOCK,
    BIN_MOVE_WITH_ALLOCATIONS,
    BIN_MOVE_DEALLOCATE,
)
BIN_MOVE_COMMITTED_POLICIES = (BIN_MOVE_BLOCK, BIN_MOVE_WITH_ALLOCATIONS)


def _normalize_bin_move_policy(value: Optional[str], allowed: Tuple[str, ...], default: str, field: str) -> str:
    normalized = str(value or default).strip().upper()
    if normalized not in allowed:
        raise ValueError(f"{field} must be one of {', '.join(allowed)}")
    return normalized


def _move_open_task_details(
    session: Session,
    allocation_ids: List[int],
    *,
    from_location_id: str,
    to_location_id: str,
    exploded: bool,
) -> List[int]:
    """Point open pick work for moved reservations at the stock's new location."""
    if not allocation_ids:
        return []
    details = _locked_rows(
        session,
        session.query(TaskDetail)
        .filter(
            TaskDetail.allocation_id.in_(allocation_ids),
            TaskDetail.status.notin_(list(TERMINAL_TASK_DETAIL_STATUSES)),
            TaskDetail.from_location_id == str(from_location_id),
        )
        .order_by(TaskDetail.id),
        nowait=True,
        subject="Pick work on this stock",
    )
    for detail in details:
        detail.from_location_id = str(to_location_id)
        if exploded:
            detail.from_container_id = None
    return [int(detail.id) for detail in details]


def move_bin(
    from_bin_id: str,
    to_bin_id: str,
    change_source: Optional[str] = None,
    reason_code: Optional[str] = None,
    allocated_policy: Optional[str] = None,
    committed_policy: Optional[str] = None,
    auto_commit: bool = True,
) -> Dict:
    """Move a bin's stock to another bin without splitting a physical container.

    ``allocated_policy`` decides what happens to reserved stock in the bin:

    - ``UNALLOCATED_ONLY`` (default): move only free stock; reserved stock
      stays. An exploding destination explicitly removes moved stock from its
      container. Otherwise every stocked container hierarchy must move as a
      whole.
    - ``BLOCK``: refuse the whole move when any stock in the bin is reserved.
    - ``MOVE``: move everything; reservations (picked/packed ones too) follow
      their stock and open pick work is pointed at the new bin.
    - ``DEALLOCATE``: release ALLOCATED reservations (and short-pick holds),
      queue their order lines for allocation again, and move everything.
      COMMITTED (picked or packed) reservations cannot be released: with
      ``committed_policy`` ``MOVE`` they move with their stock, with
      ``BLOCK`` (default) the whole move is refused.
    """
    from Web.engine.allocation.opportunities import register_allocation_opportunity
    register_allocation_opportunity(db.session, f"Stock moved from {from_bin_id} into {to_bin_id}", location_ids=[to_bin_id])
    session = db.session
    policy = _normalize_bin_move_policy(
        allocated_policy, BIN_MOVE_ALLOCATED_POLICIES, BIN_MOVE_UNALLOCATED_ONLY, "allocated_policy",
    )
    committed = _normalize_bin_move_policy(
        committed_policy, BIN_MOVE_COMMITTED_POLICIES, BIN_MOVE_BLOCK, "committed_policy",
    )
    move_all = policy != BIN_MOVE_UNALLOCATED_ONLY
    operation_source = _derive_change_source(change_source, default_source="engine.inventory.move_bin")
    set_inventory_audit_action(session, change_type="MOVE", change_source=operation_source, reason_code=reason_code)
    try:
        initial_rows = session.query(Inventory).filter(Inventory.location_id == from_bin_id).all()
        root_ids = set()
        for container_id in {row.container_id for row in initial_rows if row.container_id}:
            visited = set()
            while container_id:
                if container_id in visited:
                    raise ValueError("Cycle detected in container hierarchy")
                visited.add(container_id)
                container = session.query(Containers).filter(Containers.id == container_id).first()
                if container is None:
                    raise ValueError("Inventory container not found")
                if not container.parent_container_id:
                    root_ids.add(container.id)
                    break
                container_id = container.parent_container_id
        hierarchies = {}
        for root_id in sorted(root_ids):
            ids = [root_id, *_collect_descendant_container_ids(session, root_id)]
            _revalidate_locked_container_hierarchy(session, root_id, ids)
            hierarchies[root_id] = ids
        locked_locations = _lock_move_locations(session, [from_bin_id, to_bin_id])
        dest_location = locked_locations[str(to_bin_id)]
        if str(from_bin_id) != str(to_bin_id):
            assert_location_allows_out(session, from_bin_id, operation="move stock out of this location")
            assert_location_allows_in(session, to_bin_id, operation="move stock into this location")
        dest_type = session.query(LocationTypes).filter(LocationTypes.id == dest_location.location_type_id).first()
        exploding = bool(dest_type and dest_type.explode_container)
        hierarchy_ids = {cid for ids in hierarchies.values() for cid in ids}
        if hierarchy_ids:
            _get_active_allocation_status_counts(session, sorted(hierarchy_ids))

        released: Dict[str, List] = {"released_allocation_ids": [], "requeued_orderline_ids": []}
        moved_allocations: List[Allocations] = []
        if move_all:
            # Allocation rows are locked before stock rows, as everywhere else.
            reservations: List[Allocations] = _refresh_locked_query(
                session.query(Allocations)
                .join(Inventory, Allocations.inventory_id == Inventory.id)
                .filter(
                    Inventory.location_id == str(from_bin_id),
                    Allocations.status.in_(list(ACTIVE_ALLOCATION_STATUSES)),
                )
                .order_by(Allocations.id)
                .with_for_update(of=Allocations)
            ).all()
            reserved_qty = sum(int(a.quantity or 0) for a in reservations)
            committed_allocs = [a for a in reservations if a.status == COMMITTED_STATUS]
            committed_qty = sum(int(a.quantity or 0) for a in committed_allocs)
            if reservations and policy == BIN_MOVE_BLOCK:
                raise ValueError(
                    f"{reserved_qty} unit(s) in {from_bin_id} are allocated"
                    + (f" ({committed_qty} picked or packed)" if committed_qty else "")
                    + "; bin move blocked"
                )
            if policy == BIN_MOVE_DEALLOCATE:
                if committed_allocs and committed == BIN_MOVE_BLOCK:
                    raise ValueError(
                        f"{committed_qty} unit(s) in {from_bin_id} are picked or packed and cannot be "
                        "deallocated; bin move blocked"
                    )
                to_release = [a for a in reservations if a.status != COMMITTED_STATUS]
                if to_release:
                    # Lock their orders and lines without waiting, as pick work does.
                    _lock_taken_pick_work(session, to_release)
                    holds = [a for a in to_release if a.allocation_type == SHORT_HOLD_ALLOCATION_TYPE]
                    orders = [a for a in to_release if a.allocation_type != SHORT_HOLD_ALLOCATION_TYPE]
                    release_allocations(session, [(a, None) for a in holds], requeue=False)
                    result = release_allocations(session, [(a, None) for a in orders])
                    released = {
                        "released_allocation_ids": [int(a.id) for a in to_release],
                        "requeued_orderline_ids": list(result["requeued_orderline_ids"]),
                    }
                moved_allocations = committed_allocs
            else:
                moved_allocations = reservations

        rows = _refresh_locked_query(
            session.query(Inventory).with_for_update()
        ).filter(Inventory.location_id == from_bin_id).order_by(Inventory.id).all()
        if not rows:
            raise ValueError("No inventory found in the source bin")
        if any(row.container_id and row.container_id not in hierarchy_ids for row in rows):
            raise ValueError("The bin's container contents changed; refresh and try again")
        if move_all:
            available_by_id = {row.id: max(0, int(row.quantity)) for row in rows}
        else:
            available_by_id = {
                row.id: max(0, int(row.quantity) - int(_sum_active_allocations(session, row.id)))
                for row in rows
            }
        if not move_all and from_bin_id != to_bin_id and not exploding:
            for root_id, container_ids in hierarchies.items():
                contents = _refresh_locked_query(
                    session.query(Inventory).with_for_update()
                ).filter(Inventory.container_id.in_(container_ids)).order_by(Inventory.id).all()
                moving = sum(available_by_id.get(row.id, 0) for row in contents)
                staying = sum(max(0, int(row.quantity)) - available_by_id.get(row.id, 0) for row in contents)
                if moving > 0 and staying > 0:
                    raise ValueError(
                        f"Bin move would split container {root_id} across locations; "
                        "move the whole container with its allocated stock instead"
                    )
        movable_rows = [row for row in rows if available_by_id[row.id] > 0]
        if not movable_rows:
            raise ValueError(
                "No inventory available to move in this bin"
                if move_all
                else "No unallocated inventory available to move in this bin"
            )
        if from_bin_id != to_bin_id:
            _validate_destination_owner_scope(
                session, movable_rows, to_bin_id,
                exclude_inventory_ids=[int(row.id) for row in movable_rows],
            )
        moved_ids = []
        moved_qty = 0
        moved_whole_rows = []
        previous_containers = {}
        for row in movable_rows:
            available = available_by_id[row.id]
            if available == row.quantity:
                previous_containers[int(row.id)] = row.container_id
                moved_whole_rows.append(row)
                row.location_id = to_bin_id
                row.last_moved = utc_now()
                if exploding:
                    row.container_id = None
                moved_ids.append(row.id)
            else:
                new_container = None if exploding else row.container_id
                new_row = _create_split_from_row(session, row, available, to_bin_id, new_container)
                session.flush()
                moved_ids.append(new_row.id)
            moved_qty += int(available)
        moved_task_detail_ids: List[int] = []
        if moved_allocations and str(from_bin_id) != str(to_bin_id):
            moved_task_detail_ids = _move_open_task_details(
                session,
                [int(a.id) for a in moved_allocations],
                from_location_id=from_bin_id,
                to_location_id=to_bin_id,
                exploded=exploding,
            )
        serial_rules.clear_unpicked_serials(
            session,
            moved_whole_rows,
            previous_containers=previous_containers,
            allocated_ids={int(a.inventory_id) for a in moved_allocations},
        )
        session.flush()
        left_allocated_qty = 0
        if not move_all:
            left_allocated_qty = sum(
                max(0, int(row.quantity))
                for row in rows
                if str(row.location_id) == str(from_bin_id) and row.id not in moved_ids
            )
        merge_inventory_records(
            to_bin_id,
            change_source=_derive_change_source(operation_source, default_source="engine.inventory.merge_inventory_records", suffix="merge"),
            auto_commit=False,
        )
        if auto_commit:
            session.commit()
        return {
            "moved_inventory_ids": moved_ids,
            "moved_quantity": moved_qty,
            "allocated_policy": policy,
            "moved_allocated_quantity": sum(int(a.quantity or 0) for a in moved_allocations),
            "moved_task_detail_ids": moved_task_detail_ids,
            "released_allocation_ids": released["released_allocation_ids"],
            "requeued_orderline_ids": released["requeued_orderline_ids"],
            "left_allocated_quantity": left_allocated_qty,
        }
    except Exception:
        session.rollback()
        raise


def adjust_inventory(
    *,
    product_id: str,
    location_id: str,
    owner_id: str,
    quantity_change: int,
    reason_code: str,
    reason_code_type: Optional[str] = None,
    reconciliation_mode: str,
    selection_mode: Optional[str] = None,
    inventory_id: Optional[int] = None,
    expected_quantity: Optional[int] = None,
    expected_scope_quantity: Optional[int] = None,
    container_id: Optional[str] = None,
    receipt_id: Optional[str] = None,
    lot_code: Optional[str] = None,
    expiry_date: Any = None,
    lot_attributes: Optional[Dict[str, Any]] = None,
    change_source: Optional[str] = None,
    auto_commit: bool = True,
    merge_after_commit: bool = True,
    condition_code: str = "GOOD",
    serial_numbers: Optional[List[str]] = None,
    count_variance: bool = False,
) -> Dict[str, object]:
    """Adjust stock by quantity, or by naming serials.

    Bare quantities never take stock from serial lines. Write-offs and found
    stock (DIRECT reconciliation) need one serial per unit for IN_OUT and FULL
    products; naming serials also removes existing serial lines in any mode.
    Suspense moves and reconciliations by quantity need no serials, except
    that a FULL product's increase that suspense cannot cover (which would
    drive its suspense stock negative) is rejected unless ``count_variance``
    says a count is posting the quantity part of a serial count.
    """
    try:
        _adds_stock = int(quantity_change) > 0
    except (TypeError, ValueError):
        _adds_stock = False  # validated below
    if _adds_stock:
        from Web.engine.allocation.opportunities import register_allocation_opportunity
        register_allocation_opportunity(db.session, f"Stock added to {location_id} ({reason_code})", location_ids=[location_id])
    session = db.session
    from Web.engine.inventory.conditions import validate_condition
    condition_code = validate_condition(session, condition_code, active=False)
    operation_source = _derive_change_source(
        change_source,
        default_source="engine.inventory.adjust_inventory",
    )
    normalized_reconciliation_mode = _normalize_reconciliation_mode(reconciliation_mode)
    normalized_selection_mode = _normalize_selection_mode(selection_mode)
    normalized_quantity_change = _require_whole_int(quantity_change, "quantity_change")
    if normalized_quantity_change == 0:
        raise ValueError("quantity_change must not be 0")

    product = _get_product(session, product_id)
    owner = resolve_owner(client_id=getattr(product, "client_id", None), owner_id=owner_id, session=session)
    ensure_product_owner_alignment(product, owner)

    reason_code_type = _normalize_change_value(reason_code_type) or (
        REASON_CODE_TYPE_ADJUSTMENT_POSITIVE
        if normalized_quantity_change > 0
        else REASON_CODE_TYPE_ADJUSTMENT_NEGATIVE
    )
    normalized_reason_code = _validate_active_reason_code(
        session,
        reason_code,
        type_code=reason_code_type,
    )
    normalized_container_id = _normalize_change_value(container_id)
    normalized_lot_code, normalized_expiry_date = _validate_adjustment_traceability_inputs(
        product,
        lot_code=lot_code,
        expiry_date=expiry_date,
        lot_attributes=lot_attributes,
    )
    normalized_receipt_id = _validate_receipt_reference(
        session,
        receipt_id,
        product_id=product.id,
        owner_id=owner.id,
    )
    _validate_adjustment_receipt_requirement(
        product,
        receipt_id=normalized_receipt_id,
    )

    suspense_location_id: Optional[str] = None
    if normalized_reconciliation_mode == "SUSPEND":
        suspense_location_id = _validate_reconciliation_location(session)
        if str(location_id) == str(suspense_location_id):
            raise ValueError(
                "location_id cannot equal the configured suspense location when reconciliation_mode is SUSPEND"
            )

    # The product's mode is read now; it only decides whether serials are required.
    capture = serial_rules.capture_mode(product)
    normalized_serials = (
        serial_rules.normalise_serials(serial_numbers, product_id=product.id, session=session)
        if serial_numbers
        else []
    )
    if normalized_serials and len(normalized_serials) != abs(normalized_quantity_change):
        raise serial_rules.serial_rejection(
            f"Name one serial per unit adjusted: expected {abs(normalized_quantity_change)}, "
            f"got {len(normalized_serials)}"
        )
    unnamed_serial_quantity = (
        abs(normalized_quantity_change)
        if not normalized_serials and capture in serial_rules.ADJUSTMENT_CAPTURE_MODES
        else 0
    )
    if (
        unnamed_serial_quantity
        and normalized_reconciliation_mode == "DIRECT"
        # Stock in the suspense location came from count losses or suspense
        # moves, which never name serials; writing it off cannot name them either.
        and str(location_id) != str(get_inventory_adjustment_suspense_location(session) or "")
    ):
        raise serial_rules.serial_rejection(
            f"Product {product.id} records serials on "
            + ("write-offs" if normalized_quantity_change < 0 else "found stock")
            + "; scan one serial per unit"
        )

    source_inventory_ids: List[int] = []
    destination_inventory_ids: List[int] = []
    moved_quantity = 0
    adjusted_quantity = 0
    effective_selection_mode = normalized_selection_mode
    destination_location_id: Optional[str] = None
    operation_type = "ADJUSTMENT"
    released_short_hold_ids: List[int] = []
    reallocated_allocation_ids: List[int] = []
    requeued_orderline_ids: List[str] = []

    try:
        # Serial locks come before every stock, container and location lock,
        # so writers of one serial check its status one after the other.
        serial_rules.lock_serials(session, product.id, normalized_serials)
        if normalized_serials or capture != serial_rules.SERIAL_CAPTURE_NONE:
            # The mode decided which serials were required and whether new
            # serial lines are kept (FULL) or cleared (IN_OUT): hold it until
            # commit, after the serial locks and before any stock lock.
            serial_rules.lock_product_serial_mode(session, product.id, expected=capture)
        if normalized_container_id:
            _upsert_container(session, normalized_container_id, touch_existing=False)
            session.flush()
        container_hierarchies = _lock_container_contents(session, [normalized_container_id], nowait=True)
        # Counts may already hold stock/location locks, so wait only briefly
        # in reverse order. The shared lock keeps counts and location holds
        # out while the location policy checks below run.
        _lock_move_locations(session, [location_id, suspense_location_id], nowait=True)
        if normalized_lot_code is not None:
            lot_id = session.query(InventoryLots.id).filter_by(
                product_id=product.id, owner_id=owner.id, lot_code=normalized_lot_code,
            ).scalar()
            lock_lots(session, [lot_id], nowait=True)
        if normalized_quantity_change < 0:
            assert_location_allows_out(
                session,
                location_id,
                operation="decrease stock from this location",
            )
            if normalized_reconciliation_mode == "SUSPEND" and suspense_location_id is not None:
                assert_location_allows_in(
                    session,
                    suspense_location_id,
                    operation="move stock into this location",
                )
        else:
            assert_location_allows_in(
                session,
                location_id,
                operation="increase stock in this location",
            )
            if normalized_reconciliation_mode == "SUSPEND" and suspense_location_id is not None:
                assert_location_allows_out(
                    session,
                    suspense_location_id,
                    operation="decrease stock from this location",
                )

        _validate_adjustment_scope_snapshot(
            session,
            expected_scope_quantity=expected_scope_quantity,
            product=product,
            owner_id=owner.id,
            location_id=location_id,
            container_id=normalized_container_id,
            receipt_id=normalized_receipt_id,
            lot_code=normalized_lot_code,
            expiry_date=normalized_expiry_date,
            condition_code=condition_code,
        )

        if normalized_serials:
            serial_result = _apply_serial_adjustment(
                session,
                capture=capture,
                serials=normalized_serials,
                product=product,
                owner_id=owner.id,
                location_id=location_id,
                suspense_location_id=suspense_location_id,
                reconciliation_mode=normalized_reconciliation_mode,
                quantity_change=normalized_quantity_change,
                inventory_id=inventory_id,
                expected_quantity=expected_quantity,
                container_id=normalized_container_id,
                receipt_id=normalized_receipt_id,
                lot_code=normalized_lot_code,
                expiry_date=normalized_expiry_date,
                lot_attributes=lot_attributes,
                selection_mode=normalized_selection_mode,
                condition_code=condition_code,
                operation_source=operation_source,
                reason_code=normalized_reason_code,
            )
            source_inventory_ids = serial_result["source_inventory_ids"]
            destination_inventory_ids = serial_result["destination_inventory_ids"]
            moved_quantity = serial_result["moved_quantity"]
            adjusted_quantity = serial_result["adjusted_quantity"]
            destination_location_id = serial_result["destination_location_id"]
            operation_type = serial_result["operation_type"]
            effective_selection_mode = serial_result.get("selection_mode") or effective_selection_mode
            released_short_hold_ids = list(serial_result.get("released_short_hold_ids") or [])
            reallocated_allocation_ids = list(serial_result.get("reallocated_allocation_ids") or [])
            requeued_orderline_ids = list(serial_result.get("requeued_orderline_ids") or [])
            session.flush()
        elif normalized_quantity_change < 0:
            reducible_allocations = _lock_reducible_allocations(
                session, location_id=location_id, product_id=product.id, owner_id=owner.id,
            )
            source_entries, effective_selection_mode = _select_adjustment_groups(
                session,
                condition_code=condition_code,
                product=product,
                owner_id=owner.id,
                location_id=location_id,
                inventory_id=inventory_id,
                container_id=normalized_container_id,
                receipt_id=normalized_receipt_id,
                lot_code=normalized_lot_code,
                expiry_date=normalized_expiry_date,
                selection_mode=normalized_selection_mode,
            )
            if not source_entries:
                raise ValueError("No inventory found matching the requested selector")
            _validate_adjustment_snapshot(
                source_entries,
                inventory_id=inventory_id,
                expected_quantity=expected_quantity,
            )
            freed = _free_stock_for_reduction(
                session,
                entries=source_entries,
                quantity=abs(normalized_quantity_change),
                allocations=reducible_allocations,
            )
            released_short_hold_ids = freed["released_short_hold_ids"]
            reallocated_allocation_ids = freed["reallocated_allocation_ids"]
            requeued_orderline_ids = freed["requeued_orderline_ids"]

            if normalized_reconciliation_mode == "SUSPEND":
                set_inventory_audit_action(
                    session,
                    change_type=CHANGE_TYPE_SUSPENSE_MOVE,
                    change_source=operation_source,
                    reason_code=normalized_reason_code,
                )
                move_result = _move_quantity_from_group_entries(
                    session,
                    entries=source_entries,
                    to_location_id=suspense_location_id,
                    quantity=abs(normalized_quantity_change),
                    to_container=None,
                    preserve_container_when_none=False,
                )
                source_inventory_ids = move_result["source_inventory_ids"]
                destination_inventory_ids = move_result["destination_inventory_ids"]
                moved_quantity = int(move_result["moved_quantity"])
                destination_location_id = suspense_location_id
                operation_type = CHANGE_TYPE_SUSPENSE_MOVE
            else:
                set_inventory_audit_action(
                    session,
                    change_type="ADJUSTMENT",
                    change_source=operation_source,
                    reason_code=normalized_reason_code,
                )
                adjustment_result = _apply_negative_adjustment_to_group_entries(
                    session,
                    entries=source_entries,
                    quantity=abs(normalized_quantity_change),
                )
                source_inventory_ids = adjustment_result["affected_inventory_ids"]
                adjusted_quantity = int(adjustment_result["adjusted_quantity"])
                operation_type = "ADJUSTMENT"

            session.flush()
        else:
            remaining_quantity = int(normalized_quantity_change)
            prelocked_target_entries: List[Dict[str, object]] = []
            suspense_entries: List[Dict[str, object]] = []

            if normalized_reconciliation_mode == "SUSPEND":
                (
                    prelocked_target_entries,
                    suspense_entries,
                    effective_selection_mode,
                ) = _select_reconciliation_restore_groups(
                    session,
                    condition_code=condition_code,
                    product=product,
                    owner_id=owner.id,
                    location_id=location_id,
                    suspense_location_id=suspense_location_id,
                    inventory_id=inventory_id,
                    container_id=normalized_container_id,
                    receipt_id=normalized_receipt_id,
                    lot_code=normalized_lot_code,
                    expiry_date=normalized_expiry_date,
                    selection_mode=normalized_selection_mode,
                )
                # Validate before any restore, even when suspense covers all
                # of the increase and there is no adjustment remainder.
                _validate_adjustment_snapshot(
                    prelocked_target_entries,
                    inventory_id=inventory_id,
                    expected_quantity=expected_quantity,
                )
                if suspense_entries:
                    set_inventory_audit_action(
                        session,
                        change_type=CHANGE_TYPE_SUSPENSE_MOVE,
                        change_source=operation_source,
                        reason_code=normalized_reason_code,
                    )
                    move_result = _move_quantity_from_group_entries(
                        session,
                        entries=suspense_entries,
                        to_location_id=location_id,
                        quantity=remaining_quantity,
                        to_container=normalized_container_id,
                        preserve_container_when_none=False,
                        allow_partial=True,
                    )
                    source_inventory_ids.extend(move_result["source_inventory_ids"])
                    destination_inventory_ids.extend(move_result["destination_inventory_ids"])
                    moved_quantity = int(move_result["moved_quantity"])
                    remaining_quantity = int(move_result["remaining_quantity"])
                    if moved_quantity > 0:
                        destination_location_id = location_id
                        operation_type = CHANGE_TYPE_SUSPENSE_MOVE
                    session.flush()

            if (
                remaining_quantity > 0
                and normalized_reconciliation_mode == "SUSPEND"
                and capture == serial_rules.SERIAL_CAPTURE_FULL
                and not count_variance
            ):
                # Reconciling by quantity would take the shortfall from suspense
                # stock that is not there. FULL stock is reconciled unit by unit:
                # record found units with their serials, or count the location.
                raise ValueError(
                    f"Product {product.id} tracks every unit by serial; {remaining_quantity} unit(s) are not "
                    "in suspense. Record found stock with its serials or count the location by serial"
                )
            if remaining_quantity > 0:
                target_entries = prelocked_target_entries
                if not target_entries:
                    target_entries, effective_selection_mode = _select_adjustment_groups(
                        session,
                        condition_code=condition_code,
                        product=product,
                        owner_id=owner.id,
                        location_id=location_id,
                        inventory_id=inventory_id,
                        container_id=normalized_container_id,
                        receipt_id=normalized_receipt_id,
                        lot_code=normalized_lot_code,
                        expiry_date=normalized_expiry_date,
                        selection_mode=normalized_selection_mode,
                    )
                if normalized_reconciliation_mode != "SUSPEND":
                    _validate_adjustment_snapshot(
                        target_entries,
                        inventory_id=inventory_id,
                        expected_quantity=expected_quantity,
                    )
                if normalized_reconciliation_mode == "SUSPEND":
                    set_inventory_audit_action(
                        session,
                        change_type=CHANGE_TYPE_RECONCILIATION_ADJUSTMENT,
                        change_source=operation_source,
                        reason_code=normalized_reason_code,
                    )
                    positive_result = _apply_positive_adjustment(
                        session,
                        condition_code=condition_code,
                        product=product,
                        owner_id=owner.id,
                        location_id=location_id,
                        quantity=remaining_quantity,
                        entries=target_entries,
                        inventory_id=inventory_id,
                        container_id=normalized_container_id,
                        receipt_id=normalized_receipt_id,
                        lot_code=normalized_lot_code,
                        expiry_date=normalized_expiry_date,
                        lot_attributes=lot_attributes,
                    )
                    ensure_single_owner_per_product_in_location(
                        location_id=suspense_location_id,
                        product_id=product.id,
                        owner_id=owner.id,
                        session=session,
                    )
                    negative_result = _apply_negative_reconciliation_remainder(
                        session,
                        condition_code=condition_code,
                        product=product,
                        owner_id=owner.id,
                        location_id=suspense_location_id,
                        quantity=remaining_quantity,
                        entries=suspense_entries,
                        receipt_id=normalized_receipt_id,
                        lot_code=normalized_lot_code,
                        expiry_date=normalized_expiry_date,
                        lot_attributes=lot_attributes,
                    )
                    source_inventory_ids.extend(negative_result["affected_inventory_ids"])
                    destination_inventory_ids.extend(positive_result["affected_inventory_ids"])
                    adjusted_quantity = int(positive_result["adjusted_quantity"])
                    destination_location_id = location_id
                    operation_type = CHANGE_TYPE_RECONCILIATION_ADJUSTMENT
                else:
                    set_inventory_audit_action(
                        session,
                        change_type="ADJUSTMENT",
                        change_source=operation_source,
                        reason_code=normalized_reason_code,
                    )
                    adjustment_result = _apply_positive_adjustment(
                        session,
                        condition_code=condition_code,
                        product=product,
                        owner_id=owner.id,
                        location_id=location_id,
                        quantity=remaining_quantity,
                        entries=target_entries,
                        inventory_id=inventory_id,
                        container_id=normalized_container_id,
                        receipt_id=normalized_receipt_id,
                        lot_code=normalized_lot_code,
                        expiry_date=normalized_expiry_date,
                        lot_attributes=lot_attributes,
                    )
                    destination_inventory_ids.extend(adjustment_result["affected_inventory_ids"])
                    adjusted_quantity = int(adjustment_result["adjusted_quantity"])
                    operation_type = "ADJUSTMENT"

            session.flush()

        if (
            merge_after_commit
            and normalized_reconciliation_mode == "SUSPEND"
            and (moved_quantity > 0 or adjusted_quantity > 0)
        ):
            merge_inventory_records(
                location_id,
                change_source=_derive_change_source(
                    operation_source,
                    default_source="engine.inventory.merge_inventory_records",
                    suffix="merge",
                ),
                auto_commit=False,
            )
            merge_inventory_records(
                suspense_location_id,
                change_source=_derive_change_source(
                    operation_source,
                    default_source="engine.inventory.merge_inventory_records",
                    suffix="merge",
                ),
                auto_commit=False,
            )

        _validate_container_contents_colocated(session, container_hierarchies)
        if auto_commit:
            session.commit()
        else:
            session.flush()

        return {
            "operation_type": operation_type,
            "reconciliation_mode": normalized_reconciliation_mode,
            "selection_mode": effective_selection_mode,
            "quantity_change": normalized_quantity_change,
            "moved_quantity": moved_quantity,
            "adjusted_quantity": adjusted_quantity,
            "source_location_id": (
                location_id
                if normalized_quantity_change < 0
                else (suspense_location_id if normalized_reconciliation_mode == "SUSPEND" else None)
            ),
            "destination_location_id": destination_location_id,
            "source_inventory_ids": list(dict.fromkeys(source_inventory_ids)),
            "destination_inventory_ids": list(dict.fromkeys(destination_inventory_ids)),
            "serial_numbers": normalized_serials,
            # Units of an IN_OUT/FULL product changed without naming serials
            # (suspense write-offs, suspense moves and count variances).
            "unnamed_serial_quantity": unnamed_serial_quantity,
            # Short-pick holds the reduction confirmed, and allocations it cut
            # (their order lines are queued for allocation again).
            "released_short_hold_ids": released_short_hold_ids,
            "reallocated_allocation_ids": reallocated_allocation_ids,
            "requeued_orderline_ids": requeued_orderline_ids,
        }
    except Exception:
        if auto_commit:
            session.rollback()
        raise


def _validate_named_serial_line(
    session: Session,
    line: Inventory,
    *,
    product: Products,
    owner_id: str,
    location_id: str,
    container_id: Optional[str],
    receipt_id: Optional[str],
    lot_code: Optional[str],
    expiry_date: Optional[date],
    condition_code: str,
    allow_allocated: bool = False,
) -> None:
    serial = line.serial_number
    if str(line.location_id) != str(location_id):
        raise ValueError(f"Serial {serial} is not at location {location_id}")
    if str(line.owner_id) != str(owner_id):
        raise ValueError(f"Serial {serial} belongs to another owner")
    if line.condition_code != condition_code:
        raise ValueError(f"Serial {serial} has condition {line.condition_code}")
    if container_id is not None and line.container_id != container_id:
        raise ValueError(f"Serial {serial} is not in container {container_id}")
    if receipt_id is not None and line.receipt_id != receipt_id:
        raise ValueError(f"Serial {serial} is not from receipt {receipt_id}")
    if bool(getattr(product, "lot_tracked", False)):
        line_lot = getattr(line.lot, "lot_code", None)
        if line_lot != lot_code:
            raise ValueError(f"Serial {serial} is in lot {line_lot}")
    if bool(getattr(product, "expiry_tracked", False)) and line.expiry_date != expiry_date:
        raise ValueError(f"Serial {serial} has a different expiry date")
    if not allow_allocated and _sum_active_allocations(session, line.id) > 0:
        raise ValueError(f"Serial {serial} is allocated; release its allocation first")


def _apply_serial_adjustment(
    session: Session,
    *,
    capture: str,
    serials: List[str],
    product: Products,
    owner_id: str,
    location_id: str,
    suspense_location_id: Optional[str],
    reconciliation_mode: str,
    quantity_change: int,
    inventory_id: Optional[int],
    expected_quantity: Optional[int],
    container_id: Optional[str],
    receipt_id: Optional[str],
    lot_code: Optional[str],
    expiry_date: Optional[date],
    lot_attributes: Optional[Dict[str, Any]],
    selection_mode: str,
    condition_code: str,
    operation_source: str,
    reason_code: Optional[str],
) -> Dict[str, Any]:
    """Write-off, found stock or a suspense move of named serials.

    The line decides: a serial already on a line is removed by naming it in any
    mode. Units without a serial are stamped first, which only IN_OUT and FULL
    products do: stamp then remove for a write-off, create then (for IN_OUT)
    clear for found stock, so the audit log records each serial.
    """
    selector = dict(
        product=product, owner_id=owner_id, location_id=location_id, container_id=container_id,
        receipt_id=receipt_id, lot_code=lot_code, expiry_date=expiry_date, condition_code=condition_code,
    )
    stamps_units = capture in serial_rules.ADJUSTMENT_CAPTURE_MODES
    result: Dict[str, Any] = {
        "source_inventory_ids": [], "destination_inventory_ids": [], "moved_quantity": 0,
        "adjusted_quantity": 0, "destination_location_id": None, "operation_type": "ADJUSTMENT",
    }

    if quantity_change > 0:
        if reconciliation_mode != "DIRECT":
            raise ValueError("Serials cannot be named when restoring stock from suspense")
        if not stamps_units:
            raise serial_rules.serial_rejection(f"Product {product.id} does not record serials on found stock")
        set_inventory_audit_action(
            session, change_type="ADJUSTMENT", change_source=operation_source, reason_code=reason_code,
        )
        ensure_single_owner_per_product_in_location(
            location_id=location_id, product_id=product.id, owner_id=owner_id, session=session,
        )
        created: List[Inventory] = []
        for index, serial in enumerate(serials):
            serial_rules.assert_serial_not_on_hand(session, product.id, serial, index=index)
            created.append(
                _build_adjustment_row(
                    session, product=product, owner_id=owner_id, location_id=location_id, quantity=1,
                    container_id=container_id, receipt_id=receipt_id, lot_code=lot_code,
                    expiry_date=expiry_date, lot_attributes=lot_attributes, condition_code=condition_code,
                    serial_number=serial,
                )
            )
        if capture != serial_rules.SERIAL_CAPTURE_FULL:
            # IN_OUT only knows serials in the warehouse, not where: the audit
            # log has recorded each unit arriving, so the stock merges normally.
            for row in created:
                row.serial_number = None
            session.flush()
            merge_inventory_records(
                location_id,
                change_source=_derive_change_source(
                    operation_source, default_source="engine.inventory.merge_inventory_records", suffix="merge",
                ),
                auto_commit=False,
            )
        result["destination_inventory_ids"] = [int(row.id) for row in created if _row_exists(row)]
        result["adjusted_quantity"] = len(serials)
        return result

    # A named unit is the one being lost, so it may be held or allocated:
    # holds are released and untasked allocations reallocated, as for bare
    # quantities. Allocation rows are locked before the serial lines.
    reducible_allocations = _lock_reducible_allocations(
        session, location_id=location_id, product_id=product.id, owner_id=owner_id,
    )
    result["released_short_hold_ids"] = []
    result["reallocated_allocation_ids"] = []
    result["requeued_orderline_ids"] = []

    def free(rows: List[Inventory], quantity: int) -> None:
        freed = _free_stock_for_reduction(
            session, entries=[{"rows": rows}], quantity=quantity, allocations=reducible_allocations,
        )
        result["released_short_hold_ids"].extend(freed["released_short_hold_ids"])
        result["reallocated_allocation_ids"].extend(freed["reallocated_allocation_ids"])
        result["requeued_orderline_ids"] = sorted(set(result["requeued_orderline_ids"]) | set(freed["requeued_orderline_ids"]))

    named: Dict[str, Inventory] = {}
    for index, serial in enumerate(serials):
        line = serial_rules.find_serial_line(session, product.id, serial, lock=True)
        if line is not None:
            try:
                _validate_named_serial_line(session, line, allow_allocated=True, **selector)
                free([line], 1)
            except ValueError as error:
                raise serial_rules.serial_rejection(str(error), serial=serial, index=index) from error
            named[serial] = line
        elif reconciliation_mode != "DIRECT" or not stamps_units:
            raise serial_rules.serial_rejection(
                f"Serial {serial} is not on hand at location {location_id}", serial=serial, index=index,
            )

    if reconciliation_mode == "SUSPEND":
        # Suspense moves are moves; the named lines move whole.
        set_inventory_audit_action(
            session, change_type=CHANGE_TYPE_SUSPENSE_MOVE, change_source=operation_source, reason_code=reason_code,
        )
        rows = [named[serial] for serial in serials]
        move_result = _move_quantity_from_group_entries(
            session,
            entries=[{"rows": rows}],
            to_location_id=suspense_location_id,
            quantity=len(rows),
            to_container=None,
            preserve_container_when_none=False,
        )
        result.update(
            source_inventory_ids=move_result["source_inventory_ids"],
            destination_inventory_ids=move_result["destination_inventory_ids"],
            moved_quantity=int(move_result["moved_quantity"]),
            destination_location_id=suspense_location_id,
            operation_type=CHANGE_TYPE_SUSPENSE_MOVE,
        )
        return result

    set_inventory_audit_action(
        session, change_type="ADJUSTMENT", change_source=operation_source, reason_code=reason_code,
    )
    unnamed = [serial for serial in serials if serial not in named]
    if unnamed:
        entries, effective_mode = _select_adjustment_groups(
            session, inventory_id=inventory_id, selection_mode=selection_mode, **selector,
        )
        _validate_adjustment_snapshot(entries, inventory_id=inventory_id, expected_quantity=expected_quantity)
        result["selection_mode"] = effective_mode
        candidates = [row for entry in entries for row in entry["rows"]]
        free(candidates, len(unnamed))
        for serial in unnamed:
            source = next(
                (
                    row for row in candidates
                    if row in session and int(row.quantity or 0) - _sum_active_allocations(session, row.id) > 0
                ),
                None,
            )
            if source is None:
                raise serial_rules.serial_rejection(
                    "Not enough unallocated stock without serials to write off",
                    serial=serial, index=serials.index(serial),
                )
            result["source_inventory_ids"].append(int(source.id))
            named[serial] = serial_rules.stamp_serial(session, source, serial)
    for serial in serials:
        line = named[serial]
        result["source_inventory_ids"].append(int(line.id))
        serial_rules.remove_serial_line(session, line)
    result["adjusted_quantity"] = len(serials)
    return result


def _row_exists(row: Inventory) -> bool:
    from sqlalchemy import inspect as sa_inspect

    state = sa_inspect(row)
    return state.persistent and not state.deleted


def adjust_inventory_row(
    inventory_id: int,
    delta_quantity: int,
    reason: Optional[str] = None,
    change_source: Optional[str] = None,
) -> Dict:
    """
    Adjust a single inventory row by delta_quantity.
    - Positive delta increases quantity (always allowed)
    - Negative delta decreases quantity, but only up to UNALLOCATED amount for that row
    - Refuses to make quantity negative
    Returns { inventory_id, new_quantity }
    """
    if isinstance(delta_quantity, int) and delta_quantity > 0:
        from Web.engine.allocation.opportunities import register_allocation_opportunity
        _opportunity_row = db.session.get(Inventory, int(inventory_id))
        if _opportunity_row is not None:
            register_allocation_opportunity(db.session, f"Stock added to {_opportunity_row.location_id}", location_ids=[_opportunity_row.location_id])
    session = db.session
    operation_source = _derive_change_source(
        change_source,
        default_source="engine.inventory.adjust_inventory_row",
    )
    set_inventory_audit_action(
        session,
        change_type="ADJUSTMENT",
        change_source=operation_source,
        reason_code=reason,
    )
    delta_quantity = _require_whole_int(delta_quantity, "delta_quantity")
    row = session.query(Inventory).with_for_update().populate_existing().filter(Inventory.id == inventory_id).first()
    if row is None:
        raise ValueError("Inventory row not found")
    if row.serial_number is not None and delta_quantity != 0:
        raise ValueError("Adjust a serial line by naming its serial")

    if delta_quantity == 0:
        return {"inventory_id": row.id, "new_quantity": int(row.quantity)}

    try:
        _lock_container_contents(session, [row.container_id], nowait=True)
        _lock_move_locations(session, [row.location_id], nowait=True)
        if delta_quantity > 0:
            assert_location_allows_in(
                session,
                row.location_id,
                operation="increase stock in this location",
            )
        else:
            assert_location_allows_out(
                session,
                row.location_id,
                operation="decrease stock from this location",
            )
        if delta_quantity > 0:
            row.quantity = int(row.quantity) + int(delta_quantity)
            row.last_moved = utc_now()
        else:
            # Negative adjustment must not exceed unallocated quantity
            active_alloc_qty = _sum_active_allocations(session, row.id)
            available = max(0, int(row.quantity) - int(active_alloc_qty))
            to_reduce = abs(int(delta_quantity))
            if to_reduce > available:
                raise ValueError("Cannot reduce allocated quantity; requested adjustment exceeds unallocated amount")
            new_qty = int(row.quantity) - to_reduce
            if new_qty < 0:
                raise ValueError("Adjustment would result in negative inventory quantity")
            row.quantity = new_qty
            row.last_moved = utc_now()

        session.commit()
        return {"inventory_id": row.id, "new_quantity": int(row.quantity)}
    except Exception:
        session.rollback()
        raise


def update_inventory_traceability(
    inventory_id: int,
    *,
    expiry_date=TRACEABILITY_UPDATE_UNSET,
    lot_attributes: Optional[Dict] = None,
    change_source: Optional[str] = None,
    reason_code: Optional[str] = None,
) -> Dict:
    session = db.session
    operation_source = _derive_change_source(
        change_source,
        default_source="engine.inventory.update_inventory_traceability",
    )
    set_inventory_audit_action(
        session,
        change_type="TRACEABILITY_UPDATE",
        change_source=operation_source,
        reason_code=reason_code,
    )

    try:
        # Discover the lot without locking stock first. Receipts hold the lot
        # lock before inserting their stock; waiting here must precede the
        # authoritative stock query so committed receipt layers are included.
        identity = session.query(Inventory.lot_id).filter(Inventory.id == inventory_id).first()
        if identity is None:
            raise ValueError("Inventory row not found")
        lot_id = identity[0]
        lock_lots(session, [lot_id])
        row = (
            session.query(Inventory)
            .options(joinedload(Inventory.product), joinedload(Inventory.lot))
            .with_for_update(of=Inventory)
            .populate_existing()
            .filter(Inventory.id == inventory_id)
            .first()
        )
        if row is None:
            raise ValueError("Inventory row not found")
        if row.lot_id != lot_id:
            raise ValueError("Inventory lot changed; refresh and try again")
        apply_inventory_traceability_update(
            session,
            row,
            expiry_date=expiry_date,
            lot_attributes=lot_attributes,
        )
        session.commit()
        session.refresh(row)
        return {
            "inventory_id": int(row.id),
            "lot_id": int(row.lot_id) if row.lot_id is not None else None,
            "expiry_date": row.expiry_date,
        }
    except Exception:
        session.rollback()
        raise
