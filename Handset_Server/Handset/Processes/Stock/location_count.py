from __future__ import annotations

import asyncio
from uuid import uuid4
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

import aiohttp
from Handset.Common.Flows._api import post_stock
from Handset_Server.diagnostic_http import handset_session

from Handset.Common.Flows._api import build_headers, extract_data, response_error, response_failure
from Handset.Common.Flows.enter_product_qty import call as enter_product_qty
from Handset.Common.Flows.scan_container import call as scan_container
from Handset.Common.Flows.scan_location import call as scan_location
from Handset.Common.Flows.scan_product import call as scan_product
from Handset.Common.Flows import scan_serials
from Handset.Processes.Stock import inventory_adjustment
from runtime_config import API_BASE_URL

__version__ = "1.1.0"
__description__ = "Count a full location as COUNT_CHECK or committing COUNT."
__name__ = "Location Count"
__category__ = "Inventory"
__default_handset_path__ = "Inventory/Location Count"
__default_roles__ = ['admin', 'shift_manager', 'stock_control', 'superuser']

BACK_OPTION = "back"
MODE_AD_HOC = "ad_hoc"
MODE_TASK_QUEUE = "task_queue"
COUNT_MODE_CHECK = "COUNT_CHECK"
COUNT_MODE_COMMIT = "COUNT"


def _normalize_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _normalize_choice(value: Any) -> str:
    return str(value or "").strip().lower()


def _line_key(line: Dict[str, Any]) -> Tuple[Optional[str], ...]:
    expiry_date = line.get("expiry_date")
    if isinstance(expiry_date, date):
        expiry_value = expiry_date.isoformat()
    else:
        expiry_value = _normalize_text(expiry_date)
    return (
        _normalize_text(line.get("product_id")),
        _normalize_text(line.get("owner_id")),
        _normalize_text(line.get("container_id")),
        _normalize_text(line.get("receipt_id")),
        _normalize_text(line.get("lot_code")),
        expiry_value,
        str(line.get("condition_code") or "GOOD").upper(),
        # Serials compare case-insensitively; each serial is its own count line.
        (_normalize_text(line.get("serial_number")) or "").upper() or None,
    )


def _merge_count_line(lines_by_key: Dict[Tuple[Optional[str], ...], Dict[str, Any]], line: Dict[str, Any]) -> None:
    key = _line_key(line)
    existing = lines_by_key.get(key)
    if existing is None:
        lines_by_key[key] = dict(line)
        return
    existing["counted_quantity"] = int(existing.get("counted_quantity") or 0) + int(line.get("counted_quantity") or 0)
    if line.get("unlabelled"):
        existing["unlabelled"] = True


def _counted_serials(lines_by_key: Dict[Tuple[Optional[str], ...], Dict[str, Any]], product_id: str) -> List[str]:
    return [
        str(line["serial_number"])
        for line in lines_by_key.values()
        if line.get("serial_number") and str(line.get("product_id")) == str(product_id)
    ]


async def _expected_stock(
    session,
    headers,
    *,
    product_id: str,
    location_id: str,
    container_id: Optional[str],
    owner_id: Optional[str],
    condition_code: Optional[str],
) -> Dict[str, int]:
    """Units expected for this count line: all of them, and those on serial lines."""
    params = {
        "filter[product_id]": product_id,
        "filter[location_id]": location_id,
        "page[size]": 500,
    }
    if container_id:
        params["filter[container_id]"] = container_id
    else:
        params["filter[has_container]"] = "false"
    if owner_id:
        params["filter[owner_id]"] = owner_id
    if condition_code:
        params["filter[condition_code]"] = condition_code
    units = serial_units = 0
    page = 1
    while True:
        async with session.get(
            f"{API_BASE_URL}/inventory", params={**params, "page[number]": page}, headers=headers,
        ) as response:
            if response.status != 200:
                raise ValueError(await response_error(response))
            payload = await response.json()
        rows = [row for row in extract_data(payload) or [] if isinstance(row, dict)]
        for row in rows:
            quantity = int(row.get("quantity") or (1 if row.get("serial_number") else 0))
            units += quantity
            if row.get("serial_number"):
                serial_units += quantity
        total_pages = int(((payload.get("meta") or {}).get("page") or {}).get("total_pages") or 1)
        if page >= total_pages or not rows:
            return {"units": units, "serial_units": serial_units}
        page += 1


