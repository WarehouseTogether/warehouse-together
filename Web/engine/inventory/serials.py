"""Serial numbers: normalisation, stamping, unpick clearing and status.

A serialised unit is an inventory line with quantity 1 and a ``serial_number``.
Two inputs drive serial handling and must not be confused:

* the line's ``serial_number`` decides how that line is handled (it never
  merges or splits and is removed only by naming its serial), whatever the
  product's mode is now;
* the product's ``serial_capture`` only decides when a process must ask for
  serials for units that have none yet.

Every serial lookup goes through this module. Nothing else reads serial
history directly, so a serial master table can be added later without
changing callers.
"""

from __future__ import annotations

import re
import unicodedata
import zlib
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from sqlalchemy import Text, and_, cast, func, or_, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

from Web.database import db
from Web.models import (
    Allocations,
    Containers,
    Inventory,
    InventoryTransactionLog,
    OutboundShipmentLines,
    ProductBarcode,
    Products,
    Receipts,
)
from Web.engine.allocation_statuses import ACTIVE_ALLOCATION_STATUSES

SERIAL_CAPTURE_NONE = "NONE"
SERIAL_CAPTURE_IN = "IN"
SERIAL_CAPTURE_OUT = "OUT"
SERIAL_CAPTURE_IN_OUT = "IN_OUT"
SERIAL_CAPTURE_FULL = "FULL"
SERIAL_CAPTURE_MODES = (
    SERIAL_CAPTURE_NONE,
    SERIAL_CAPTURE_IN,
    SERIAL_CAPTURE_OUT,
    SERIAL_CAPTURE_IN_OUT,
    SERIAL_CAPTURE_FULL,
)
# Modes that ask for serials for units without one, per process.
RECEIPT_CAPTURE_MODES = frozenset({SERIAL_CAPTURE_IN, SERIAL_CAPTURE_IN_OUT, SERIAL_CAPTURE_FULL})
PACK_CAPTURE_MODES = frozenset({SERIAL_CAPTURE_OUT, SERIAL_CAPTURE_IN_OUT, SERIAL_CAPTURE_FULL})
ADJUSTMENT_CAPTURE_MODES = frozenset({SERIAL_CAPTURE_IN_OUT, SERIAL_CAPTURE_FULL})

STATUS_ON_HAND = "ON_HAND"
STATUS_IN_WAREHOUSE = "IN_WAREHOUSE"
STATUS_SHIPPED = "SHIPPED"
STATUS_REMOVED = "REMOVED"
STATUS_UNKNOWN = "UNKNOWN"

MAX_SERIAL_LENGTH = 50
GS1_GROUP_SEPARATOR = "\x1d"
GS1_SERIAL_AI = "21"
GS1_GTIN_AI = "01"
# Symbology identifiers that announce GS1 data (GS1-128, DataBar, DataMatrix, QR, DotCode).
_GS1_SYMBOLOGY_IDS = {"]C1", "]e0", "]d2", "]Q3", "]J1"}
_SYMBOLOGY_ID = re.compile(r"^\][A-Za-z][0-9A-Za-z]")
_BRACKETED_AI = re.compile(r"\((\d{2,4})\)([^(]*)")
_PRINTABLE_ASCII = re.compile(r"^[\x20-\x7e]+$")
# Predefined data lengths (GS1 General Specifications, figure 7.8.5-2) by AI prefix.
_FIXED_DATA_LENGTHS = {
    "00": 18, "01": 14, "02": 14, "03": 14, "04": 16,
    "11": 6, "12": 6, "13": 6, "14": 6, "15": 6, "16": 6, "17": 6, "18": 6, "19": 6,
    "20": 2, "31": 6, "32": 6, "33": 6, "34": 6, "35": 6, "36": 6, "41": 13,
}
_THREE_DIGIT_AI_PREFIXES = {"23", "24", "25", "40", "41", "42", "43", "71"}
_FOUR_DIGIT_AI_PREFIXES = {"31", "32", "33", "34", "35", "36", "39", "70", "72", "80", "81", "82"}


class SerialError(ValueError):
    """A serial is invalid or not acceptable for the requested operation."""


class SerialValidationError(SerialError):
    """Serials rejected by a request, with one entry per serial for API clients.

    ``serial_errors`` entries are ``{"index", "serial", "message"}``: the
    position in the request's serial list (``None`` when the problem is the
    list itself or the position is not known here), the serial as sent (or as
    normalised when only that is known) and the reason. The exception message
    is the first entry's message, as before.
    """

    def __init__(self, message: str, serial_errors: Optional[Sequence[Dict[str, Any]]] = None):
        super().__init__(message)
        self.serial_errors: List[Dict[str, Any]] = list(serial_errors or [])


# Stable code on per-serial error entries when a supervisor override would accept the serial.
SERIAL_OVERRIDE_REQUIRED = "SERIAL_OVERRIDE_REQUIRED"


class SerialStatusBlocked(SerialValidationError):
    """The IN_OUT status check rejected a serial; a supervisor may override.

    Its entries carry ``code: SERIAL_OVERRIDE_REQUIRED``.
    """


