from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple
from uuid import uuid4
import hashlib
import json

from Web.database import db
from Web.engine.inventory.service import adjust_inventory, release_location_short_holds
from Web.engine.quantities import whole_quantity
from Web.engine.tasks.service import (
    COUNT_CHECK_TASK_SUBTYPE,
    COMMITTING_COUNT_TASK_SUBTYPE,
    ensure_committing_location_count_task,
    finalize_task_header,
    is_committing_count_subtype,
)
from Web.models import CountResult, CountSubmission, Inventory, InventoryLots, Locations, Products, TaskDetail, TaskHeader
from sqlalchemy import or_


TERMINAL_TASK_STATUSES = {"COMPLETE", "CANCELLED"}
TERMINAL_TASK_DETAIL_STATUSES = {"COMPLETE", "CANCELLED", "SHORT"}
COUNT_MODE_CHECK = COUNT_CHECK_TASK_SUBTYPE
COUNT_MODE_COMMIT = COMMITTING_COUNT_TASK_SUBTYPE
VALID_COUNT_MODES = {COUNT_MODE_CHECK, COUNT_MODE_COMMIT}


class CountSubmissionValidationError(ValueError):
    pass


def _serial_line_error(message: str, *, index: Optional[int], serial: Any) -> CountSubmissionValidationError:
    """A count rejection about one serial line; ``index`` is its position in ``lines``."""
    error = CountSubmissionValidationError(message)
    error.serial_errors = [{"index": index, "serial": serial, "message": message}]
    return error


class CountSubmissionConflictError(ValueError):
    pass


class CountSubmissionNotFoundError(ValueError):
    pass


# location, product, owner, container, receipt, lot, expiry, condition, serial.
CountKey = Tuple[str, str, str, Optional[str], Optional[str], Optional[str], Optional[date], str, Optional[str]]


def _normalize_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _normalize_expiry_date(value: Any) -> Optional[date]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as exc:
        raise CountSubmissionValidationError("expiry_date must be a valid ISO date (YYYY-MM-DD)") from exc


def _normalized_task_status(value: Any) -> str:
    return str(value or "").strip().upper().replace(" ", "_")


def _count_key(
    *,
    location_id: str,
    product_id: str,
    owner_id: str,
    container_id: Optional[str],
    receipt_id: Optional[str],
    lot_code: Optional[str],
    expiry_date: Optional[date],
    condition_code: str = "GOOD",
    serial_number: Optional[str] = None,
) -> CountKey:
    normalized_location_id = _normalize_text(location_id)
    normalized_product_id = _normalize_text(product_id)
    normalized_owner_id = _normalize_text(owner_id)
    if normalized_location_id is None:
        raise CountSubmissionValidationError("location_id is required")
    if normalized_product_id is None:
        raise CountSubmissionValidationError("product_id is required")
    if normalized_owner_id is None:
        raise CountSubmissionValidationError("owner_id is required")

    return (
        normalized_location_id,
        normalized_product_id,
        normalized_owner_id,
        _normalize_text(container_id),
        _normalize_text(receipt_id),
        _normalize_text(lot_code),
        _normalize_expiry_date(expiry_date),
        str(condition_code or "GOOD").strip().upper(),
        # Each serial line is its own expected entry; lines without one group as before.
        _normalize_text(serial_number),
    )


def _selector_payload(key: CountKey) -> Dict[str, Any]:
    return {
        "location_id": key[0],
        "product_id": key[1],
        "owner_id": key[2],
        "container_id": key[3],
        "receipt_id": key[4],
        "lot_code": key[5],
        "expiry_date": key[6],
        "condition_code": key[7],
        "serial_number": key[8],
    }


def _selector_label(key: CountKey) -> str:
    parts = [f"product={key[1]}", f"owner={key[2]}", f"condition={key[7]}"]
    if key[3] is not None:
        parts.append(f"container={key[3]}")
    if key[4] is not None:
        parts.append(f"receipt={key[4]}")
    if key[5] is not None:
        parts.append(f"lot={key[5]}")
    if key[6] is not None:
        parts.append(f"expiry={key[6].isoformat()}")
    if key[8] is not None:
        parts.append(f"serial={key[8]}")
    return ", ".join(parts)


def _receipt_tracking_for_count(location_id: str, lines: Iterable[Dict[str, Any]]) -> Dict[str, bool]:
    product_ids = {_normalize_text(line.get("product_id")) for line in lines}
    existing_products = db.session.query(Inventory.product_id).filter(Inventory.location_id == location_id)
    products = db.session.query(Products).filter(
        or_(Products.id.in_(product_ids - {None}), Products.id.in_(existing_products))
    ).all()
    return {product.id: bool(product.receipt_tracked) for product in products}


def _count_scope(key: CountKey, receipt_tracking: Optional[Dict[str, bool]]) -> CountKey:
    # Receipts remain inventory layers even when operators do not track receipt IDs.
    # Keep owner/container/lot/expiry boundaries; only collapse untracked receipts.
    if receipt_tracking is not None and receipt_tracking.get(key[1], True) is False:
        return (*key[:4], None, *key[5:])
    return key


