"""Scan one serial per unit, and recover from serials the server rejects.

The server normalises every serial (GS1 parsing, ASCII only, 1-50 characters,
case-insensitive matching) and decides what each process requires. Scans are
sent exactly as read. The handset only checks for a blank scan and, as a
convenience, a serial scanned twice in the same capture.
"""

import re
from urllib.parse import quote

from Handset_Server.diagnostic_http import handset_session

from Handset.Common.Flows._api import build_headers
from runtime_config import API_BASE_URL


SERIAL_CAPTURE_NONE = "NONE"
# Mirrors Web/engine/inventory/serials.py: which processes ask for serials for
# units that don't have one yet. Lines that already carry a serial are handled
# by the server whatever the product's mode.
RECEIPT_CAPTURE_MODES = frozenset({"IN", "IN_OUT", "FULL"})
PACK_CAPTURE_MODES = frozenset({"OUT", "IN_OUT", "FULL"})
ADJUSTMENT_CAPTURE_MODES = frozenset({"IN_OUT", "FULL"})

UNDO_OPTION = "Undo last"
KEEP_OPTION = "Keep serials"
RESCAN_ALL_OPTION = "Rescan all"
# Words that follow "serial" in server messages without being a serial.
_NOT_SERIALS = frozenset({"NUMBER", "NUMBERS", "LINE", "LINES", "PER", "PICKING", "IS", "MUST", "MAY", "ON"})


def capture_mode(product):
    """The product's serial_capture as returned by the products API."""
    if not isinstance(product, dict):
        return SERIAL_CAPTURE_NONE
    return str(product.get("serial_capture") or SERIAL_CAPTURE_NONE).strip().upper() or SERIAL_CAPTURE_NONE


def captures_on_receipt(product):
    return capture_mode(product) in RECEIPT_CAPTURE_MODES


def captures_on_adjustment(product):
    return capture_mode(product) in ADJUSTMENT_CAPTURE_MODES


def captures_on_pack(product):
    return capture_mode(product) in PACK_CAPTURE_MODES


def _key(value):
    return str(value or "").strip().upper()


# Display only: the serial (AI 21) in a GS1 scan, so prompts show what the
# server will record. Mirrors the server's GS1 recognition; the server still
# parses and normalises every scan as sent.
_GS = "\x1d"
_GS1_SYMBOLOGY_IDS = {"]C1", "]e0", "]d2", "]Q3", "]J1"}
_SYMBOLOGY_ID = re.compile(r"^\][A-Za-z][0-9A-Za-z]")
_BRACKETED_AI = re.compile(r"\((\d{2,4})\)([^(]*)")
_FIXED_DATA_LENGTHS = {
    "00": 18, "01": 14, "02": 14, "03": 14, "04": 16,
    "11": 6, "12": 6, "13": 6, "14": 6, "15": 6, "16": 6, "17": 6, "18": 6, "19": 6,
    "20": 2, "31": 6, "32": 6, "33": 6, "34": 6, "35": 6, "36": 6, "41": 13,
}
_THREE_DIGIT_AI_PREFIXES = {"23", "24", "25", "40", "41", "42", "43", "71"}
_FOUR_DIGIT_AI_PREFIXES = {"31", "32", "33", "34", "35", "36", "39", "70", "72", "80", "81", "82"}


def _gs1_elements(raw):
    """The AIs of a GS1 scan, or None for a plain value or unreadable GS1 data."""
    data = str(raw or "")
    identifier = _SYMBOLOGY_ID.match(data)
    if identifier:
        if identifier.group(0) not in _GS1_SYMBOLOGY_IDS:
            return None
        data = data[3:]
    elif data.startswith("(") and _BRACKETED_AI.match(data):
        elements, consumed = {}, 0
        for match in _BRACKETED_AI.finditer(data):
            if match.start() != consumed:
                return None
            elements[match.group(1)] = match.group(2).rstrip(_GS)
            consumed = match.end()
        return elements if consumed == len(data) else None
    elif _GS not in data:
        return None
    elements, position = {}, 0
    data = data.lstrip(_GS)
    while position < len(data):
        if data[position] == _GS:
            position += 1
            continue
        prefix = data[position:position + 2]
        length = 4 if prefix in _FOUR_DIGIT_AI_PREFIXES else 3 if prefix in _THREE_DIGIT_AI_PREFIXES else 2
        ai = data[position:position + length]
        if len(ai) != length or not ai.isdigit():
            return None
        position += length
        fixed = _FIXED_DATA_LENGTHS.get(ai[:2])
        if fixed is not None:
            value = data[position:position + fixed]
            if len(value) != fixed:
                return None
            position += fixed
        else:
            end = data.find(_GS, position)
            end = len(data) if end < 0 else end
            value, position = data[position:end], end
        elements[ai] = value
    return elements