def serial_rejection(
    message: str,
    *,
    serial: Any = None,
    index: Optional[int] = None,
    error_class=SerialValidationError,
    **extra: Any,
) -> SerialValidationError:
    """A ``SerialValidationError`` (or subclass) for one rejected serial."""
    return error_class(message, [{"index": index, "serial": serial, "message": message, **extra}])


def attach_serial_error(error: BaseException, *, serial: Any = None, index: Optional[int] = None, **extra) -> None:
    """Record the serial an exception of another type (a swap rejection, say) is about."""
    if not getattr(error, "serial_errors", None):
        error.serial_errors = [{"index": index, "serial": serial, "message": str(error), **extra}]


def serial_error_details(error: BaseException, sent: Optional[Sequence[Any]] = None) -> Optional[List[Dict[str, Any]]]:
    """The per-serial details carried by ``error`` or an exception it was raised from.

    ``sent`` is the request's serial list: entries report the serial as sent,
    and entries with no index are matched to it by serial key.
    """
    seen = set()
    current: Optional[BaseException] = error
    details = None
    serial_related = False
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if hasattr(current, "serial_errors"):
            serial_related = True
            if current.serial_errors:
                details = [dict(entry) for entry in current.serial_errors]
                break
        current = current.__cause__ or current.__context__
    if not details:
        if not serial_related:
            return None
        # A serial rejection about the request as a whole (a count mismatch, say).
        details = [{"index": None, "serial": None, "message": str(error)}]
    if sent:
        keys = []
        for value in sent:
            try:
                keys.append(serial_key(normalise_serial(value)) if value is not None else None)
            except SerialError:
                keys.append(None)
        for entry in details:
            index = entry.get("index")
            if isinstance(index, int) and 0 <= index < len(sent):
                entry["serial"] = sent[index]
                continue
            if index is None and entry.get("serial") is not None:
                try:
                    key = serial_key(normalise_serial(entry["serial"]))
                except SerialError:
                    continue
                if key in keys:
                    entry["index"] = keys.index(key)
                    entry["serial"] = sent[entry["index"]]
    return details


SERIAL_CONSTRAINTS = (
    "uq_inventory_product_serial",
    "ck_inventory_serial_number_ascii",
    "ck_inventory_serial_number",
    "ck_inventory_serial_quantity",
    "ck_outbound_shipment_lines_serial_ascii",
)


def integrity_conflict_message(error: Exception) -> str:
    """A client message for a stock write rejected by a database constraint."""
    detail = str(getattr(error, "orig", None) or error)
    if "uq_inventory_product_serial" in detail:
        return "A serial in this request is already on hand; refresh and try again"
    if any(name in detail for name in SERIAL_CONSTRAINTS):
        return "A serial in this request is not valid for this stock line"
    return "Stock changed while saving; refresh and try again"


# ---------------------------------------------------------------------------
# Modes
# ---------------------------------------------------------------------------

def _mode(value: Any) -> str:
    mode = str(value or SERIAL_CAPTURE_NONE).strip().upper()
    if mode not in SERIAL_CAPTURE_MODES:
        raise SerialError(f"Unknown serial capture mode {mode!r}")
    return mode


def capture_mode(product: Any) -> str:
    """The product's capture mode, read at event time."""
    return _mode(getattr(product, "serial_capture", None))


def product_capture_mode(product_id: str, session=None) -> str:
    session = session or db.session
    return _mode(session.query(Products.serial_capture).filter(Products.id == product_id).scalar())


def lock_product_serial_mode(session, product_id: str, *, expected: Optional[str] = None) -> str:
    """Read the product's capture mode under ``FOR SHARE`` and keep it until the transaction ends.

    Every writer that creates or stamps serial lines because of the mode calls
    this after its serial bucket locks and before any stock row lock, and
    decides with the value returned. A mode change (an UPDATE of the product
    row) then waits for in-flight writers; on leaving FULL its trigger only
    stamps ``serial_clear_requested_at``, and the ``serial_mode_sweep``
    Scheduler job later clears what they committed, in short batches that take
    the same locks in the same order. Writers that start later see the new
    mode. Shared locks don't conflict with each other, and neither the mode
    change nor the sweep waits for a product row while holding stock rows, so
    the order "serial buckets, product (share), stock rows" has no cycle.

    ``expected`` is a mode the caller already acted on (read before the lock);
    if the locked mode differs the request is rejected so it can be retried.
    """
    value = (
        session.query(Products.serial_capture)
        .filter(Products.id == product_id)
        .with_for_update(read=True)
        .scalar()
    )
    mode = _mode(value)
    if expected is not None and mode != _mode(expected):
        raise SerialError(
            f"Product {product_id}'s serial capture mode changed from {_mode(expected)} to {mode}; try again"
        )
    return mode


def lock_product_serial_modes(session, product_ids: Iterable[str]) -> Dict[str, str]:
    """``lock_product_serial_mode`` for several products, in sorted order."""
    return {product_id: lock_product_serial_mode(session, product_id) for product_id in sorted(set(product_ids))}


# ---------------------------------------------------------------------------
# Normalisation
# ---------------------------------------------------------------------------

def _ai_length(data: str) -> int:
    prefix = data[:2]
    if prefix in _FOUR_DIGIT_AI_PREFIXES:
        return 4
    if prefix in _THREE_DIGIT_AI_PREFIXES:
        return 3
    return 2