async def _confirm_serial_shortfall(client, *, serials: List[str], unlabelled: int, expected: Dict[str, int]) -> bool:
    """Ask before submitting a serial count that finds less than is expected here."""
    if not serials and expected["serial_units"]:
        prompt = (
            f"No serials scanned — {expected['serial_units']} expected serials will be counted missing. Continue?"
        )
    elif len(serials) + unlabelled < expected["units"]:
        counted = len(serials) + unlabelled
        prompt = (
            f"Counted {len(serials)} serial(s) + {unlabelled} unlabelled = {counted}\n"
            f"Expected {expected['units']} here: {expected['units'] - counted} short. Continue?"
        )
    else:
        return True
    response = await client.handset_input(prompt, type="buttons", options=["Continue", BACK_OPTION])
    return _normalize_choice(response) == "continue"


def _serial_summary(result: Dict[str, Any]) -> List[str]:
    """One line per serial resolution, with where misplaced serials came from."""
    counts: Dict[str, int] = {}
    moved_from: List[str] = []
    for row in result.get("results") or []:
        resolution = str(row.get("serial_resolution") or "").upper()
        if not resolution:
            continue
        counts[resolution] = counts.get(resolution, 0) + 1
        if resolution == "MISPLACED" and row.get("from_location_id"):
            moved_from.append(f"{row.get('serial_number')} from {row['from_location_id']}")
    if not counts:
        return []
    order = ["MATCHED", "STAMPED", "MISPLACED", "FOUND", "MISSING"]
    parts = [f"{counts[name]} {name.lower()}" for name in order if counts.get(name)]
    parts.extend(f"{count} {name.lower()}" for name, count in counts.items() if name not in order)
    lines = ["Serials: " + ", ".join(parts)]
    lines.extend(f"Misplaced: {text}" for text in moved_from[:3])
    if len(moved_from) > 3:
        lines.append(f"+{len(moved_from) - 3} more misplaced")
    return lines


def _capture_prompt(location_id: str, lines_by_key: Dict[Tuple[Optional[str], ...], Dict[str, Any]]) -> str:
    lines = [
        f"Location: {location_id}",
        f"Captured lines: {len(lines_by_key)}",
    ]
    preview = list(lines_by_key.values())[:3]
    for line in preview:
        parts = [
            str(line.get("product_id") or ""),
            f"qty {int(line.get('counted_quantity') or 0)}",
            str(line.get("condition_code") or "GOOD"),
        ]
        container_id = _normalize_text(line.get("container_id"))
        if container_id:
            parts.append(f"container {container_id}")
        lot_code = _normalize_text(line.get("lot_code"))
        if lot_code:
            parts.append(f"lot {lot_code}")
        serial_number = _normalize_text(line.get("serial_number"))
        if serial_number:
            parts.append(f"serial {serial_number}")
        elif line.get("unlabelled"):
            parts.append("unlabelled")
        lines.append(" - " + " | ".join(parts))
    if len(lines_by_key) > len(preview):
        lines.append(f" - +{len(lines_by_key) - len(preview)} more")
    return "\n".join(lines)


def _summary_text(location_id: str, result: Dict[str, Any]) -> str:
    summary = result.get("summary") or {}
    count_mode = str(result.get("count_mode") or "").strip().upper() or (
        "COUNT" if bool(result.get("posted")) else "COUNT_CHECK"
    )
    lines = [
        f"Location count submitted for {location_id}",
        f"Mode: {count_mode}",
        f"Lines: {int(summary.get('total_lines') or 0)}",
        f"Matched: {int(summary.get('matched_lines') or 0)}",
        f"Variances: {int(summary.get('variance_lines') or 0)}",
        "Adjustments posted" if bool(result.get("posted")) else "Check only",
    ]
    lines.extend(_serial_summary(result))
    follow_up_id = result.get("follow_up_count_task_header_id")
    if follow_up_id is not None:
        created = "created" if bool(result.get("follow_up_count_task_created")) else "reused"
        lines.append(f"Follow-up COUNT task {follow_up_id} ({created})")
    return "\n".join(lines)