def _normalize_submitted_lines(
    *,
    location_id: str,
    lines: Iterable[Dict[str, Any]],
    receipt_tracking: Optional[Dict[str, bool]] = None,
    expected_serials: Optional[Dict[Tuple[str, str], str]] = None,
) -> Tuple[Dict[CountKey, Dict[str, Any]], List[CountKey]]:
    normalized_lines: Dict[CountKey, Dict[str, Any]] = {}
    ordered_keys: List[CountKey] = []
    seen_selectors = set()

    for index, line in enumerate(lines):
        serial_number = _count_line_serial(line, index, expected_serials or {})
        key = _count_key(
            location_id=location_id,
            product_id=line.get("product_id"),
            owner_id=line.get("owner_id"),
            container_id=line.get("container_id"),
            receipt_id=line.get("receipt_id"),
            lot_code=line.get("lot_code"),
            expiry_date=line.get("expiry_date"),
            condition_code=line.get("condition_code", "GOOD"),
            serial_number=serial_number,
        )
        if key in seen_selectors:
            raise CountSubmissionValidationError(
                f"Duplicate count line at lines[{index}] for {_selector_label(key)}"
            )

        seen_selectors.add(key)
        key = _count_scope(key, receipt_tracking)
        try:
            counted_quantity = whole_quantity(line.get("counted_quantity"), "counted_quantity")
        except ValueError as exc:
            raise CountSubmissionValidationError(str(exc)) from exc
        if counted_quantity < 0:
            raise CountSubmissionValidationError(f"counted_quantity at lines[{index}] cannot be negative")
        if serial_number is not None and counted_quantity > 1:
            raise _serial_line_error(
                f"A serial is one unit; counted_quantity at lines[{index}] must be 0 or 1",
                index=index, serial=line.get("serial_number"),
            )

        if key in normalized_lines:
            normalized_lines[key]["counted_quantity"] += counted_quantity
        else:
            normalized_lines[key] = {
                **_selector_payload(key),
                "counted_quantity": counted_quantity,
            }
            ordered_keys.append(key)

    return normalized_lines, ordered_keys


def _count_line_serial(line: Dict[str, Any], index: int, expected_serials: Dict[Tuple[str, str], str]) -> Optional[str]:
    """Normalise a counted serial and match it to the expected line's spelling."""
    from Web.engine.inventory import serials

    raw = line.get("serial_number")
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    product_id = _normalize_text(line.get("product_id"))
    try:
        serial = serials.normalise_serial(raw, product_id=product_id)
    except ValueError as exc:
        raise _serial_line_error(f"lines[{index}]: {exc}", index=index, serial=raw) from exc
    return expected_serials.get((product_id, serials.serial_key(serial)), serial)


def _expected_serials(expected_quantity_by_key: Dict[CountKey, int]) -> Dict[Tuple[str, str], str]:
    from Web.engine.inventory import serials

    return {(key[1], serials.serial_key(key[8])): key[8] for key in expected_quantity_by_key if key[8] is not None}


def _serial_counted_products(lines: Iterable[Dict[str, Any]]) -> set:
    """Products whose submission names serials; only they are counted serial by serial."""
    return {
        _normalize_text(line.get("product_id"))
        for line in lines
        if _normalize_text(line.get("serial_number")) is not None
    }


def _build_expected_quantity_by_key(
    location_id: str,
    receipt_tracking: Optional[Dict[str, bool]] = None,
    *,
    serial_counted_products: Iterable[str] = (),
    serial_quantity_by_key: Optional[Dict[CountKey, int]] = None,
    full_products: Iterable[str] = (),
    full_rows: Optional[Dict[str, List[Tuple[Inventory, CountKey]]]] = None,
) -> Dict[CountKey, int]:
    """Expected stock per count key.

    Serial lines are their own keys only for products counted by serial. For
    other products they count by quantity together with the product's other
    lines, so a quantity count of a packed serial carton matches as before;
    ``serial_quantity_by_key`` receives the serial units inside each such key.

    FULL products are counted serial by serial: their serial lines are left out
    of the keys and passed back in ``full_rows["serial"]``; their lines without
    a serial key as usual and are also listed in ``full_rows["unserialised"]``.
    """
    serial_counted_products = set(serial_counted_products)
    full_products = set(full_products)
    rows = (
        db.session.query(Inventory)
        .filter(Inventory.location_id == location_id)
        .with_for_update()
        .populate_existing()
        .all()
    )
    lot_ids = {int(row.lot_id) for row in rows if getattr(row, "lot_id", None) is not None}
    lot_by_id = {}
    if lot_ids:
        lot_by_id = {
            int(lot.id): lot.lot_code
            for lot in db.session.query(InventoryLots).filter(InventoryLots.id.in_(lot_ids)).all()
        }

    expected_quantity_by_key: Dict[CountKey, int] = {}
    for row in rows:
        quantity = int(getattr(row, "quantity", 0) or 0)
        if quantity == 0:
            continue

        key = _count_key(
            location_id=location_id,
            product_id=getattr(row, "product_id", None),
            owner_id=getattr(row, "owner_id", None),
            container_id=getattr(row, "container_id", None),
            receipt_id=getattr(row, "receipt_id", None),
            lot_code=lot_by_id.get(int(row.lot_id)) if getattr(row, "lot_id", None) is not None else None,
            expiry_date=getattr(row, "expiry_date", None),
            condition_code=getattr(row, "condition_code", "GOOD"),
            serial_number=(
                getattr(row, "serial_number", None)
                if getattr(row, "product_id", None) in serial_counted_products
                else None
            ),
        )
        key = _count_scope(key, receipt_tracking)
        if getattr(row, "product_id", None) in full_products:
            if getattr(row, "serial_number", None) is not None:
                full_rows["serial"].append((row, key[:8] + (row.serial_number,)))
                continue
            full_rows["unserialised"].append((row, key))
        expected_quantity_by_key[key] = expected_quantity_by_key.get(key, 0) + quantity
        if serial_quantity_by_key is not None and key[8] is None and getattr(row, "serial_number", None):
            serial_quantity_by_key[key] = serial_quantity_by_key.get(key, 0) + quantity

    return expected_quantity_by_key


# ---------------------------------------------------------------------------
# FULL serial counts
# ---------------------------------------------------------------------------