def _parse_element_string(data: str) -> Dict[str, str]:
    """Split raw GS1 element-string data separated by FNC1 (the group separator)."""
    elements: Dict[str, str] = {}
    position = 0
    data = data.lstrip(GS1_GROUP_SEPARATOR)
    while position < len(data):
        if data[position] == GS1_GROUP_SEPARATOR:
            position += 1
            continue
        ai_length = _ai_length(data[position:])
        ai = data[position:position + ai_length]
        if len(ai) != ai_length or not ai.isdigit():
            raise SerialError("The GS1 barcode could not be read; scan the serial number on its own")
        position += ai_length
        fixed = _FIXED_DATA_LENGTHS.get(ai[:2])
        if fixed is not None:
            value = data[position:position + fixed]
            if len(value) != fixed:
                raise SerialError("The GS1 barcode could not be read; scan the serial number on its own")
            position += fixed
            # A separator after a predefined-length field is tolerated.
        else:
            end = data.find(GS1_GROUP_SEPARATOR, position)
            end = len(data) if end < 0 else end
            value = data[position:end]
            position = end
        elements[ai] = value
    return elements


def parse_gs1(raw: str) -> Optional[Dict[str, str]]:
    """Return the application identifiers in a GS1 scan, or None for a plain value.

    Recognises human-readable "(01)...(21)..." text, and raw GS1-128 or GS1
    DataMatrix data marked by a GS1 symbology identifier or containing FNC1
    group separators.
    """
    data = raw
    identifier = _SYMBOLOGY_ID.match(data)
    if identifier:
        if identifier.group(0) not in _GS1_SYMBOLOGY_IDS:
            return None
        data = data[3:]
    elif data.startswith("(") and _BRACKETED_AI.match(data):
        elements = {}
        consumed = 0
        for match in _BRACKETED_AI.finditer(data):
            if match.start() != consumed:
                raise SerialError("The GS1 barcode could not be read; scan the serial number on its own")
            elements[match.group(1)] = match.group(2).rstrip(GS1_GROUP_SEPARATOR)
            consumed = match.end()
        if consumed != len(data):
            raise SerialError("The GS1 barcode could not be read; scan the serial number on its own")
        return elements
    elif GS1_GROUP_SEPARATOR not in data:
        return None
    return _parse_element_string(data)


def _gtin14(value: str) -> Optional[str]:
    digits = str(value or "").strip()
    if not digits.isdigit() or len(digits) not in (8, 12, 13, 14):
        return None
    return digits.zfill(14)


def _check_gtin(session, product_id: str, gtin: str) -> None:
    label_gtin = _gtin14(gtin)
    barcodes = [
        barcode
        for (barcode,) in session.query(ProductBarcode.barcode)
        .filter(ProductBarcode.product_id == product_id, ProductBarcode.active.isnot(False))
        .all()
    ]
    if not barcodes:
        return  # Nothing to compare against; the serial itself is still read from (21).
    if label_gtin is None or label_gtin not in {_gtin14(barcode) for barcode in barcodes}:
        raise SerialError(f"The label's GTIN {gtin} does not match product {product_id}")


def _clean(value: str) -> str:
    # Remove control characters, including the GS1 group separator, then trim.
    cleaned = "".join(ch for ch in value if unicodedata.category(ch) != "Cc")
    return cleaned.strip()


def normalise_serial(value: Any, *, product_id: Optional[str] = None, session=None) -> str:
    """Return the serial as scanned: GS1 (21) extracted, cleaned, case kept."""
    if value is None or isinstance(value, bool) or not isinstance(value, (str, int)):
        raise SerialError("Serial numbers must be text")
    raw = str(value).strip(" \t\r\n")
    elements = parse_gs1(raw)
    if elements is None and _SYMBOLOGY_ID.match(raw):
        raw = raw[3:]  # A scanner prefix for a non-GS1 symbology is not part of the serial.
    if elements is not None:
        if GS1_SERIAL_AI not in elements:
            raise SerialError("The GS1 barcode has no serial number (21)")
        if GS1_GTIN_AI in elements and product_id is not None:
            _check_gtin(session or db.session, product_id, elements[GS1_GTIN_AI])
        raw = elements[GS1_SERIAL_AI]
    serial = _clean(raw)
    if not serial:
        raise SerialError("Serial number is blank")
    if len(serial) > MAX_SERIAL_LENGTH:
        raise SerialError(
            f"Serial number is longer than {MAX_SERIAL_LENGTH} characters; scan the serial on its own"
        )
    if not _PRINTABLE_ASCII.match(serial):
        # GS1 serials (AI 21) are an ASCII subset. ASCII also keeps case-insensitive
        # matching identical in Python and in PostgreSQL's upper().
        raise SerialError("Serial numbers may contain printable ASCII characters only")
    return serial


def serial_key(serial: str) -> str:
    """The matching key: serials compare case-insensitively."""
    return str(serial).upper()


def reject_duplicate_serials(serials: Iterable[str], sent: Optional[Sequence[Any]] = None) -> None:
    seen = set()
    for index, serial in enumerate(serials):
        key = serial_key(serial)
        if key in seen:
            raise serial_rejection(
                f"Serial {serial} appears more than once in this request",
                serial=sent[index] if sent is not None else serial, index=index,
            )
        seen.add(key)