async def _uncounted_stock(
    session,
    headers,
    *,
    location_id: str,
    lines_by_key: Dict[Tuple[Optional[str], ...], Dict[str, Any]],
) -> List[Tuple[str, Optional[str], int]]:
    """Stock in the location with no captured line for its product and container.

    A committing count posts everything not captured as zero, so these are the
    units it will write off.
    """
    captured = {
        (_normalize_text(line.get("product_id")), _normalize_text(line.get("container_id")))
        for line in lines_by_key.values()
    }
    expected: Dict[Tuple[Optional[str], Optional[str]], int] = {}
    page = 1
    while True:
        async with session.get(
            f"{API_BASE_URL}/inventory",
            params={"filter[location_id]": location_id, "page[size]": 500, "page[number]": page},
            headers=headers,
        ) as response:
            if response.status != 200:
                raise ValueError(await response_error(response))
            payload = await response.json()
        rows = [row for row in extract_data(payload) or [] if isinstance(row, dict)]
        for row in rows:
            quantity = int(row.get("quantity") or 0)
            if quantity <= 0:
                continue
            key = (_normalize_text(row.get("product_id")), _normalize_text(row.get("container_id")))
            expected[key] = expected.get(key, 0) + quantity
        total_pages = int(((payload.get("meta") or {}).get("page") or {}).get("total_pages") or 1)
        if page >= total_pages or not rows:
            break
        page += 1
    return [
        (product_id or "", container_id, units)
        for (product_id, container_id), units in sorted(expected.items(), key=lambda item: (-item[1], item[0]))
        if (product_id, container_id) not in captured
    ]


def _submit_prompt(
    count_mode: str,
    location_id: str,
    uncounted: List[Tuple[str, Optional[str], int]],
    max_rows: int = 4,
) -> str:
    lines = [f"Submit {count_mode} for {location_id}?"]
    if uncounted:
        total = sum(units for _, _, units in uncounted)
        lines.append(f"WARNING: {total} unit(s) of {len(uncounted)} item(s) not counted will be written off:")
        for product_id, container_id, units in uncounted[:max_rows]:
            lines.append(f"  {product_id}{f' in {container_id}' if container_id else ''}: -{units}")
        if len(uncounted) > max_rows:
            lines.append(f"  ...and {len(uncounted) - max_rows} more")
    return "\n".join(lines)


def _task_in_progress_for_user(header: Dict[str, Any], user_id: int) -> bool:
    status = str(header.get("status") or "").strip().upper().replace(" ", "_")
    return status == "IN_PROGRESS" and int(header.get("user_id") or 0) == int(user_id)


async def _fetch_next_count_task(session, headers, user_id: int, task_subtype: str) -> Optional[Dict[str, Any]]:
    params = {
        "unit": "detail",
        "prefer": "in_progress",
        "filter[task_type]": "COUNT",
        "filter[task_subtype]": task_subtype,
        "filter[user_id]": str(user_id),
    }
    async with session.get(f"{API_BASE_URL}/tasks/next", params=params, headers=headers) as response:
        if response.status == 404:
            return None
        if response.status != 200:
            raise ValueError(await response_error(response))
        payload = await response.json()
        data = extract_data(payload)
        if not isinstance(data, dict):
            raise ValueError("Task dispatch returned an unexpected payload")
        return data


async def _claim_task(session, headers, task_header_id: int, user_id: int) -> None:
    payload = {
        "task_ids": [task_header_id],
        "user_id": user_id,
        "set_status": "IN_PROGRESS",
    }
    async with session.post(f"{API_BASE_URL}/tasks/claim", json=payload, headers=headers) as response:
        if response.status != 200:
            raise ValueError(await response_error(response))


async def _release_task(session, headers, task_header_id: int) -> None:
    payload = {
        "task_ids": [task_header_id],
        "status": "RELEASED",
        "clear": ["user_id"],
        "force": True,
    }
    async with session.post(f"{API_BASE_URL}/tasks/release", json=payload, headers=headers) as response:
        if response.status != 200:
            raise ValueError(await response_error(response))


async def _stock_revision(session, headers, location_id):
    async with session.get(
        f"{API_BASE_URL}/counts/location/revision", params={"location_id": location_id}, headers=headers,
    ) as response:
        if response.status != 200:
            raise await response_failure(response)
        return extract_data(await response.json())["stock_revision"]


async def _submit_location_count(session, headers, payload: Dict[str, Any]) -> Dict[str, Any]:
    async with post_stock(session,
        f"{API_BASE_URL}/counts/location/submit",
        json=payload,
        headers=headers,
    ) as response:
        if response.status != 200:
            raise await response_failure(response)
        payload = await response.json()
        data = extract_data(payload)
        if not isinstance(data, dict):
            raise ValueError("Count submission returned an unexpected payload")
        return data