SERIAL_MATCHED = "MATCHED"
SERIAL_STAMPED = "STAMPED"
SERIAL_MISPLACED = "MISPLACED"
SERIAL_FOUND = "FOUND"
SERIAL_MISSING = "MISSING"
# Result fields that are not count_results columns; kept in the response and submission.
RESULT_EXTRA_FIELDS = ("serial_resolution", "from_location_id")


def _full_products_for_count(location_id: str, lines: Iterable[Dict[str, Any]]) -> set:
    """FULL products submitted or held in the location (read before any lock)."""
    from Web.engine.inventory.serials import SERIAL_CAPTURE_FULL

    submitted = {_normalize_text(line.get("product_id")) for line in lines} - {None}
    held = db.session.query(Inventory.product_id).filter(
        Inventory.location_id == location_id, Inventory.quantity != 0,
    )
    return {
        product_id
        for (product_id,) in db.session.query(Products.id).filter(
            or_(Products.id.in_(submitted), Products.id.in_(held)),
            Products.serial_capture == SERIAL_CAPTURE_FULL,
        ).all()
    }


def _split_full_scans(
    lines: List[Dict[str, Any]],
    full_products: set,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Separate FULL products' serial scans from the quantity lines.

    A FULL count must name serials: a product's units without a serial label
    are a quantity line, accepted when the same submission scans serials for
    the product or the line says ``unlabelled: true``. A quantity-only count of
    a FULL product is rejected, because an unlabelled unit could otherwise hide
    a missing serial.
    """
    from Web.engine.inventory import serials

    quantity_lines, quantity_indexes, scans = [], [], []
    scanned_products = set()
    seen = set()
    for index, line in enumerate(lines):
        product_id = _normalize_text(line.get("product_id"))
        raw_serial = line.get("serial_number")
        has_serial = not (raw_serial is None or (isinstance(raw_serial, str) and not raw_serial.strip()))
        if product_id not in full_products or not has_serial:
            quantity_lines.append(line)
            quantity_indexes.append(index)
            continue
        try:
            serial = serials.normalise_serial(raw_serial, product_id=product_id)
        except ValueError as exc:
            raise _serial_line_error(f"lines[{index}]: {exc}", index=index, serial=raw_serial) from exc
        token = (product_id, serials.serial_key(serial))
        if token in seen:
            raise _serial_line_error(
                f"Serial {serial} appears more than once at lines[{index}]", index=index, serial=raw_serial,
            )
        seen.add(token)
        raw_quantity = line.get("counted_quantity", 1)
        try:
            counted = whole_quantity(1 if raw_quantity is None else raw_quantity, "counted_quantity")
        except ValueError as exc:
            raise CountSubmissionValidationError(str(exc)) from exc
        if counted not in (0, 1):
            raise _serial_line_error(
                f"A serial is one unit; counted_quantity at lines[{index}] must be 0 or 1",
                index=index, serial=raw_serial,
            )
        if _normalize_text(line.get("owner_id")) is None:
            raise CountSubmissionValidationError("owner_id is required")
        if counted:
            scanned_products.add(product_id)
        scans.append({**line, "index": index, "product_id": product_id, "serial_number": serial,
                      "counted_quantity": counted})
    for index, line in zip(quantity_indexes, quantity_lines):
        product_id = _normalize_text(line.get("product_id"))
        if product_id not in full_products or product_id in scanned_products or line.get("unlabelled"):
            continue
        try:
            counted = whole_quantity(line.get("counted_quantity"), "counted_quantity")
        except ValueError as exc:
            raise CountSubmissionValidationError(str(exc)) from exc
        if counted > 0:
            raise _serial_line_error(
                f"Product {product_id} tracks every unit by serial: scan the serial of each unit, and "
                "count units with no serial label as unlabelled (unlabelled: true)",
                index=index, serial=None,
            )
    return quantity_lines, scans


def _scan_matches_row(scan: Dict[str, Any], row: Inventory, key: CountKey) -> bool:
    """Whether a scan's stated selectors (owner always; others when given) fit a stock line."""
    if _normalize_text(scan.get("owner_id")) != key[2]:
        return False
    checks = (
        ("container_id", key[3]), ("receipt_id", key[4]), ("lot_code", key[5]),
    )
    for field, value in checks:
        if _normalize_text(scan.get(field)) is not None and _normalize_text(scan.get(field)) != value:
            return False
    if scan.get("expiry_date") not in (None, "") and _normalize_expiry_date(scan.get("expiry_date")) != key[6]:
        return False
    if scan.get("condition_code") is not None and str(scan["condition_code"]).strip().upper() != key[7]:
        return False
    return True


def _scan_key(location_id: str, scan: Dict[str, Any], receipt_tracking: Dict[str, bool]) -> CountKey:
    return _count_scope(
        _count_key(
            location_id=location_id,
            product_id=scan["product_id"],
            owner_id=scan.get("owner_id"),
            container_id=scan.get("container_id"),
            receipt_id=scan.get("receipt_id"),
            lot_code=scan.get("lot_code"),
            expiry_date=scan.get("expiry_date"),
            condition_code=scan.get("condition_code", "GOOD"),
            serial_number=scan["serial_number"],
        ),
        receipt_tracking,
    )


def _misplaced_key(location_id: str, scan: Dict[str, Any], line: Inventory, receipt_tracking) -> CountKey:
    lot_code = getattr(getattr(line, "lot", None), "lot_code", None)
    return _count_scope(
        _count_key(
            location_id=location_id,
            product_id=line.product_id,
            owner_id=line.owner_id,
            container_id=scan.get("container_id"),
            receipt_id=line.receipt_id,
            lot_code=lot_code,
            expiry_date=line.expiry_date,
            condition_code=line.condition_code,
            serial_number=line.serial_number,
        ),
        receipt_tracking,
    )


def _resolve_full_serial_count(
    *,
    location_id: str,
    scans: List[Dict[str, Any]],
    full_rows: Dict[str, List[Tuple[Inventory, CountKey]]],
    expected_quantity_by_key: Dict[CountKey, int],
    receipt_tracking: Dict[str, bool],
) -> List[Dict[str, Any]]:
    """Resolve each FULL scan; returns one entry per serial result.

    A scan matching a serial line in the location is MATCHED. Otherwise, in
    order: STAMPED onto an unallocated unit without a serial in the location
    (stock from before the switch to FULL; its quantity key expects one unit
    less), MISPLACED when the serial is on hand elsewhere (its line moves here),
    or FOUND (+1). Expected serial lines not scanned are MISSING (-1). The
    same rules apply to check and committing counts; only posting writes.
    """
    from Web.engine.inventory import serials
    from Web.engine.inventory.service import _sum_active_allocations

    expected_serial = {
        (row.product_id, serials.serial_key(row.serial_number)): (row, key) for row, key in full_rows["serial"]
    }
    stampable = [
        [row, key, max(0, int(row.quantity or 0) - int(_sum_active_allocations(db.session, row.id)))]
        for row, key in full_rows["unserialised"]
        if int(row.quantity or 0) > 0
    ]
    # Serial lines elsewhere for every scan not expected here: one query per product.
    unexpected: Dict[str, List[str]] = {}
    for scan in scans:
        if scan["counted_quantity"] and (scan["product_id"], serials.serial_key(scan["serial_number"])) not in expected_serial:
            unexpected.setdefault(scan["product_id"], []).append(scan["serial_number"])
    lines_elsewhere = {
        (product_id, key): line
        for product_id, values in unexpected.items()
        for key, line in serials.find_serial_lines(db.session, product_id, values).items()
    }
    resolved: List[Dict[str, Any]] = []
    matched = set()
    for scan in scans:
        token = (scan["product_id"], serials.serial_key(scan["serial_number"]))
        if not scan["counted_quantity"]:
            continue  # Named as not found: an expected line is reported missing below.
        if token in expected_serial:
            row, key = expected_serial[token]
            matched.add(token)
            resolved.append(dict(resolution=SERIAL_MATCHED, key=key, counted=1, expected=1, row=row, scan=scan))
            continue
        candidate = next(
            (
                entry for entry in stampable
                if entry[0].product_id == scan["product_id"] and entry[2] > 0
                and _scan_matches_row(scan, entry[0], entry[1])
            ),
            None,
        )
        if candidate is not None:
            row, key = candidate[0], candidate[1]
            candidate[2] -= 1
            expected_quantity_by_key[key] = expected_quantity_by_key.get(key, 0) - 1
            resolved.append(dict(
                resolution=SERIAL_STAMPED, key=key[:8] + (scan["serial_number"],), counted=1, expected=1,
                row=row, scan=scan,
            ))
            continue
        elsewhere = lines_elsewhere.get(token)
        if elsewhere is not None and elsewhere.location_id is not None and str(elsewhere.location_id) != location_id:
            resolved.append(dict(
                resolution=SERIAL_MISPLACED, key=_misplaced_key(location_id, scan, elsewhere, receipt_tracking),
                counted=1, expected=1, row=elsewhere, scan=scan, from_location_id=elsewhere.location_id,
            ))
            continue
        resolved.append(dict(
            resolution=SERIAL_FOUND, key=_scan_key(location_id, scan, receipt_tracking), counted=1, expected=0,
            row=None, scan=scan,
        ))
    for token, (row, key) in expected_serial.items():
        if token not in matched:
            resolved.append(dict(resolution=SERIAL_MISSING, key=key, counted=0, expected=1, row=row, scan=None))
    return resolved


def _serial_result_rows(
    resolved: List[Dict[str, Any]],
    *,
    submission_id: str,
    task_header_id: Optional[int],
    counted_by_user_id: int,
    counted_at: datetime,
) -> List[Dict[str, Any]]:
    rows = []
    for entry in resolved:
        key = entry["key"]
        rows.append({
            "submission_id": submission_id,
            "task_header_id": task_header_id,
            "location_id": key[0],
            "product_id": key[1],
            "owner_id": key[2],
            "container_id": key[3],
            "receipt_id": key[4],
            "lot_code": key[5],
            "expiry_date": key[6],
            "condition_code": key[7],
            "serial_number": key[8],
            "counted_quantity": entry["counted"],
            "expected_quantity": entry["expected"],
            "variance_quantity": entry["counted"] - entry["expected"],
            "counted_by_user_id": counted_by_user_id,
            "counted_at": counted_at,
            "serial_resolution": entry["resolution"],
            **({"from_location_id": entry["from_location_id"]} if entry.get("from_location_id") else {}),
        })
    return rows


def _post_full_serial_count(
    resolved: List[Dict[str, Any]],
    *,
    location_id: str,
    reason_code: str,
    change_source: str,
) -> List[str]:
    """Write a committing FULL count: stamps, misplaced moves, found and missing serials.

    Returns the order lines a missing serial took stock from (queued for allocation).

    Runs before the quantity variances post, so stamped units are serial lines
    by then and a quantity shortfall never takes them. Serial locks for these
    products were taken before the location lock.
    """
    from Web.audit import set_inventory_audit_action
    from Web.engine.inventory import serials
    from Web.engine.inventory.locking import lock_locations
    from Web.engine.inventory.service import _move_quantity_from_group_entries, _sum_active_allocations
    from Web.engine.location_lock import assert_location_allows_in, assert_location_allows_out

    session = db.session
    stamps = [entry for entry in resolved if entry["resolution"] == SERIAL_STAMPED]
    if stamps:
        set_inventory_audit_action(
            session, change_type="SERIAL_STAMP", change_source=change_source, reason_code=reason_code,
        )
        for entry in stamps:
            serials.stamp_serial(session, entry["row"], entry["key"][8])
    for entry in (item for item in resolved if item["resolution"] == SERIAL_MISPLACED):
        line = serials.find_serial_line(session, entry["row"].product_id, entry["row"].serial_number, lock=True)
        from_location = entry["from_location_id"]
        if line is None or str(line.location_id) != str(from_location):
            raise CountSubmissionConflictError(
                f"Serial {entry['key'][8]} moved while counting; count the location again"
            )
        packed = serials.packed_carton_holding(session, line.container_id)
        if packed or _sum_active_allocations(session, line.id) > 0:
            raise CountSubmissionConflictError(
                f"Serial {line.serial_number} is {'in packed carton ' + packed if packed else 'allocated'} at "
                f"{from_location}; resolve that work before counting it here"
            )
        # The counted location is already locked; wait only briefly for the other one.
        lock_locations(session, [from_location], nowait=True)
        assert_location_allows_out(session, from_location, operation="move a misplaced serial out of this location")
        assert_location_allows_in(session, location_id, operation="move a misplaced serial into this location")
        to_container = _normalize_text(entry["scan"].get("container_id"))
        if to_container and (
            session.query(Inventory.id)
            .filter(Inventory.container_id == to_container, Inventory.location_id != location_id, Inventory.quantity != 0)
            .first()
        ):
            raise CountSubmissionConflictError(f"Container {to_container} holds stock in another location")
        set_inventory_audit_action(session, change_type="MOVE", change_source=change_source, reason_code=reason_code)
        _move_quantity_from_group_entries(
            session,
            entries=[{"rows": [line]}],
            to_location_id=location_id,
            quantity=1,
            to_container=to_container,
            preserve_container_when_none=False,
        )
    requeued: Set[str] = set()
    for entry in resolved:
        if entry["resolution"] not in (SERIAL_FOUND, SERIAL_MISSING):
            continue
        key = entry["key"]
        row = entry["row"]
        adjusted = adjust_inventory(
            product_id=key[1],
            location_id=location_id,
            owner_id=key[2],
            quantity_change=1 if entry["resolution"] == SERIAL_FOUND else -1,
            reason_code=reason_code,
            reconciliation_mode="DIRECT",
            selection_mode="STRICT",
            container_id=key[3] if row is None else row.container_id,
            receipt_id=key[4] if row is None else row.receipt_id,
            lot_code=key[5],
            expiry_date=key[6],
            condition_code=key[7],
            serial_numbers=[key[8]],
            change_source=change_source,
            auto_commit=False,
        )
        requeued.update(adjusted.get("requeued_orderline_ids") or [])
    return sorted(requeued)


def _build_result_rows(
    *,
    location_id: str,
    submission_id: str,
    task_header_id: Optional[int],
    counted_by_user_id: int,
    counted_at: datetime,
    submitted_lines_by_key: Dict[CountKey, Dict[str, Any]],
    ordered_submitted_keys: List[CountKey],
    expected_quantity_by_key: Dict[CountKey, int],
) -> List[Dict[str, Any]]:
    ordered_keys = list(ordered_submitted_keys)
    ordered_keys.extend(
        key
        for key in sorted(expected_quantity_by_key.keys(), key=_selector_label)
        if key not in submitted_lines_by_key
    )

    result_rows: List[Dict[str, Any]] = []
    for key in ordered_keys:
        submitted_line = submitted_lines_by_key.get(key)
        expected_quantity = int(expected_quantity_by_key.get(key, 0))
        counted_quantity = int(submitted_line["counted_quantity"]) if submitted_line else 0
        variance_quantity = counted_quantity - expected_quantity

        result_rows.append(
            {
                "submission_id": submission_id,
                "task_header_id": task_header_id,
                "location_id": location_id,
                "product_id": key[1],
                "owner_id": key[2],
                "container_id": key[3],
                "receipt_id": key[4],
                "lot_code": key[5],
                "expiry_date": key[6],
                "condition_code": key[7],
                "serial_number": key[8],
                "counted_quantity": counted_quantity,
                "expected_quantity": expected_quantity,
                "variance_quantity": variance_quantity,
                "counted_by_user_id": counted_by_user_id,
                "counted_at": counted_at,
            }
        )

    return result_rows


def _result_row_key(row: Dict[str, Any]) -> CountKey:
    return (
        row.get("location_id"), row.get("product_id"), row.get("owner_id"), row.get("container_id"),
        row.get("receipt_id"), row.get("lot_code"), row.get("expiry_date"), row.get("condition_code"),
        row.get("serial_number"),
    )


def _load_task_header_for_count(task_header_id: int, location_id: str, counted_by_user_id: int) -> TaskHeader:
    header = (
        db.session.query(TaskHeader)
        .filter(TaskHeader.id == int(task_header_id))
        .with_for_update()
        .first()
    )
    if header is None:
        raise CountSubmissionNotFoundError(f"Task header {task_header_id} not found")

    if str(getattr(header, "task_type", "") or "").strip().upper() != "COUNT":
        raise CountSubmissionConflictError(f"Task header {task_header_id} is not a COUNT task")

    header_status = _normalized_task_status(getattr(header, "status", None))
    if header_status in TERMINAL_TASK_STATUSES:
        raise CountSubmissionConflictError(
            f"Task header {task_header_id} is already {header_status.lower()}"
        )

    header_user_id = getattr(header, "user_id", None)
    if header_user_id is not None and int(header_user_id) != int(counted_by_user_id):
        raise CountSubmissionConflictError(
            f"Task header {task_header_id} is assigned to user {header_user_id}"
        )

    details = list(header.details)

    detail_locations = {
        _normalize_text(detail.from_location_id or detail.to_location_id)
        for detail in details
        if _normalize_text(detail.from_location_id or detail.to_location_id) is not None
    }
    if not detail_locations:
        raise CountSubmissionValidationError(
            f"Task header {task_header_id} does not define a count location"
        )
    if detail_locations != {location_id}:
        raise CountSubmissionConflictError(
            f"Task header {task_header_id} is not for location {location_id}"
        )

    return header


def _complete_count_task(header: TaskHeader, counted_by_user_id: int, counted_at: datetime) -> None:
    for detail in header.details:
        if _normalized_task_status(getattr(detail, "status", None)) in TERMINAL_TASK_DETAIL_STATUSES:
            continue
        detail.status = "COMPLETE"
        if detail.actual_quantity is None:
            detail.actual_quantity = 0

    if header.user_id is None:
        header.user_id = counted_by_user_id
    if header.assigned_at is None:
        header.assigned_at = counted_at
    finalize_task_header(db.session, header, completed_at=counted_at)


def _persist_count_results(result_rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    persisted_rows: List[CountResult] = []
    extras: List[Dict[str, Any]] = []
    for row in result_rows:
        count_result = CountResult(**{key: value for key, value in row.items() if key not in RESULT_EXTRA_FIELDS})
        db.session.add(count_result)
        persisted_rows.append(count_result)
        extras.append({key: row[key] for key in RESULT_EXTRA_FIELDS if key in row})

    db.session.flush()

    serialized_rows: List[Dict[str, Any]] = []
    for count_result, extra in zip(persisted_rows, extras):
        serialized_rows.append(
            {
                **extra,
                "id": int(count_result.id),
                "submission_id": count_result.submission_id,
                "task_header_id": count_result.task_header_id,
                "location_id": count_result.location_id,
                "product_id": count_result.product_id,
                "owner_id": count_result.owner_id,
                "container_id": count_result.container_id,
                "receipt_id": count_result.receipt_id,
                "lot_code": count_result.lot_code,
                "expiry_date": count_result.expiry_date,
                "condition_code": count_result.condition_code,
                "serial_number": count_result.serial_number,
                "counted_quantity": int(count_result.counted_quantity),
                "expected_quantity": int(count_result.expected_quantity),
                "variance_quantity": int(count_result.variance_quantity),
                "counted_by_user_id": int(count_result.counted_by_user_id),
                "counted_at": count_result.counted_at,
            }
        )

    return serialized_rows


def _summary_for_result_rows(result_rows: List[Dict[str, Any]], *, posted: bool) -> Dict[str, int]:
    total_lines = len(result_rows)
    variance_lines = sum(1 for row in result_rows if int(row["variance_quantity"]) != 0)
    matched_lines = total_lines - variance_lines
    return {
        "total_lines": total_lines,
        "matched_lines": matched_lines,
        "variance_lines": variance_lines,
        "posted_lines": variance_lines if posted else 0,
        "total_counted_quantity": sum(int(row["counted_quantity"]) for row in result_rows),
        "total_expected_quantity": sum(int(row["expected_quantity"]) for row in result_rows),
    }


def _normalize_count_mode(value: Any) -> Optional[str]:
    normalized = _normalize_text(value)
    if normalized is None:
        return None
    normalized = normalized.upper().replace(" ", "_")
    if normalized not in VALID_COUNT_MODES:
        raise CountSubmissionValidationError(
            f"count_mode must be one of {sorted(VALID_COUNT_MODES)}"
        )
    return normalized


def resolve_count_mode(
    *,
    count_mode: Optional[str] = None,
    task_subtype: Optional[str] = None,
    post_adjustments: Optional[bool] = None,
) -> str:
    explicit = _normalize_count_mode(count_mode)
    if explicit is not None:
        return explicit

    if task_subtype is not None and str(task_subtype).strip():
        return COUNT_MODE_COMMIT if is_committing_count_subtype(task_subtype) else COUNT_MODE_CHECK

    if post_adjustments is True:
        return COUNT_MODE_COMMIT
    return COUNT_MODE_CHECK


def _create_count_task_for_submission(
    *,
    location_id: str,
    count_mode: str,
    counted_by_user_id: int,
    counted_at: datetime,
    reference: Optional[str] = None,
) -> TaskHeader:
    header = TaskHeader(
        task_type="COUNT",
        task_subtype=count_mode,
        reference=reference or f"{count_mode} {location_id}",
        status="IN_PROGRESS",
        priority=50,
        user_id=int(counted_by_user_id),
        assigned_at=counted_at,
    )
    db.session.add(header)
    db.session.flush()
    db.session.add(
        TaskDetail(
            task_header_id=header.id,
            sequence=1,
            status="IN_PROGRESS",
            from_location_id=location_id,
        )
    )
    db.session.flush()
    return header


def location_revision(location_id, *, lock=False):
    # PostgreSQL changes xmin on every row update, including a pick followed by a return.
    from sqlalchemy import literal_column
    query = db.session.query(Inventory.id, literal_column("xmin::text")).filter(
        Inventory.location_id == location_id, Inventory.quantity > 0,
    ).order_by(Inventory.id)
    if lock:
        query = query.with_for_update()
    snapshot = [(row_id, version) for row_id, version in query]
    return hashlib.sha256(json.dumps([location_id, snapshot]).encode()).hexdigest()


def submit_location_count(
    *,
    location_id: str,
    lines: Optional[List[Dict[str, Any]]],
    counted_by_user_id: int,
    task_header_id: Optional[int] = None,
    post_adjustments: Optional[bool] = None,
    count_mode: Optional[str] = None,
    reason_code: Optional[str] = None,
    reconciliation_mode: Optional[str] = None,
    change_source: Optional[str] = None,
    create_task_if_missing: bool = True,
    stock_revision: Optional[str] = None,
    confirm_empty: bool = False,
    auto_commit: bool = True,
) -> Dict[str, Any]:
    normalized_location_id = _normalize_text(location_id)
    if normalized_location_id is None:
        raise CountSubmissionValidationError("location_id is required")

    lines = list(lines or [])
    full_candidates = _full_products_for_count(normalized_location_id, lines)
    serial_counted = _serial_counted_products(lines) | full_candidates
    if serial_counted:
        # Posting may move, stamp, create or remove any of these products' serial
        # lines (FULL products are always counted by serial); take their serial
        # locks before the location and stock locks, as every serial writer does.
        from Web.engine.inventory.serials import lock_all_serial_buckets, lock_product_serial_modes
        lock_all_serial_buckets(db.session, sorted(serial_counted))
        # Stamps and found serials depend on the products being FULL: hold
        # their modes until commit, before the location and stock locks.
        lock_product_serial_modes(db.session, serial_counted)

    location_exists = (
        db.session.query(Locations.id)
        .filter(Locations.id == normalized_location_id)
        # The location is the serialization point even when it has no stock.
        # Keep this lock through the snapshot, reconciliation, and task commit.
        .with_for_update()
        .scalar()
    )
    if location_exists is None:
        raise CountSubmissionNotFoundError(f"Location {normalized_location_id} not found")

    task_header = None
    if task_header_id is not None:
        task_header = _load_task_header_for_count(
            task_header_id=int(task_header_id),
            location_id=normalized_location_id,
            counted_by_user_id=int(counted_by_user_id),
        )

    resolved_count_mode = resolve_count_mode(
        count_mode=count_mode,
        task_subtype=getattr(task_header, "task_subtype", None) if task_header is not None else None,
        post_adjustments=post_adjustments,
    )
    should_post = resolved_count_mode == COUNT_MODE_COMMIT
    normalized_reason_code = _normalize_text(reason_code)
    # Committing counts always use suspense reconciliation.
    normalized_reconciliation_mode = "SUSPEND" if should_post else (
        _normalize_text(reconciliation_mode) or "SUSPEND"
    )
    if should_post and normalized_reason_code is None:
        raise CountSubmissionValidationError("reason_code is required when count_mode is COUNT")
    if task_header is not None:
        task_is_committing = is_committing_count_subtype(getattr(task_header, "task_subtype", None))
        if should_post != task_is_committing:
            raise CountSubmissionConflictError(
                f"Task header {task_header.id} subtype "
                f"{getattr(task_header, 'task_subtype', None)!r} does not match count_mode {resolved_count_mode}"
            )

    if should_post and not lines and not confirm_empty:
        raise CountSubmissionValidationError("Confirm the location is empty before posting")
    if should_post and stock_revision is not None:
        if not stock_revision or location_revision(normalized_location_id, lock=True) != stock_revision:
            raise CountSubmissionConflictError("Stock changed during counting. Cancel and recount the location.")

    released_hold_ids: List[int] = []
    requeued_orderline_ids: Set[str] = set()
    if should_post:
        # The count decides what is really here: release short-pick holds so
        # found units become allocatable and missing ones can post as a loss.
        released_hold_ids = release_location_short_holds(db.session, normalized_location_id)

    from Web.engine.inventory.conditions import validate_condition
    for line in lines or []:
        if line.get('condition_code') is not None:
            try:
                line['condition_code'] = validate_condition(db.session, line['condition_code'], active=False)
            except ValueError as exc:
                raise CountSubmissionValidationError(str(exc)) from exc
    counted_at = datetime.now(timezone.utc)
    submission_id = str(uuid4())
    receipt_tracking = _receipt_tracking_for_count(normalized_location_id, lines)
    # Read the modes again under the location lock: every FULL product counted
    # here must already hold its serial locks.
    full_products = _full_products_for_count(normalized_location_id, lines)
    if full_products - full_candidates:
        raise CountSubmissionConflictError("A product's serial mode changed while counting; submit the count again")
    quantity_lines, full_scans = _split_full_scans(lines, full_products)
    serial_quantity_by_key: Dict[CountKey, int] = {}
    full_rows: Dict[str, List[Tuple[Inventory, CountKey]]] = {"serial": [], "unserialised": []}
    expected_quantity_by_key = _build_expected_quantity_by_key(
        normalized_location_id,
        receipt_tracking,
        serial_counted_products=_serial_counted_products(quantity_lines) - full_products,
        serial_quantity_by_key=serial_quantity_by_key,
        full_products=full_products,
        full_rows=full_rows,
    )
    normalized_lines, ordered_keys = _normalize_submitted_lines(
        location_id=normalized_location_id,
        lines=quantity_lines,
        receipt_tracking=receipt_tracking,
        expected_serials=_expected_serials(expected_quantity_by_key),
    )
    if any(key[7] != 'GOOD' for key in expected_quantity_by_key) and any(
        'condition_code' not in line for line in quantity_lines
    ):
        raise CountSubmissionValidationError('This location contains multiple stock conditions; specify condition_code on every count line')
    resolved_serials = (
        _resolve_full_serial_count(
            location_id=normalized_location_id,
            scans=full_scans,
            full_rows=full_rows,
            expected_quantity_by_key=expected_quantity_by_key,
            receipt_tracking=receipt_tracking,
        )
        if full_products
        else []
    )
    for key in [key for key, quantity in expected_quantity_by_key.items() if quantity <= 0]:
        if key not in normalized_lines:
            del expected_quantity_by_key[key]  # Every unit was stamped by a scan.
    result_rows = _build_result_rows(
        location_id=normalized_location_id,
        submission_id=submission_id,
        task_header_id=int(task_header.id) if task_header is not None else None,
        counted_by_user_id=int(counted_by_user_id),
        counted_at=counted_at,
        submitted_lines_by_key=normalized_lines,
        ordered_submitted_keys=ordered_keys,
        expected_quantity_by_key=expected_quantity_by_key,
    ) + _serial_result_rows(
        resolved_serials,
        submission_id=submission_id,
        task_header_id=int(task_header.id) if task_header is not None else None,
        counted_by_user_id=int(counted_by_user_id),
        counted_at=counted_at,
    )

    follow_up_count: Optional[Dict[str, Optional[int]]] = None

    try:
        if task_header is None and create_task_if_missing:
            task_header = _create_count_task_for_submission(
                location_id=normalized_location_id,
                count_mode=resolved_count_mode,
                counted_by_user_id=int(counted_by_user_id),
                counted_at=counted_at,
            )
            for row in result_rows:
                row["task_header_id"] = int(task_header.id)

        if should_post:
            if resolved_serials:
                requeued_orderline_ids.update(_post_full_serial_count(
                    resolved_serials,
                    location_id=normalized_location_id,
                    reason_code=normalized_reason_code,
                    change_source=change_source or "engine.counts.submit_location_count",
                ))
            for row in result_rows:
                if row.get("serial_resolution") or int(row["variance_quantity"]) == 0:
                    continue  # FULL serial results posted above.
                if row.get("serial_number") is not None and int(row["variance_quantity"]) > 0:
                    # Found serials need FULL serial counts or a found-stock adjustment.
                    raise _serial_line_error(
                        f"Serial {row['serial_number']} is not expected here; record it as found stock with its serial",
                        index=None, serial=row["serial_number"],
                    )
                shortfall = -int(row["variance_quantity"])
                serial_units = serial_quantity_by_key.get(_result_row_key(row), 0)
                if serial_units and shortfall > int(row.get("expected_quantity") or 0) - serial_units:
                    # Posting never adjusts a serial line by quantity.
                    raise CountSubmissionConflictError(
                        f"The shortfall of {shortfall} for {row['product_id']} exceeds the stock without serials; "
                        "count this location by serial"
                    )
                adjusted = adjust_inventory(
                    product_id=row["product_id"],
                    location_id=normalized_location_id,
                    owner_id=row["owner_id"],
                    quantity_change=int(row["variance_quantity"]),
                    reason_code=normalized_reason_code,
                    reconciliation_mode=normalized_reconciliation_mode,
                    # Untracked receipt layers share one physical count. Reconcile
                    # shortages/surpluses through the existing deterministic FIFO policy.
                    selection_mode="STRICT" if receipt_tracking.get(row["product_id"], True) else "FIFO",
                    container_id=row["container_id"],
                    receipt_id=row["receipt_id"],
                    lot_code=row["lot_code"],
                    expiry_date=row["expiry_date"],
                    condition_code=row["condition_code"],
                    # A missing serial line is moved by naming its serial; quantities
                    # never take stock from serial lines.
                    serial_numbers=[row["serial_number"]] if row.get("serial_number") is not None else None,
                    # The quantity part of a FULL serial count posts as today.
                    count_variance=row["product_id"] in full_products,
                    change_source=change_source or "engine.counts.submit_location_count",
                    auto_commit=False,
                )
                requeued_orderline_ids.update(adjusted.get("requeued_orderline_ids") or [])

        variance_lines = sum(1 for row in result_rows if int(row["variance_quantity"]) != 0)
        misplaced_serials = any(row.get("serial_resolution") == SERIAL_MISPLACED for row in result_rows)
        if not should_post and variance_lines == 0 and not misplaced_serials:
            # A check that matches every expected unit, held ones included,
            # proves the units a picker reported missing are here.
            released_hold_ids = release_location_short_holds(db.session, normalized_location_id)
        if resolved_count_mode == COUNT_MODE_CHECK and (variance_lines > 0 or misplaced_serials):
            source_task_id = int(task_header.id) if task_header is not None else None
            follow_up_count = ensure_committing_location_count_task(
                db.session,
                location_id=normalized_location_id,
                note=(
                    f"[{counted_at.isoformat()}] Raised from mismatched COUNT_CHECK"
                    + (f" task_header={source_task_id}" if source_task_id is not None else "")
                ),
                reference=f"COUNT {normalized_location_id}",
                priority=getattr(task_header, "priority", None) if task_header is not None else 50,
            )

        if task_header is not None:
            _complete_count_task(task_header, int(counted_by_user_id), counted_at)

        serialized_rows = _persist_count_results(result_rows)
        response = {
            'submission_id': submission_id,
            'task_header_id': int(task_header.id) if task_header is not None else None,
            'location_id': normalized_location_id,
            'count_mode': resolved_count_mode,
            'posted': bool(should_post),
            'results': serialized_rows,
            'summary': _summary_for_result_rows(serialized_rows, posted=bool(should_post)),
            'released_short_hold_ids': released_hold_ids,
            # The caller passes these to reallocate_orderlines() after this commits.
            'requeued_orderline_ids': sorted(requeued_orderline_ids),
        }
        if follow_up_count is not None:
            response['follow_up_count_task_header_id'] = follow_up_count.get('count_task_header_id')
            response['follow_up_count_task_created'] = bool(follow_up_count.get('count_task_created'))
        # Persist the complete outcome in the stock transaction, including empty
        # counts and mode/posting metadata that cannot be recovered from lines.
        db.session.add(CountSubmission(
            id=submission_id, task_header_id=response['task_header_id'],
            location_id=normalized_location_id, counted_by_user_id=int(counted_by_user_id),
            counted_at=counted_at, count_mode=resolved_count_mode, posted=bool(should_post),
            result=json.loads(json.dumps(response, default=lambda value: value.isoformat())),
        ))
        if auto_commit:
            db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    return response