def normalise_serials(
    values: Optional[Sequence[Any]],
    *,
    product_id: Optional[str] = None,
    session=None,
    expected_count: Optional[int] = None,
) -> List[str]:
    """Normalise every serial in one request and reject duplicate keys.

    Raises ``SerialValidationError`` listing every serial that fails
    normalisation; its message is the first failure's, as before.
    """
    if values is None:
        values = []
    if isinstance(values, (str, bytes)) or not isinstance(values, (list, tuple)):
        raise serial_rejection("serial_numbers must be a list")
    serials, problems = [], []
    for index, value in enumerate(values):
        try:
            serials.append(normalise_serial(value, product_id=product_id, session=session))
        except SerialError as error:
            problems.append({"index": index, "serial": value, "message": str(error)})
    if problems:
        raise SerialValidationError(problems[0]["message"], problems)
    if expected_count is not None and len(serials) != int(expected_count):
        raise serial_rejection(f"Scan one serial per unit: expected {int(expected_count)}, got {len(serials)}")
    reject_duplicate_serials(serials, sent=values)
    return serials


# ---------------------------------------------------------------------------
# Stock lines
# ---------------------------------------------------------------------------

def _serial_match(column, serial: str):
    return func.upper(column) == func.upper(serial)


def find_serial_line(session, product_id: str, serial: str, *, lock: bool = False) -> Optional[Inventory]:
    query = session.query(Inventory).filter(
        Inventory.product_id == product_id,
        Inventory.serial_number.isnot(None),
        _serial_match(Inventory.serial_number, serial),
    )
    if lock:
        query = query.with_for_update().populate_existing()
    return query.first()


def find_serial_lines(session, product_id: str, serials: Iterable[str]) -> Dict[str, Inventory]:
    """``find_serial_line`` for many serials of one product, keyed by serial key (one query)."""
    keys = sorted({serial_key(serial) for serial in serials})
    if not keys:
        return {}
    return {
        serial_key(line.serial_number): line
        for line in session.query(Inventory).filter(
            Inventory.product_id == product_id,
            Inventory.serial_number.isnot(None),
            _any_key(Inventory.serial_number, keys),
        )
    }


def _active_allocated_quantity(session, inventory_id) -> int:
    if inventory_id is None:
        return 0
    return int(
        session.query(func.coalesce(func.sum(Allocations.quantity), 0))
        .filter(Allocations.inventory_id == inventory_id, Allocations.status.in_(ACTIVE_ALLOCATION_STATUSES))
        .scalar()
        or 0
    )


def _allocated_inventory_ids(session, inventory_ids: Iterable[int]) -> Set[int]:
    """The lines among ``inventory_ids`` with an active allocation."""
    ids = sorted({int(value) for value in inventory_ids if value is not None})
    if not ids:
        return set()
    return {
        int(inventory_id)
        for (inventory_id,) in session.query(Allocations.inventory_id)
        .filter(Allocations.inventory_id.in_(ids), Allocations.status.in_(ACTIVE_ALLOCATION_STATUSES))
        .group_by(Allocations.inventory_id)
        .having(func.sum(Allocations.quantity) > 0)
    }


def assert_serial_not_on_hand(session, product_id: str, serial: str, *, index: Optional[int] = None) -> None:
    if find_serial_line(session, product_id, serial) is not None:
        raise serial_rejection(f"Serial {serial} is already on hand for product {product_id}", serial=serial, index=index)


def stamp_serial(session, row: Inventory, serial: str) -> Inventory:
    """Split one unallocated unit off ``row`` onto a new line carrying ``serial``.

    The serial is set before the new line is saved, so the audit trigger records
    the unit arriving with its serial. The unique index rejects a serial that is
    already on hand. The caller holds the source row lock and audit context.
    """
    from Web.engine.inventory.retirement import retire_inventory_row
    from Web.engine.inventory.service import _create_split_from_row

    if row.serial_number is not None:
        raise SerialError("This stock line already has a serial")
    lock_serials(session, row.product_id, [serial])
    available = int(row.quantity or 0) - _active_allocated_quantity(session, row.id)
    if available < 1:
        raise serial_rejection("No unallocated unit is available to take this serial", serial=serial)
    assert_serial_not_on_hand(session, row.product_id, serial)
    new_row = _create_split_from_row(
        session, row, 1, row.location_id, row.container_id, serial_number=serial,
    )
    new_row.creation_date = row.creation_date
    session.flush()
    if int(row.quantity or 0) == 0 and _active_allocated_quantity(session, row.id) == 0:
        retire_inventory_row(session, row)
        session.flush()
    return new_row


def remove_serial_line(session, row: Inventory) -> None:
    """Remove a quantity-1 serial line, so the audit log records the serial leaving."""
    from Web.engine.inventory.retirement import retire_inventory_row

    if row.serial_number is None:
        raise SerialError("Only serial lines can be removed by serial")
    if _active_allocated_quantity(session, row.id) > 0:
        raise serial_rejection(
            f"Serial {row.serial_number} is allocated; release its allocation first", serial=row.serial_number,
        )
    referenced = session.query(Allocations.id).filter(Allocations.inventory_id == row.id).first()
    if referenced is None:
        session.delete(row)
    else:
        row.quantity = 0
        retire_inventory_row(session, row)
    session.flush()