async def _submit_with_serial_recovery(
    client,
    session,
    headers,
    lines_by_key: Dict[Tuple[Optional[str], ...], Dict[str, Any]],
    *,
    task_header_id,
    location_id: str,
    count_mode: str,
    reason_code: Optional[str],
    stock_revision=None,
) -> Optional[Dict[str, Any]]:
    """Submit the count; when the server rejects counted serials, rescan them and resubmit.

    Returns ``None`` when the operator backs out of a rescan (the captured lines
    are kept, so the count can be finished or corrected).
    """
    while True:
        payload = {
            "task_header_id": task_header_id,
            "location_id": location_id,
            "count_mode": count_mode,
            "reason_code": reason_code,
            "lines": list(lines_by_key.values()),
        }
        if count_mode == COUNT_MODE_COMMIT:
            payload.update(stock_revision=stock_revision, confirm_empty=not lines_by_key)
        try:
            return await _submit_location_count(session, headers, payload)
        except ValueError as exc:
            serial_lines: Dict[str, List[Dict[str, Any]]] = {}
            for line in lines_by_key.values():
                if line.get("serial_number"):
                    serial_lines.setdefault(str(line["product_id"]), []).append(line)
            groups = [
                {"product_id": product_id, "serial_numbers": [line["serial_number"] for line in lines]}
                for product_id, lines in serial_lines.items()
            ]
            # Count entries index into the submitted lines, not a serial list.
            position = {
                id(line): (group_index, serial_index)
                for group_index, lines in enumerate(serial_lines.values())
                for serial_index, line in enumerate(lines)
            }
            submitted = payload["lines"]

            def locate(entry, groups, lists):
                index = entry.get("index")
                if isinstance(index, int) and not isinstance(index, bool) and 0 <= index < len(submitted):
                    return position.get(id(submitted[index]))
                return scan_serials.locate_serial_entry({**entry, "index": None}, groups, lists)

            resolved = await scan_serials.resolve_serial_error(
                client, exc, groups, session=session, headers=headers, locate=locate,
            )
            if resolved["status"] == "unhandled":
                raise
            if resolved["status"] in ("cancel", "reenter"):
                # The captured lines are kept: the operator can add the product
                # again or finish once the problem is fixed.
                return None
            replacements = {}
            for group, serials in zip(groups, resolved["serial_numbers"]):
                for line, serial in zip(serial_lines[group["product_id"]], serials):
                    if serial != line["serial_number"]:
                        replacements[_line_key(line)] = serial
            rebuilt = {}
            for key, line in lines_by_key.items():
                if key in replacements:
                    line = {**line, "serial_number": replacements[key]}
                rebuilt[_line_key(line)] = line
            lines_by_key.clear()
            lines_by_key.update(rebuilt)


async def _capture_line(
    client,
    *,
    session,
    headers,
    location_id: str,
    use_container: bool,
    default_owner_id: Optional[str],
    always_prompt_owner: bool,
    allow_create_container_if_missing: bool,
    counted_serials=None,
) -> Optional[List[Dict[str, Any]]]:
    """Capture one product's count: one line, or for serial counts one line per
    serial plus an unlabelled quantity line. ``counted_serials(product_id)``
    returns serials already counted in this location."""
    container_id = None
    if use_container:
        container_result = await scan_container(
            client,
            prompt="Scan Container",
            required_location_id=location_id,
            allow_create_if_missing=allow_create_container_if_missing,
            session=session,
            headers=headers,
        )
        if container_result["status"] != "ok":
            return None
        container_id = container_result["outputs"]["container_id"]

    product_result = await scan_product(
        client,
        prompt="Scan Product",
        session=session,
        headers=headers,
    )
    if product_result["status"] != "ok":
        return None
    product = product_result["outputs"]["product"]

    owner_result = await inventory_adjustment._resolve_owner(
        client,
        session=session,
        headers=headers,
        product=product,
        default_owner_id=default_owner_id,
        always_prompt_owner=always_prompt_owner,
    )
    if owner_result["status"] != "ok":
        return None

    traceability_result = await inventory_adjustment._capture_traceability(
        client,
        product=product,
        capture_condition=True,
    )
    if traceability_result["status"] != "ok":
        return None

    product_id = product_result["outputs"]["product_id"]
    traceability = traceability_result["outputs"]
    base_line = {
        "product_id": product_id,
        "owner_id": owner_result["owner_id"],
        "container_id": container_id,
        "receipt_id": traceability.get("receipt_id"),
        "lot_code": traceability.get("lot_code"),
        "expiry_date": traceability.get("expiry_date"),
        "condition_code": traceability.get("condition_code", "GOOD"),
    }

    # FULL products are always counted by serial. So is any product whose
    # expected stock here already carries serials (packed cartons): each serial
    # is matched, and units with no serial label are counted as a quantity.
    expected = await _expected_stock(
        session, headers, product_id=product_id, location_id=location_id, container_id=container_id,
        owner_id=base_line["owner_id"], condition_code=base_line["condition_code"],
    )
    by_serial = scan_serials.capture_mode(product) == "FULL" or expected["serial_units"] > 0
    serials: List[str] = []
    while True:
        if by_serial:
            serial_result = await scan_serials.run_until_done(
                client,
                product_id=product_id,
                description=(product or {}).get("description"),
                action="counted",
                initial=serials,
                already_scanned=counted_serials(product_id) if counted_serials else None,
            )
            if serial_result["status"] != "ok":
                return None
            serials = serial_result["outputs"]["serial_numbers"]

        quantity_result = await enter_product_qty(
            client,
            product_id=product_id,
            prompt="Enter Unlabelled Quantity" if by_serial else "Enter Counted Quantity",
            allow_zero=True,
            session=session,
            headers=headers,
        )
        if quantity_result["status"] != "ok":
            return None
        if not by_serial or await _confirm_serial_shortfall(
            client, serials=serials, unlabelled=int(quantity_result["outputs"]["base_qty"]), expected=expected,
        ):
            break
        # Back: keep the scans and carry on scanning.

    quantity_line = {**base_line, "counted_quantity": int(quantity_result["outputs"]["base_qty"])}
    if not by_serial:
        return [quantity_line]
    # Units without a serial label; zero still records the product as counted.
    quantity_line["unlabelled"] = True
    return [{**base_line, "serial_number": serial, "counted_quantity": 1} for serial in serials] + [quantity_line]