def display_serial(value):
    """The serial to show for a scan: AI (21) of a GS1 scan, otherwise the scan as read."""
    elements = _gs1_elements(value)
    serial = (elements or {}).get("21")
    if serial:
        return "".join(ch for ch in serial if ch >= " " and ch != "\x7f").strip() or str(value)
    return str(value)


def _choice(value):
    return str(value or "").strip().lower()


def _heading(product_id, description):
    rows = []
    if product_id:
        rows.append(str(product_id))
    if description:
        rows.append(str(description))
    return rows


def _is_command(client, response, label):
    """Whether an answer to a scan prompt is the menu option ``label``.

    The handset UI says whether each answer was a menu choice or typed/scanned
    text, so a serial that reads "back", "Done" or "Undo last" stays a serial.
    UIs that don't say fall back to comparing the text.
    """
    if _choice(response) != _choice(label):
        return False
    return getattr(client, "last_input_was_option", None) is not False


def _duplicate(serial, serials, *, ignore_index=None):
    key = _key(serial)
    return any(_key(other) == key for index, other in enumerate(serials) if index != ignore_index)


async def call(client, user=None, **kwargs):
    return await run(client, user=user, **kwargs)


async def run(
    client,
    user=None,
    *,
    quantity,
    product_id=None,
    description=None,
    action=None,
    initial=None,
    back_option="back",
):
    """Prompt "Scan serial n of N" until there is one serial per unit.

    ``initial`` holds serials kept from an earlier pass (after Back, or when
    returning from a later step). If it already covers the quantity, the
    operator can keep it, undo the last scan or rescan everything.

    Back returns ``cancel`` with the serials scanned so far, so the caller can
    offer them again if the operator returns without changing the product.
    """
    quantity = int(quantity or 0)
    serials = [str(value) for value in (initial or [])][:max(quantity, 0)]
    if quantity <= 0:
        return {"status": "ok", "outputs": {"serial_numbers": []}}

    heading = _heading(product_id, description)
    action_text = f" {action}" if action else ""
    note = None

    if len(serials) == quantity:
        while True:
            response = await client.handset_input(
                "\n".join([f"{quantity} of {quantity} serials scanned", *heading, f"Last: {display_serial(serials[-1])}"]),
                type="select",
                options=[KEEP_OPTION, UNDO_OPTION, RESCAN_ALL_OPTION, back_option],
            )
            choice = _choice(response)
            if choice == _choice(back_option):
                return {"status": "cancel", "outputs": {"serial_numbers": list(serials)}}
            if choice == _choice(KEEP_OPTION):
                return {"status": "ok", "outputs": {"serial_numbers": list(serials)}}
            if choice == _choice(UNDO_OPTION):
                note = f"Removed: {display_serial(serials.pop())}"
                break
            if choice == _choice(RESCAN_ALL_OPTION):
                serials = []
                break
            await client.alert("Choose one of the listed options.")

    while len(serials) < quantity:
        rows = [f"Scan serial {len(serials) + 1} of {quantity}{action_text}", *heading]
        if note:
            rows.append(note)
        elif serials:
            rows.append(f"Last: {display_serial(serials[-1])}")
        options = [back_option] + ([UNDO_OPTION] if serials else [])
        response = await client.handset_input("\n".join(rows), type="input", options=options)
        note = None
        if _is_command(client, response, back_option):
            return {"status": "cancel", "outputs": {"serial_numbers": list(serials)}}
        if serials and _is_command(client, response, UNDO_OPTION):
            note = f"Removed: {display_serial(serials.pop())}"
            continue
        # Sent as scanned (GS1 separators included); the server normalises.
        serial = str(response or "").strip(" \t\r\n")
        if not serial:
            await client.alert("Serial number cannot be blank.")
            continue
        if _duplicate(serial, serials):
            await client.alert(f"Serial {display_serial(serial)} has already been scanned.")
            continue
        serials.append(serial)

    return {"status": "ok", "outputs": {"serial_numbers": serials}}


DONE_OPTION = "Done"