def packed_carton_holding(session, container_id: Optional[str]) -> Optional[str]:
    """The packed carton holding ``container_id``: itself or an ancestor (cycle-safe)."""
    seen = set()
    current = container_id
    while current and current not in seen:
        seen.add(current)
        container = session.get(Containers, current)
        if container is None:
            return None
        if container.packing_close is not None:
            return str(current)
        current = container.parent_container_id
    return None


def _is_packed_carton(session, container_id: Optional[str]) -> bool:
    if not container_id:
        return False
    return (
        session.query(Containers.id)
        .filter(Containers.id == container_id, Containers.packing_close.isnot(None))
        .first()
        is not None
    )


def clear_unpicked_serials(
    session,
    rows: Iterable[Optional[Inventory]],
    *,
    previous_containers: Optional[Dict[int, Optional[str]]] = None,
    allocated_ids: Optional[Iterable[int]] = None,
    cache: Optional[Dict[str, Any]] = None,
) -> List[int]:
    """Clear serials stamped at carton close once the unit is unpicked.

    For products that are not FULL, a serial stamped at carton close is valid
    only while the line stays in its packed carton and stays allocated. The
    line is unpicked when it is moved out of a packed carton, or when it no
    longer has an active allocation. Moving the whole carton keeps the line in
    it, so the serial stays. FULL lines keep their serials.

    ``previous_containers`` maps an inventory id to its container before the
    operation. Returns the ids of the cleared lines, which then merge as
    ordinary stock; the audit log keeps the serial in their history.
    ``allocated_ids`` are lines the caller knows have an active allocation.
    ``cache`` lets a caller that clears line by line within one transaction
    share the product mode and packed-carton lookups between calls.
    """
    previous_containers = previous_containers or {}
    allocated = set(allocated_ids or ())
    cache = cache if cache is not None else {}
    modes: Dict[str, str] = cache.setdefault("modes", {})
    packed: Dict[str, bool] = cache.setdefault("packed", {})
    candidates: List[Tuple[Inventory, bool]] = []
    for row in rows:
        if row is None or getattr(row, "serial_number", None) is None:
            continue
        mode = modes.get(row.product_id)
        if mode is None:
            mode = modes[row.product_id] = product_capture_mode(row.product_id, session)
        if mode == SERIAL_CAPTURE_FULL:
            continue
        previous = previous_containers.get(row.id, row.container_id) if row.id is not None else row.container_id
        leaving_carton = False
        if previous is not None and row.container_id != previous:
            if previous not in packed:
                packed[previous] = _is_packed_carton(session, previous)
            leaving_carton = packed[previous]
        if not leaving_carton and row.id in allocated:
            continue
        candidates.append((row, leaving_carton))
    # One query for every line whose allocation the caller didn't vouch for.
    unknown = [row.id for row, leaving_carton in candidates if not leaving_carton and row.id is not None]
    if unknown:
        allocated.update(_allocated_inventory_ids(session, unknown))
    cleared: List[int] = []
    for row, leaving_carton in candidates:
        if not leaving_carton and row.id in allocated:
            continue
        row.serial_number = None
        cleared.append(row.id)
    if cleared:
        # Record the clear before any merge can delete the row in the same flush.
        session.flush()
    return cleared


def clear_serials_for_allocations(session, allocations: Iterable[Allocations]) -> List[int]:
    """Deallocation hook: clear serials on lines whose allocation was released."""
    inventory_ids = sorted({
        int(a.inventory_id) for a in allocations if getattr(a, "inventory_id", None) is not None
    })
    if not inventory_ids:
        return []
    session.flush()
    rows = (
        session.query(Inventory)
        .filter(Inventory.id.in_(inventory_ids), Inventory.serial_number.isnot(None))
        .with_for_update()
        .all()
    )
    return clear_unpicked_serials(session, rows)


SERIAL_LOCK_BUCKETS = 16


def serial_lock_bucket(serial: str) -> int:
    """Stable bucket for a serial key; equal keys always share a bucket."""
    return zlib.crc32(serial_key(serial).encode("ascii", "replace")) % SERIAL_LOCK_BUCKETS


def _take_serial_bucket_locks(session, buckets: Iterable[Tuple[str, int]]) -> None:
    for product_id, bucket in sorted(set(buckets)):
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"serial:{product_id}:{bucket}"},
        )


def lock_serial_pairs(session, pairs: Iterable[Tuple[str, str]]) -> None:
    """Serialize writers of the same serials until the transaction ends.

    Each (product, serial) maps to one of ``SERIAL_LOCK_BUCKETS`` buckets per
    product, and one transaction-scoped advisory lock is taken per distinct
    (product, bucket) in sorted order: at most 16 locks per product, however
    many serials. Concurrent receipts, found stock, stamps and carton closes of
    one serial therefore run their status checks one after another.

    Lock order: callers take these locks before any stock row, allocation or
    location lock. Taking a lock already held in the transaction never waits.
    """
    _take_serial_bucket_locks(session, ((product_id, serial_lock_bucket(serial)) for product_id, serial in pairs))


def lock_serials(session, product_id: str, serials: Iterable[str]) -> None:
    lock_serial_pairs(session, ((product_id, serial) for serial in serials))