async def start(client, user, config, **kwargs):
    await client.title(__name__)

    count_mode = str(
        await config.get(
            "count_mode",
            default=COUNT_MODE_CHECK,
            type="String",
            description="COUNT_CHECK never mutates inventory. COUNT posts variances into suspense.",
            category="General",
            order=5,
            options=[COUNT_MODE_CHECK, COUNT_MODE_COMMIT],
        )
        or COUNT_MODE_CHECK
    ).strip().upper()
    if count_mode not in {COUNT_MODE_CHECK, COUNT_MODE_COMMIT}:
        await client.alert("count_mode must be COUNT_CHECK or COUNT.")
        return

    work_mode = str(
        await config.get(
            "work_mode",
            default=MODE_AD_HOC,
            type="String",
            description="Run ad hoc from a scanned location or dispatch the next queued count task.",
            category="General",
            order=10,
            options=[MODE_AD_HOC, MODE_TASK_QUEUE],
        )
        or MODE_AD_HOC
    ).strip()
    task_subtype = _normalize_text(
        await config.get(
            "task_subtype",
            default=count_mode,
            type="String",
            description="Task subtype to dispatch in queue mode (defaults to count_mode).",
            category="General",
            order=20,
        )
    ) or count_mode
    reason_code = _normalize_text(
        await config.get(
            "reason_code",
            default="",
            type="String",
            description="Reason code used when count_mode is COUNT.",
            category="Posting",
            order=40,
        )
    )
    default_owner_id = _normalize_text(
        await config.get(
            "default_owner_id",
            default="",
            type="String",
            description="Optional owner id to use when the product's client has multiple owners.",
            category="Capture",
            order=60,
        )
    )
    always_prompt_owner = bool(
        await config.get(
            "always_prompt_owner",
            default=False,
            type="Boolean",
            description="Prompt for owner every time instead of auto-using the configured or only active owner.",
            category="Capture",
            order=70,
        )
    )
    allow_create_container_if_missing = bool(
        await config.get(
            "allow_create_container_if_missing",
            default=False,
            type="Boolean",
            description="Allow scanning a new empty container id when counting container stock.",
            category="Capture",
            order=80,
        )
    )

    if count_mode == COUNT_MODE_COMMIT and reason_code is None:
        await client.alert("Set reason_code before using count_mode COUNT.")
        return

    headers = build_headers(client, include_content_type=True)
    user_id = int(user["id"])

    async with handset_session() as session:
        task_header_id = None
        location_id = None

        try:
            if work_mode == MODE_TASK_QUEUE:
                next_task = await _fetch_next_count_task(session, headers, user_id, task_subtype)
                if not next_task:
                    await client.alert("No count tasks found", severity="info")
                    return

                header = next_task["task_header"]
                detail = next_task["task_detail"]
                task_header_id = int(header["id"])

                if not _task_in_progress_for_user(header, user_id):
                    await _claim_task(session, headers, task_header_id, user_id)

                location_id = _normalize_text(detail.get("from_location_id") or detail.get("to_location_id"))
                if location_id is None:
                    raise ValueError("Queued count task does not define a location")

                location_result = await scan_location(
                    client,
                    prompt=f"Scan Count Location ({location_id})",
                    expected_location_id=location_id,
                    session=session,
                    headers=headers,
                )
                if location_result["status"] != "ok":
                    await _release_task(session, headers, task_header_id)
                    return
            else:
                location_result = await scan_location(
                    client,
                    prompt="Scan Location",
                    session=session,
                    headers=headers,
                )
                if location_result["status"] != "ok":
                    return
                location_id = location_result["outputs"]["location_id"]

            submission_headers = {**headers, "Idempotency-Key": uuid4().hex}
            revision = await _stock_revision(session, headers, location_id) if count_mode == COUNT_MODE_COMMIT else None
            lines_by_key: Dict[Tuple[Optional[str], ...], Dict[str, Any]] = {}

            while True:
                action = await client.handset_input(
                    _capture_prompt(location_id, lines_by_key),
                    type="select",
                    options=["Add loose stock", "Add container stock", "Finish", "Cancel"],
                )
                choice = _normalize_choice(action)

                if choice == "cancel":
                    if task_header_id is not None:
                        await _release_task(session, headers, task_header_id)
                    return

                if choice == "finish":
                    uncounted: List[Tuple[str, Optional[str], int]] = []
                    if count_mode == COUNT_MODE_COMMIT:
                        try:
                            uncounted = await _uncounted_stock(
                                session, headers, location_id=location_id, lines_by_key=lines_by_key,
                            )
                        except (ValueError, aiohttp.ClientError, asyncio.TimeoutError) as exc:
                            await client.alert(
                                f"Could not check for uncounted stock: {exc}\n"
                                "Your counted lines are kept; Finish to try again."
                            )
                            continue
                    prompt = _submit_prompt(count_mode, location_id, uncounted)
                    if count_mode == COUNT_MODE_COMMIT and not lines_by_key:
                        prompt += "\nConfirm this location is empty."
                    confirm = await client.handset_input(
                        prompt,
                        type="buttons",
                        options=["Submit", BACK_OPTION],
                    )
                    if _normalize_choice(confirm) != "submit":
                        continue

                    try:
                        result = await _submit_with_serial_recovery(
                            client,
                            session,
                            submission_headers,
                            lines_by_key,
                            task_header_id=task_header_id,
                            location_id=location_id,
                            count_mode=count_mode,
                            reason_code=reason_code,
                            stock_revision=revision,
                        )
                    except (ValueError, aiohttp.ClientError, asyncio.TimeoutError) as exc:
                        # Keep the captured lines (and the task): a lock
                        # conflict or bad line can be retried or corrected.
                        await client.alert(
                            f"Count not submitted: {exc}\n"
                            "Your counted lines are kept. Finish to retry, or Cancel to release."
                        )
                        continue
                    if result is None:
                        continue
                    await client.refresh_desktop_ui()
                    await client.alert(_summary_text(location_id, result), severity="info")
                    return

                if choice not in {"add loose stock", "add container stock"}:
                    await client.alert("Choose one of the listed options.")
                    continue

                line = await _capture_line(
                    client,
                    session=session,
                    headers=headers,
                    location_id=location_id,
                    use_container=choice == "add container stock",
                    default_owner_id=default_owner_id,
                    always_prompt_owner=always_prompt_owner,
                    allow_create_container_if_missing=allow_create_container_if_missing,
                    counted_serials=lambda product_id: _counted_serials(lines_by_key, product_id),
                )
                if not line:
                    continue

                for captured in line:
                    _merge_count_line(lines_by_key, captured)
                serial_count = sum(1 for captured in line if captured.get("serial_number"))
                quantity = sum(int(captured["counted_quantity"]) for captured in line if not captured.get("serial_number"))
                message = f"Captured {line[0]['product_id']} = {quantity}"
                if serial_count or any(captured.get("unlabelled") for captured in line):
                    message = f"Captured {line[0]['product_id']}: {serial_count} serial(s), {quantity} unlabelled"
                await client.alert(message, severity="info")
        except Exception as exc:
            if task_header_id is not None:
                # Do not leave the queued count claimed by this user.
                try:
                    await _release_task(session, headers, task_header_id)
                except Exception:
                    pass
            await client.alert(str(exc))