async def run_until_done(
    client,
    user=None,
    *,
    product_id=None,
    description=None,
    action=None,
    initial=None,
    already_scanned=None,
    back_option="back",
    done_option=DONE_OPTION,
):
    """Scan serials until the operator chooses Done, for counts of unknown size.

    ``already_scanned`` holds serials recorded earlier in the same task; a repeat
    of one of them is rejected like a repeat within this capture.
    """
    heading = _heading(product_id, description)
    action_text = f" {action}" if action else ""
    earlier = [str(value) for value in (already_scanned or [])]
    serials = [str(value) for value in (initial or [])]
    note = None
    while True:
        rows = [f"Scan serial {len(serials) + 1}{action_text}", f"{len(serials)} scanned", *heading]
        if note:
            rows.append(note)
        elif serials:
            rows.append(f"Last: {display_serial(serials[-1])}")
        options = [back_option, done_option] + ([UNDO_OPTION] if serials else [])
        response = await client.handset_input("\n".join(rows), type="input", options=options)
        note = None
        if _is_command(client, response, back_option):
            return {"status": "cancel", "outputs": {"serial_numbers": list(serials)}}
        if _is_command(client, response, done_option):
            return {"status": "ok", "outputs": {"serial_numbers": list(serials)}}
        if serials and _is_command(client, response, UNDO_OPTION):
            note = f"Removed: {display_serial(serials.pop())}"
            continue
        serial = str(response or "").strip(" \t\r\n")
        if not serial:
            await client.alert("Serial number cannot be blank.")
            continue
        if _duplicate(serial, serials) or _duplicate(serial, earlier):
            await client.alert(f"Serial {display_serial(serial)} has already been scanned.")
            continue
        serials.append(serial)


async def rescan(client, serials, indices, *, product_id=None, description=None, back_option="back"):
    """Replace the serials at ``indices``; ``None`` when the operator goes back."""
    serials = list(serials)
    heading = _heading(product_id, description)
    for index in sorted(set(indices)):
        while True:
            response = await client.handset_input(
                "\n".join([f"Rescan serial {index + 1} of {len(serials)}", *heading, f"Was: {display_serial(serials[index])}"]),
                type="input",
                options=[back_option],
            )
            if _is_command(client, response, back_option):
                return None
            serial = str(response or "").strip(" \t\r\n")
            if not serial:
                await client.alert("Serial number cannot be blank.")
                continue
            if _duplicate(serial, serials, ignore_index=index):
                await client.alert(f"Serial {display_serial(serial)} has already been scanned.")
                continue
            serials[index] = serial
            break
    return serials


_NAMED_SERIAL = re.compile(r"\bserial\s+([^\s;,]+)", re.IGNORECASE)
_NAMED_SERIAL_LIST = re.compile(r"\bserials\b[^:;]*:\s*([^;]+)", re.IGNORECASE)


def is_serial_error(message):
    text = str(message or "").lower()
    return "serial" in text or "gtin" in text


def _named_serials(message):
    text = str(message or "")
    names = [match.group(1) for match in _NAMED_SERIAL.finditer(text)]
    for match in _NAMED_SERIAL_LIST.finditer(text):
        names.extend(part for part in match.group(1).split(","))
    cleaned = [name.strip().strip(".'\"()") for name in names]
    return [name for name in cleaned if name and _key(name) not in _NOT_SERIALS]


def _gs1_holds(scan_key, name_key):
    """Whether a whole GS1 scan carries ``name_key`` as its serial (21)."""
    if not name_key or len(scan_key) <= len(name_key):
        return False
    return (
        f"(21){name_key}" in scan_key
        or f"21{name_key}\x1d" in scan_key
        or (scan_key.endswith(name_key) and scan_key[: -len(name_key)].endswith("21"))
    )


def serials_named_in_error(message, serials):
    """Indices of the scans a server message names, as sent or after GS1 parsing."""
    keys = [_key(serial) for serial in serials]
    indices = set()
    for name in _named_serials(message):
        name_key = _key(name)
        exact = [index for index, key in enumerate(keys) if key == name_key]
        # A GS1 scan is sent whole; the server names the serial read from (21).
        indices.update(exact or [index for index, key in enumerate(keys) if _gs1_holds(key, name_key)])
    return sorted(indices)