def lock_all_serial_buckets(session, product_ids: Iterable[str]) -> None:
    """Every serial of these products, for callers that only learn which serials later."""
    _take_serial_bucket_locks(
        session, ((product_id, bucket) for product_id in product_ids for bucket in range(SERIAL_LOCK_BUCKETS)),
    )


_KNOWN_SERIALS_SQL = text("""
WITH events AS (
    SELECT upper(keys.value) AS key, r.received_date AS at, 0 AS rank, 0::bigint AS ord, true AS arrived
    FROM wms.inbound_receipts r
    CROSS JOIN LATERAL jsonb_array_elements_text(r.received_attributes -> 'serial_keys') AS keys(value)
    WHERE r.product_id = :product_id
      AND r.received_attributes ? 'serial_keys'
      AND r.received_date IS NOT NULL
      AND (CAST(:since AS timestamptz) IS NULL OR r.received_date >= :since)
    UNION ALL
    SELECT upper(l.serial_number), l.changed_at, 1, l.id, l.quantity_change > 0
    FROM wms.inventory_transaction_log l
    WHERE l.serial_number IS NOT NULL
      AND COALESCE(l.to_product_id, l.from_product_id) = :product_id
      AND (l.quantity_change > 0 OR (l.quantity_change < 0 AND COALESCE(l.change_type, '') <> 'SHIPMENT'))
      AND (CAST(:since AS timestamptz) IS NULL OR l.changed_at >= :since)
    UNION ALL
    SELECT upper(s.serial_number_snapshot), s.shipped_at, 2, 0, false
    FROM wms.outbound_shipment_lines s
    WHERE s.product_id_snapshot = :product_id
      AND s.serial_number_snapshot IS NOT NULL
      AND s.shipped_at IS NOT NULL
      AND (CAST(:since AS timestamptz) IS NULL OR s.shipped_at >= :since)
), latest AS (
    SELECT DISTINCT ON (key) key, arrived FROM events ORDER BY key, at DESC, rank DESC, ord DESC
), known AS (
    SELECT key FROM latest WHERE arrived
    UNION
    SELECT upper(serial_number) FROM wms.inventory
    WHERE product_id = :product_id AND serial_number IS NOT NULL
)
SELECT
    (SELECT COALESCE(sum(quantity), 0) FROM wms.inventory WHERE product_id = :product_id AND quantity > 0)
        AS on_hand,
    (SELECT count(*) FROM known) AS known
""")


def serial_stock_summary(session, product_id: str) -> Dict[str, Any]:
    """Units on hand with and without a serial, for the product screen.

    After a switch into FULL, existing stock has no serials; each unit gets one
    at its next pick, carton close or count. ``units_without_serial`` is what
    is still to be converted. Only stock in a location counts.
    """
    product = session.get(Products, product_id)
    if product is None:
        raise SerialError(f"Product {product_id} not found")
    row = (
        session.query(
            func.coalesce(func.sum(Inventory.quantity), 0),
            func.coalesce(func.sum(Inventory.quantity).filter(Inventory.serial_number.isnot(None)), 0),
            func.count(Inventory.id).filter(Inventory.serial_number.isnot(None)),
        )
        .filter(Inventory.product_id == product_id, Inventory.quantity > 0, Inventory.location_id.isnot(None))
        .one()
    )
    on_hand, serialised, serial_lines = (int(value or 0) for value in row)
    return {
        "product_id": product.id,
        "serial_capture": capture_mode(product),
        "serial_capture_changed_at": product.serial_capture_changed_at,
        "units_on_hand": on_hand,
        "units_with_serial": serialised,
        "units_without_serial": on_hand - serialised,
        "serial_lines": serial_lines,
    }


def has_units_without_known_serial(session, product_id: str) -> bool:
    """Whether more units are on hand than the product has serials ON_HAND or IN_WAREHOUSE.

    Then some unit on hand has no recorded serial (stock from before IN_OUT, or
    a count gain), so the IN_OUT carton-close check warns instead of blocking.
    This is the set-based form of ``serial_status`` over the same sources. Only
    events since the product's last mode change count: serials recorded under
    another mode (such as IN, which never records them leaving) say nothing
    about the stock on hand now. Serial lines on hand always count.
    """
    since = session.query(Products.serial_capture_changed_at).filter(Products.id == product_id).scalar()
    # Cheap bound first: serial lines on hand are always known, so when they
    # cover every unit on hand no history needs reading.
    on_hand, serial_lines = session.execute(_ON_HAND_AND_SERIAL_LINES_SQL, {"product_id": product_id}).one()
    if int(on_hand or 0) <= int(serial_lines or 0):
        return False
    # The exact count sorts every serial event since the mode change; give
    # that one statement enough memory to sort without spilling to disk.
    previous = session.execute(text("SELECT current_setting('work_mem')")).scalar()
    session.execute(text("SELECT set_config('work_mem', :value, true)"), {"value": _KNOWN_SERIALS_WORK_MEM})
    try:
        row = session.execute(_KNOWN_SERIALS_SQL, {"product_id": product_id, "since": since}).one()
    finally:
        session.execute(text("SELECT set_config('work_mem', :value, true)"), {"value": previous})
    return int(row.on_hand or 0) > int(row.known or 0)


_KNOWN_SERIALS_WORK_MEM = "128MB"
_ON_HAND_AND_SERIAL_LINES_SQL = text("""
SELECT
    COALESCE(sum(quantity) FILTER (WHERE quantity > 0), 0) AS on_hand,
    count(*) FILTER (WHERE serial_number IS NOT NULL) AS serial_lines
FROM wms.inventory
WHERE product_id = :product_id
""")


# ---------------------------------------------------------------------------
# Status and history
# ---------------------------------------------------------------------------

def _receipt_serial_filter(serial: str):
    keys_expression = Receipts.received_attributes.op("->")(text("'serial_keys'"))
    return and_(
        Receipts.received_attributes.has_key("serial_keys"),
        keys_expression.op("@>")(cast([serial_key(serial)], JSONB)),
    )


def _audit_serial_query(session, product_id: str, serial: str):
    return session.query(InventoryTransactionLog).filter(
        InventoryTransactionLog.serial_number.isnot(None),
        # Matches ix_inventory_transaction_log_serial_number.
        func.coalesce(InventoryTransactionLog.to_product_id, InventoryTransactionLog.from_product_id) == product_id,
        _serial_match(InventoryTransactionLog.serial_number, serial),
    )


def _shipment_serial_query(session, product_id: str, serial: str):
    return session.query(OutboundShipmentLines).filter(
        OutboundShipmentLines.product_id_snapshot == product_id,
        OutboundShipmentLines.serial_number_snapshot.isnot(None),
        _serial_match(OutboundShipmentLines.serial_number_snapshot, serial),
    )


def _not_shipment(column):
    return or_(column.is_(None), column != "SHIPMENT")


def _sort_token(event: Dict[str, Any]):
    # Ties (one transaction stamping then removing) resolve by source then id.
    rank = {"receipt": 0, "audit": 1, "shipment": 2}[event["source"]]
    return (event["at"], rank, event.get("_order", 0))


def _receipt_event(receipt: Receipts) -> Dict[str, Any]:
    return {
        "source": "receipt", "status": STATUS_IN_WAREHOUSE, "at": receipt.received_date,
        "receipt_id": receipt.id, "receipt_type": receipt.receipt_type, "_order": 0,
    }


def _audit_event(entry: InventoryTransactionLog) -> Dict[str, Any]:
    change = int(entry.quantity_change or 0)
    if change > 0:
        status = STATUS_IN_WAREHOUSE
    elif change < 0 and entry.change_type != "SHIPMENT":
        status = STATUS_REMOVED
    else:
        status = None
    return {
        "source": "audit", "status": status, "at": entry.changed_at, "transaction_log_id": entry.id,
        "inventory_id": entry.inventory_id, "event_type": entry.event_type, "change_type": entry.change_type,
        "quantity_change": change, "location_id": entry.to_location_id or entry.from_location_id,
        "container_id": entry.to_container_id or entry.from_container_id, "_order": int(entry.id),
    }


def _shipment_event(line: OutboundShipmentLines) -> Dict[str, Any]:
    return {
        "source": "shipment", "status": STATUS_SHIPPED, "at": line.shipped_at, "shipment_line_id": line.id,
        "outbound_shipment_id": line.outbound_shipment_id, "order_id": line.order_id_snapshot,
        "orderline_id": line.orderline_id, "_order": 0,
    }