async def find_invalid_serials(product_id, serials, *, client=None, session=None, headers=None):
    """Ask the server which scans it cannot read as a serial for this product."""
    if not product_id or not serials:
        return []
    own_session = session is None
    if own_session:
        session = handset_session()
    headers = headers or build_headers(client)
    invalid = []
    try:
        for index, serial in enumerate(serials):
            url = (
                f"{API_BASE_URL}/serials/{quote(str(product_id), safe='')}"
                f"/{quote(str(serial), safe='')}"
            )
            async with session.get(url, headers=headers) as response:
                if response.status == 422:
                    invalid.append(index)
    except Exception:
        return invalid
    finally:
        if own_session:
            await session.close()
    return invalid


def _entry_matches(entry, group):
    match = group.get("match") or {}
    return all(str(entry.get(key)) == str(value) for key, value in match.items())


def locate_serial_entry(entry, groups, lists):
    """Where a structured rejection points: ``(group, position)``, or ``None``
    for a problem with the request as a whole (``index: null`` and no serial)."""
    candidates = [index for index, group in enumerate(groups) if _entry_matches(entry, group)]
    position = entry.get("index")
    if isinstance(position, int) and not isinstance(position, bool) and len(candidates) == 1:
        group_index = candidates[0]
        if 0 <= position < len(lists[group_index]):
            return group_index, position
    serial = entry.get("serial")
    if serial is not None:
        for group_index in candidates:
            for serial_index, scanned in enumerate(lists[group_index]):
                if str(scanned) == str(serial) or _key(scanned) == _key(serial):
                    return group_index, serial_index
    return None


async def resolve_serial_error(
    client,
    error,
    groups,
    *,
    session=None,
    headers=None,
    back_option="back",
    locate=locate_serial_entry,
):
    """Let the operator rescan the serials a failed submission rejected.

    ``error`` is the exception (or message) from the request. ``groups`` is a
    list of ``{"product_id", "description", "serial_numbers"}``, one per product
    or line in the request; ``"match"`` (for example ``{"shipment_line_id": ...}``)
    ties a group to the entries that name it.

    The rejected scans come from the response's ``errors.serial_numbers``
    entries: ``index`` (or the serial as sent) says which scan to rescan, and an
    entry with neither is a problem with the serials as a whole. Responses
    without that field fall back to the serials the message names or, for
    messages that name none, the ones the serial lookup endpoint refuses.

    Returns ``{"status": "unhandled"}`` when no scan can be blamed (the caller
    handles the error as before), ``{"status": "cancel"}`` when the operator
    backs out, ``{"status": "reenter", "groups": [...]}`` when the serials of
    those groups must be scanned again from the start, or
    ``{"status": "ok", "serial_numbers": [...]}`` with one list per group,
    ready to resubmit.
    """
    message = str(error)
    lists = [list(group.get("serial_numbers") or []) for group in groups]
    entries = getattr(error, "serial_errors", None)

    if entries is not None:
        named, reenter = {}, set()
        for entry in entries:
            located = locate(entry, groups, lists)
            if located is None:
                matching = [index for index, group in enumerate(groups) if _entry_matches(entry, group)]
                reenter.update(matching or range(len(groups)))
            else:
                named.setdefault(located[0], set()).add(located[1])
        if not named and not reenter:
            return {"status": "unhandled"}
        await client.alert(message)
        if reenter:
            return {"status": "reenter", "groups": sorted(reenter)}
        named = {index: sorted(found) for index, found in named.items()}
    else:
        if not any(lists) or not is_serial_error(message):
            return {"status": "unhandled"}
        named = {index: serials_named_in_error(message, serials) for index, serials in enumerate(lists)}
        named = {index: found for index, found in named.items() if found}
        if not named:
            for index, group in enumerate(groups):
                found = await find_invalid_serials(
                    group.get("product_id"), lists[index], client=client, session=session, headers=headers,
                )
                if found:
                    named[index] = found
        if not named:
            return {"status": "unhandled"}
        if "more than once" in message.lower():
            # Keep the first scan of a repeated serial; rescan the later one.
            last_group = max(named)
            named = {last_group: named[last_group][-1:]}
        await client.alert(message)

    for group_index, indices in sorted(named.items()):
        group = groups[group_index]
        updated = await rescan(
            client,
            lists[group_index],
            indices,
            product_id=group.get("product_id"),
            description=group.get("description"),
            back_option=back_option,
        )
        if updated is None:
            return {"status": "cancel"}
        lists[group_index] = updated
    return {"status": "ok", "serial_numbers": lists}