def _public(event: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if event is None:
        return None
    return {key: value for key, value in event.items() if not key.startswith("_")}


def serial_status(product_id: str, serial: str, *, session=None) -> Dict[str, Any]:
    """Return the serial's status, the record that decided it and when.

    ON_HAND when an inventory line holds the serial key. Otherwise the latest
    event decides: a receipt or an arrival on stock means IN_WAREHOUSE, a
    dispatched shipment line SHIPPED, and a removal other than a shipment
    REMOVED. With no events the status is UNKNOWN.
    """
    session = session or db.session
    serial = normalise_serial(serial)
    return serial_status_many(session, product_id, [serial])[serial_key(serial)]


_RECEIPT_SERIAL_KEYS_SQL = text("""
SELECT DISTINCT ON (keys.value) keys.value AS key, r.id, r.received_date, r.receipt_type
FROM wms.inbound_receipts r
CROSS JOIN LATERAL jsonb_array_elements_text(r.received_attributes -> 'serial_keys') AS keys(value)
WHERE r.product_id = :product_id
  AND r.received_attributes ? 'serial_keys'
  AND (r.received_attributes -> 'serial_keys') ?| CAST(:keys AS text[])
  AND r.received_date IS NOT NULL
  AND keys.value = ANY(CAST(:keys AS text[]))
ORDER BY keys.value, r.received_date DESC
""")


def _any_key(column, keys: List[str]):
    """``upper(column) = ANY(:keys)``: one index scan per source for many serials."""
    return func.upper(column) == func.any(cast(keys, ARRAY(Text)))


def serial_status_many(session, product_id: str, serials: Iterable[str]) -> Dict[str, Dict[str, Any]]:
    """``serial_status`` for many serials of one product, keyed by serial key.

    Same rules and result as ``serial_status`` for each serial, with one query
    per source (stock lines, receipts, audit log, shipment lines) however many
    serials are asked about. Sources after the stock lines are read only for
    serials that are not on hand.
    """
    session = session or db.session
    results: Dict[str, Dict[str, Any]] = {}
    for value in serials:
        serial = normalise_serial(value)
        key = serial_key(serial)
        if key not in results:
            results[key] = {"product_id": product_id, "serial_number": serial, "serial_key": key}
    if not results:
        return results

    for line in (
        session.query(Inventory)
        .filter(
            Inventory.product_id == product_id,
            Inventory.serial_number.isnot(None),
            _any_key(Inventory.serial_number, list(results)),
        )
        .all()
    ):
        result = results.get(serial_key(line.serial_number))
        if result is None or "status" in result:
            continue
        result.update(
            status=STATUS_ON_HAND,
            at=line.last_moved or line.creation_date,
            decided_by={
                "source": "inventory", "inventory_id": line.id, "serial_number": line.serial_number,
                "location_id": line.location_id, "container_id": line.container_id,
                "owner_id": line.owner_id, "quantity": int(line.quantity or 0),
            },
            location_id=line.location_id,
            container_id=line.container_id,
        )

    pending = sorted(key for key, result in results.items() if "status" not in result)
    if not pending:
        return results
    candidates: Dict[str, List[Dict[str, Any]]] = {key: [] for key in pending}
    for row in session.execute(_RECEIPT_SERIAL_KEYS_SQL, {"product_id": product_id, "keys": pending}):
        candidates[row.key].append({
            "source": "receipt", "status": STATUS_IN_WAREHOUSE, "at": row.received_date,
            "receipt_id": row.id, "receipt_type": row.receipt_type, "_order": 0,
        })
    # Latest arrival and latest removal (other than a shipment) per serial.
    audit_key = func.upper(InventoryTransactionLog.serial_number)
    arrived = InventoryTransactionLog.quantity_change > 0
    for entry in (
        session.query(InventoryTransactionLog)
        .filter(
            InventoryTransactionLog.serial_number.isnot(None),
            # Matches ix_inventory_transaction_log_serial_number.
            func.coalesce(InventoryTransactionLog.to_product_id, InventoryTransactionLog.from_product_id) == product_id,
            _any_key(InventoryTransactionLog.serial_number, pending),
            or_(
                arrived,
                and_(InventoryTransactionLog.quantity_change < 0, _not_shipment(InventoryTransactionLog.change_type)),
            ),
        )
        .distinct(audit_key, arrived)
        .order_by(audit_key, arrived, InventoryTransactionLog.changed_at.desc(), InventoryTransactionLog.id.desc())
        .all()
    ):
        candidates[serial_key(entry.serial_number)].append(_audit_event(entry))
    shipment_key = func.upper(OutboundShipmentLines.serial_number_snapshot)
    for line in (
        session.query(OutboundShipmentLines)
        .filter(
            OutboundShipmentLines.product_id_snapshot == product_id,
            OutboundShipmentLines.serial_number_snapshot.isnot(None),
            _any_key(OutboundShipmentLines.serial_number_snapshot, pending),
            OutboundShipmentLines.shipped_at.isnot(None),
        )
        .distinct(shipment_key)
        .order_by(shipment_key, OutboundShipmentLines.shipped_at.desc())
        .all()
    ):
        candidates[serial_key(line.serial_number_snapshot)].append(_shipment_event(line))

    for key in pending:
        result = results[key]
        if not candidates[key]:
            result.update(status=STATUS_UNKNOWN, at=None, decided_by=None)
            continue
        latest = max(candidates[key], key=_sort_token)
        result.update(status=latest["status"], at=latest["at"], decided_by=_public(latest))
        if latest["status"] == STATUS_SHIPPED:
            result.update(order_id=latest.get("order_id"), outbound_shipment_id=latest.get("outbound_shipment_id"))
    return results


def serial_history(product_id: str, serial: str, *, session=None, limit: int = 500) -> List[Dict[str, Any]]:
    """Every recorded event for the serial, oldest first."""
    session = session or db.session
    serial = normalise_serial(serial)
    events: List[Dict[str, Any]] = []
    for receipt in (
        session.query(Receipts)
        .filter(Receipts.product_id == product_id, _receipt_serial_filter(serial))
        .order_by(Receipts.received_date.desc())
        .limit(limit)
        .all()
    ):
        events.append(_receipt_event(receipt))
    for entry in (
        _audit_serial_query(session, product_id, serial)
        .order_by(InventoryTransactionLog.changed_at.desc(), InventoryTransactionLog.id.desc())
        .limit(limit)
        .all()
    ):
        event = _audit_event(entry)
        event.update(
            change_source=entry.change_source, reason_code=entry.reason_code,
            changed_by_username=entry.changed_by_username, serial_number=entry.serial_number,
        )
        events.append(event)
    for line in _shipment_serial_query(session, product_id, serial).limit(limit).all():
        event = _shipment_event(line)
        event.update(status=STATUS_SHIPPED if line.shipped_at else None, line_status=line.status,
                     at=line.shipped_at or line.created_at, serial_number=line.serial_number_snapshot)
        events.append(event)
    events.sort(key=_history_token)
    return [_public(event) for event in events]


def _history_token(event: Dict[str, Any]):
    at = event.get("at")
    rank = {"receipt": 0, "audit": 1, "shipment": 2}[event["source"]]
    return (at is None, at.timestamp() if at is not None else 0.0, rank, event.get("_order", 0))
