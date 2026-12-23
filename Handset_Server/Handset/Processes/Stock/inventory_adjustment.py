from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Iterable, List, Optional

import aiohttp
from Handset.Common.Flows._api import post_stock
from Handset_Server.diagnostic_http import handset_session

from Handset.Common.Flows._api import build_headers, extract_data, get_location, response_error, response_failure
from Handset.Common.Flows.enter_product_qty import call as enter_product_qty
from Handset.Common.Flows.scan_container import call as scan_container
from Handset.Common.Flows.scan_location import call as scan_location
from Handset.Common.Flows.scan_product import call as scan_product
from Handset.Common.Flows import scan_serials
from runtime_config import API_BASE_URL

__version__ = "1.1.0"
__description__ = "Adjust inventory by counted quantity or delta with owner, container, reason, and reconciliation controls."
__name__ = "Inventory Adjustment"
__category__ = "Inventory"
__default_handset_path__ = "Inventory/Inventory Adjustment"
__default_roles__ = ['admin', 'shift_manager', 'stock_control', 'superuser']

BACK_OPTION = "back"
SKIP_OPTION = "skip"

ENTRY_MODE_COUNT = "counted_quantity"
STALE_COUNT_MESSAGE = "stock changed since it was counted"
ENTRY_MODE_DELTA = "quantity_change"
ENTRY_MODE_PROMPT = "prompt_each_time"

CONTAINER_SCOPE_LOOSE = "loose_only"
CONTAINER_SCOPE_SELECT = "select_each_time"
CONTAINER_SCOPE_REQUIRED = "required"

SHORTAGE_MODE_NEVER = "never_suspend"
SHORTAGE_MODE_ALWAYS = "always_suspend"
SHORTAGE_MODE_PROMPT = "prompt_each_time"
SURPLUS_MODE_DIRECT = "direct_adjustment"
SURPLUS_MODE_SUSPEND = "reconcile_with_suspense"
SURPLUS_MODE_PROMPT = "prompt_each_time"
RECONCILIATION_MODE_DIRECT = "DIRECT"
RECONCILIATION_MODE_SUSPEND = "SUSPEND"
SELECTION_MODES = ["STRICT", "FIFO", "FEFO", "LIFO", "LEFO"]


def _normalize_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _normalize_choice(value: Any) -> str:
    return str(value or "").strip().lower()


def _normalize_reason_code_type(value: Any) -> Optional[str]:
    normalized = _normalize_text(value)
    if normalized is None:
        return None
    return normalized.upper()


def _parse_list(value: Any) -> List[str]:
    if value is None:
        return []
    raw = str(value).replace("\n", ",").replace(";", ",")
    return [item for item in (_normalize_text(part) for part in raw.split(",")) if item]


def _coerce_traceability(product: Dict[str, Any]) -> Dict[str, Any]:
    traceability = product.get("traceability") if isinstance(product, dict) else None
    if isinstance(traceability, dict):
        return {
            "lot_tracked": bool(traceability.get("lot_tracked", False)),
            "expiry_tracked": bool(traceability.get("expiry_tracked", False)),
            "receipt_tracked": bool(traceability.get("receipt_tracked", False)),
            "lot_attributes": list(traceability.get("lot_attributes") or []),
        }
    return {
        "lot_tracked": bool(product.get("lot_tracked", False)),
        "expiry_tracked": bool(product.get("expiry_tracked", False)),
        "receipt_tracked": bool(product.get("receipt_tracked", False)),
        "lot_attributes": [],
    }


def _iter_lot_attributes(traceability: Dict[str, Any]) -> Iterable[Dict[str, Any]]:
    rows = list(traceability.get("lot_attributes") or [])
    rows.sort(
        key=lambda row: (
            int(row.get("display_order", 0) or 0),
            str(row.get("name") or row.get("id") or ""),
        )
    )
    for row in rows:
        if bool(row.get("capture_on_receipt", False)) or bool(row.get("required_on_receipt", False)):
            yield row


def _select_options(attribute: Dict[str, Any]) -> List[str]:
    config = attribute.get("config") or {}
    raw_options = config.get("allowed_values") or config.get("options") or config.get("choices") or []
    options: List[str] = []
    for option in raw_options:
        text = _normalize_text(option)
        if text is not None:
            options.append(text)
    return options


async def _prompt_input(
    client,
    *,
    prompt: str,
    required: bool = True,
    back_option: str = BACK_OPTION,
    validator=None,
):
    while True:
        response = await client.handset_input(prompt, type="input", options=[back_option])
        response_text = str(response or "").strip()
        if _normalize_choice(response_text) == back_option:
            return {"status": "cancel", "value": None}
        if not response_text:
            if required:
                await client.alert("This field is required.")
                continue
            return {"status": "ok", "value": None}
        try:
            value = validator(response_text) if validator is not None else response_text
        except ValueError as exc:
            await client.alert(str(exc))
            continue
        return {"status": "ok", "value": value}


def _validate_date_text(value: str) -> str:
    try:
        return date.fromisoformat(str(value).strip()).isoformat()
    except ValueError as exc:
        raise ValueError("Enter a valid date in YYYY-MM-DD format.") from exc


def _validate_number_text(value: str) -> Any:
    try:
        numeric = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("Enter a valid number.") from exc
    if numeric == numeric.to_integral_value():
        return int(numeric)
    return float(numeric)


def _validate_boolean_text(value: str) -> bool:
    lowered = _normalize_choice(value)
    if lowered in {"yes", "y", "true", "1"}:
        return True
    if lowered in {"no", "n", "false", "0"}:
        return False
    raise ValueError("Enter yes or no.")


async def _prompt_attribute_value(client, product: Dict[str, Any], attribute: Dict[str, Any]):
    label = str(attribute.get("name") or attribute.get("id") or "Attribute").strip()
    data_type = str(attribute.get("data_type") or "text").strip().lower()
    required = bool(attribute.get("required_on_receipt", False))
    product_label = str(product.get("id") or "").strip()
    description = str(product.get("description") or "").strip()
    if description:
        product_label = f"{product_label} - {description}"

    if data_type == "boolean":
        options = ["yes", "no"]
        if not required:
            options.append(SKIP_OPTION)
        options.append(BACK_OPTION)
        while True:
            response = await client.handset_input(
                f"{label}\nProduct: {product_label}",
                type="select",
                options=options,
            )
            choice = _normalize_choice(response)
            if choice == BACK_OPTION:
                return {"status": "cancel", "value": None}
            if not required and choice == SKIP_OPTION:
                return {"status": "ok", "value": None}
            try:
                return {"status": "ok", "value": _validate_boolean_text(choice)}
            except ValueError as exc:
                await client.alert(str(exc))

    if data_type == "select":
        options = _select_options(attribute)
        if options:
            if not required:
                options.append(SKIP_OPTION)
            options.append(BACK_OPTION)
            while True:
                response = await client.handset_input(
                    f"{label}\nProduct: {product_label}",
                    type="select",
                    options=options,
                )
                choice = str(response or "").strip()
                normalized = _normalize_choice(choice)
                if normalized == BACK_OPTION:
                    return {"status": "cancel", "value": None}
                if not required and normalized == SKIP_OPTION:
                    return {"status": "ok", "value": None}
                if choice in options:
                    return {"status": "ok", "value": choice}
                await client.alert("Choose one of the listed options.")

    validator = _normalize_text
    prompt = f"{label}\nProduct: {product_label}"
    if data_type == "date":
        prompt += "\nEnter date (YYYY-MM-DD)"
        validator = _validate_date_text
    elif data_type == "number":
        prompt += "\nEnter number"
        validator = _validate_number_text
    else:
        prompt += "\nEnter value"

    result = await _prompt_input(
        client,
        prompt=prompt,
        required=required,
        validator=validator,
    )
    if result["status"] != "ok":
        return result
    return {"status": "ok", "value": result["value"]}


async def _capture_traceability(
    client,
    *,
    product: Dict[str, Any],
    receipt_id: Optional[str] = None,
    lot_code: Optional[str] = None,
    expiry_date: Optional[str] = None,
    capture_lot_attributes: bool = False,
    capture_condition: bool = False,
    condition_code: Optional[str] = None,
):
    traceability = _coerce_traceability(product)
    normalized_receipt_id = _normalize_text(receipt_id)
    normalized_lot_code = _normalize_text(lot_code)
    normalized_expiry_date = _normalize_text(expiry_date)
    lot_attributes: Dict[str, Any] = {}
    prompted = False

    if traceability["receipt_tracked"] and normalized_receipt_id is None:
        prompted = True
        result = await _prompt_input(
            client,
            prompt="Scan or Enter Receipt ID",
            required=True,
            validator=_normalize_text,
        )
        if result["status"] != "ok":
            return {"status": "cancel", "outputs": {}}
        normalized_receipt_id = result["value"]

    if traceability["lot_tracked"] and normalized_lot_code is None:
        prompted = True
        result = await _prompt_input(
            client,
            prompt="Scan or Enter Lot Code",
            required=True,
            validator=_normalize_text,
        )
        if result["status"] != "ok":
            return {"status": "cancel", "outputs": {}}
        normalized_lot_code = result["value"]

    if traceability["expiry_tracked"] and normalized_expiry_date is None:
        prompted = True
        result = await _prompt_input(
            client,
            prompt="Enter Expiry Date\nFormat: YYYY-MM-DD",
            required=True,
            validator=_validate_date_text,
        )
        if result["status"] != "ok":
            return {"status": "cancel", "outputs": {}}
        normalized_expiry_date = result["value"]

    if capture_lot_attributes:
        for attribute in _iter_lot_attributes(traceability):
            prompted = True
            attr_result = await _prompt_attribute_value(client, product, attribute)
            if attr_result["status"] != "ok":
                return {"status": "cancel", "outputs": {}}
            if attr_result["value"] is not None:
                attribute_id = _normalize_text(attribute.get("id"))
                if attribute_id:
                    lot_attributes[attribute_id] = attr_result["value"]

    if capture_condition and condition_code is None:
        condition_result = await _prompt_input(client, prompt="Stock condition code\nLeave blank for GOOD", required=False)
        if condition_result["status"] != "ok":
            return {"status": "cancel", "outputs": {}}
        condition_code = str(condition_result["value"] or "GOOD").strip().upper()
        prompted = True
    return {
        "status": "ok",
        "outputs": {
            "prompted": prompted,
            "receipt_id": normalized_receipt_id,
            "lot_code": normalized_lot_code,
            "expiry_date": normalized_expiry_date,
            "lot_attributes": lot_attributes,
            "condition_code": condition_code or "GOOD",
        },
    }


async def _list_active_owners(session, headers, client_id: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    page_number = 1
    while True:
        params = {
            "page[number]": page_number,
            "page[size]": 200,
            "filter[client_id]": client_id,
            "filter[active]": "true",
        }
        async with session.get(f"{API_BASE_URL}/owners", params=params, headers=headers) as response:
            if response.status != 200:
                raise ValueError(await response_error(response))
            payload = await response.json()
            data = extract_data(payload)
            if not isinstance(data, list):
                raise ValueError("Owner lookup returned an unexpected payload")
            rows.extend(item for item in data if isinstance(item, dict))
            meta = payload.get("meta") if isinstance(payload, dict) else {}
            page = meta.get("page") if isinstance(meta, dict) else {}
            total_pages = int(page.get("total_pages") or 1)
            if page_number >= total_pages:
                return rows
            page_number += 1


async def _list_reason_codes_for_type(
    session,
    *,
    headers,
    type_code: Optional[str],
) -> List[str]:
    normalized_type_code = _normalize_reason_code_type(type_code)
    if normalized_type_code is None:
        return []

    rows: List[str] = []
    page_number = 1
    while True:
        params = {
            "page[number]": page_number,
            "page[size]": 200,
            "filter[active]": "true",
            "filter[type_code]": normalized_type_code,
        }
        async with session.get(
            f"{API_BASE_URL}/reason-codes",
            params=params,
            headers=headers,
        ) as response:
            if response.status != 200:
                raise ValueError(await response_error(response))
            payload = await response.json()

        data = extract_data(payload)
        if not isinstance(data, list):
            raise ValueError("Reason code lookup returned an unexpected payload")

        for item in data:
            if not isinstance(item, dict):
                continue
            code = _normalize_text(item.get("code"))
            if code is not None:
                rows.append(code)

        meta = payload.get("meta") if isinstance(payload, dict) else {}
        page = meta.get("page") if isinstance(meta, dict) else {}
        total_pages = int(page.get("total_pages") or 1)
        if page_number >= total_pages:
            break
        page_number += 1

    return list(dict.fromkeys(rows))


async def _resolve_owner(
    client,
    *,
    session,
    headers,
    product: Dict[str, Any],
    default_owner_id: Optional[str],
    always_prompt_owner: bool,
):
    client_id = _normalize_text(product.get("client_id"))
    if client_id is None:
        raise ValueError("Selected product does not have a client_id; owner cannot be resolved")

    active_owners = await _list_active_owners(session, headers, client_id)
    if not active_owners:
        raise ValueError(f"No active owners configured for client {client_id}")

    default_owner_id = _normalize_text(default_owner_id)
    if default_owner_id and not always_prompt_owner:
        for owner in active_owners:
            if str(owner.get("id") or "").strip() == default_owner_id:
                return {"status": "ok", "owner_id": default_owner_id, "prompted": False}
        await client.alert(
            f"Configured default owner '{default_owner_id}' is not active for client {client_id}. "
            "Choose an owner manually."
        )

    if len(active_owners) == 1 and not always_prompt_owner:
        return {
            "status": "ok",
            "owner_id": str(active_owners[0].get("id") or "").strip(),
            "prompted": False,
        }

    owner_by_id = {
        str(owner.get("id") or "").strip(): owner
        for owner in active_owners
        if _normalize_text(owner.get("id")) is not None
    }
    owner_ids = [owner_id for owner_id in owner_by_id.keys() if owner_id]
    owner_ids.sort()

    if len(owner_ids) <= 10:
        options = owner_ids + [BACK_OPTION]
        while True:
            response = await client.handset_input(
                "Select Owner",
                type="select",
                options=options,
            )
            choice = str(response or "").strip()
            if _normalize_choice(choice) == BACK_OPTION:
                return {"status": "cancel", "owner_id": None, "prompted": True}
            if choice in owner_by_id:
                return {"status": "ok", "owner_id": choice, "prompted": True}
            await client.alert("Choose one of the listed owners.")

    while True:
        response = await client.handset_input(
            "Enter Owner ID",
            type="input",
            options=[BACK_OPTION],
        )
        choice = str(response or "").strip()
        if _normalize_choice(choice) == BACK_OPTION:
            return {"status": "cancel", "owner_id": None, "prompted": True}
        if choice in owner_by_id:
            return {"status": "ok", "owner_id": choice, "prompted": True}
        await client.alert(f"Owner '{choice}' is not active for client {client_id}.")


async def _load_inventory_scope(
    session,
    *,
    headers,
    product_id: str,
    owner_id: str,
    location_id: str,
    container_id: Optional[str],
    receipt_id: Optional[str],
    lot_code: Optional[str],
    expiry_date: Optional[str],
    condition_code: str = "GOOD",
) -> Dict[str, Any]:
    rows: List[Dict[str, Any]] = []
    page_number = 1

    while True:
        params = {
            "page[number]": page_number,
            "page[size]": 500,
            "sort": "creation_date,id",
            "include": "lot",
            "filter[product_id]": product_id,
            "filter[owner_id]": owner_id,
            "filter[location_id]": location_id,
            "filter[condition_code]": condition_code,
        }
        if container_id is not None:
            params["filter[container_id]"] = container_id
        else:
            params["filter[has_container]"] = "false"
        if receipt_id is not None:
            params["filter[receipt_id]"] = receipt_id
        if lot_code is not None:
            params["filter[lot_code]"] = lot_code
        if expiry_date is not None:
            params["filter[expiry_date_from]"] = expiry_date
            params["filter[expiry_date_to]"] = expiry_date

        async with session.get(f"{API_BASE_URL}/inventory", params=params, headers=headers) as response:
            if response.status != 200:
                raise ValueError(await response_error(response))
            payload = await response.json()
            data = extract_data(payload)
            if not isinstance(data, list):
                raise ValueError("Inventory lookup returned an unexpected payload")
            rows.extend(item for item in data if isinstance(item, dict))
            meta = payload.get("meta") if isinstance(payload, dict) else {}
            page = meta.get("page") if isinstance(meta, dict) else {}
            total_pages = int(page.get("total_pages") or 1)
            if page_number >= total_pages:
                break
            page_number += 1

    on_hand = 0
    allocated = 0
    unallocated = 0
    for row in rows:
        quantity = int(row.get("quantity") or 0)
        allocated_quantity = int(row.get("allocated_quantity") or 0)
        unallocated_quantity = row.get("unallocated_quantity")
        on_hand += quantity
        allocated += allocated_quantity
        if unallocated_quantity is None:
            unallocated += max(0, quantity - allocated_quantity)
        else:
            unallocated += int(unallocated_quantity or 0)

    return {
        "rows": rows,
        "on_hand": on_hand,
        "allocated": allocated,
        "unallocated": unallocated,
    }


def _layer_summary_lines(rows: List[Dict[str, Any]], max_rows: int = 3) -> List[str]:
    lines: List[str] = []
    for row in rows[:max_rows]:
        parts: List[str] = []
        receipt_id = _normalize_text(row.get("receipt_id"))
        lot_code = _normalize_text(row.get("lot_code"))
        quantity = int(row.get("quantity") or 0)
        unallocated = int(row.get("unallocated_quantity") or max(0, quantity - int(row.get("allocated_quantity") or 0)))
        if receipt_id:
            parts.append(receipt_id)
        if lot_code:
            parts.append(f"lot {lot_code}")
        parts.append(f"{quantity} on hand")
        parts.append(f"{unallocated} free")
        lines.append("- " + " | ".join(parts))
    if len(rows) > max_rows:
        lines.append(f"- +{len(rows) - max_rows} more layer(s)")
    return lines


def _format_signed_quantity(value: int) -> str:
    return f"+{value}" if value > 0 else str(value)


def _scope_label(location_id: str, container_id: Optional[str]) -> str:
    if container_id:
        return f"{location_id} / container {container_id}"
    return f"{location_id} / loose stock"


async def _resolve_entry_mode(client, configured_mode: str) -> Optional[str]:
    if configured_mode != ENTRY_MODE_PROMPT:
        return configured_mode

    options = ["Adjustment quantity", "Stock count", BACK_OPTION]
    while True:
        response = await client.handset_input(
            "Choose adjustment mode",
            type="select",
            options=options,
        )
        choice = _normalize_choice(response)
        if choice == BACK_OPTION:
            return None
        if choice == "adjustment quantity":
            return ENTRY_MODE_DELTA
        if choice == "stock count":
            return ENTRY_MODE_COUNT
        await client.alert("Choose one of the listed options.")


async def _resolve_quantity_change(
    client,
    *,
    product_id: str,
    inventory_summary: Dict[str, Any],
    entry_mode: str,
):
    if entry_mode == ENTRY_MODE_COUNT:
        result = await enter_product_qty(
            client,
            product_id=product_id,
            prompt="Enter Counted Quantity",
            allow_zero=True,
        )
        if result["status"] == "cancel":
            return {"status": "cancel"}

        counted_quantity = int(result["outputs"]["base_qty"])
        if counted_quantity < int(inventory_summary["allocated"]):
            await client.alert(
                "Counted quantity is below allocated stock for this scope. "
                "Release allocations or count a narrower scope."
            )
            return {"status": "retry"}

        quantity_change = counted_quantity - int(inventory_summary["on_hand"])
        return {
            "status": "ok",
            "entry_mode": entry_mode,
            "counted_quantity": counted_quantity,
            "quantity_change": quantity_change,
            "entered_qty": result["outputs"].get("entered_qty"),
            "entered_uom_code": result["outputs"].get("entered_uom_code"),
        }

    while True:
        direction = await client.handset_input(
            "Choose adjustment direction",
            type="select",
            options=["Increase", "Decrease", BACK_OPTION],
        )
        choice = _normalize_choice(direction)
        if choice == BACK_OPTION:
            return {"status": "cancel"}
        if choice not in {"increase", "decrease"}:
            await client.alert("Choose Increase or Decrease.")
            continue

        result = await enter_product_qty(
            client,
            product_id=product_id,
            prompt="Enter Adjustment Quantity",
        )
        if result["status"] == "cancel":
            continue

        magnitude = int(result["outputs"]["base_qty"])
        quantity_change = magnitude if choice == "increase" else -magnitude
        # Held and allocated units can be written off too: holds are released
        # and untasked allocations reallocated. The server refuses units on
        # open tasks.
        if quantity_change < 0 and magnitude > int(inventory_summary["on_hand"]):
            await client.alert(
                "Requested decrease exceeds stock on hand for this scope."
            )
            continue

        return {
            "status": "ok",
            "entry_mode": entry_mode,
            "counted_quantity": None,
            "quantity_change": quantity_change,
            "entered_qty": result["outputs"].get("entered_qty"),
            "entered_uom_code": result["outputs"].get("entered_uom_code"),
        }


async def _resolve_reason_code(
    client,
    *,
    positive_reason_codes: List[str],
    negative_reason_codes: List[str],
    always_prompt_reason_code: bool,
    default_increase_reason_code: Optional[str],
    default_decrease_reason_code: Optional[str],
    allow_manual_reason_code_entry: bool,
    quantity_change: int,
):
    configured_reason_codes = positive_reason_codes if quantity_change > 0 else negative_reason_codes

    default_reason_code = (
        _normalize_text(default_increase_reason_code)
        if quantity_change > 0
        else _normalize_text(default_decrease_reason_code)
    )

    if not always_prompt_reason_code:
        if default_reason_code is not None:
            return {"status": "ok", "reason_code": default_reason_code, "prompted": False}
        if len(configured_reason_codes) == 1:
            return {"status": "ok", "reason_code": configured_reason_codes[0], "prompted": False}

    if configured_reason_codes:
        options = list(configured_reason_codes) + [BACK_OPTION]
        while True:
            response = await client.handset_input(
                "Select Reason Code",
                type="select",
                options=options,
            )
            choice = str(response or "").strip()
            if _normalize_choice(choice) == BACK_OPTION:
                return {"status": "cancel", "prompted": True}
            if choice in configured_reason_codes:
                return {"status": "ok", "reason_code": choice, "prompted": True}
            await client.alert("Choose one of the listed reason codes.")

    if not allow_manual_reason_code_entry:
        direction_label = "increase" if quantity_change > 0 else "decrease"
        return {
            "status": "error",
            "prompted": False,
            "message": (
                f"No handset reason code choices are configured for {direction_label} adjustments. "
                "Set a reason code type or a direction-specific default reason code in process settings."
            ),
        }

    while True:
        response = await client.handset_input(
            "Enter Reason Code",
            type="input",
            options=[BACK_OPTION],
        )
        choice = _normalize_text(response)
        if _normalize_choice(response) == BACK_OPTION:
            return {"status": "cancel", "prompted": True}
        if choice is not None:
            return {"status": "ok", "reason_code": choice, "prompted": True}
        await client.alert("Reason code cannot be blank.")


async def _resolve_reconciliation_mode(
    client,
    *,
    quantity_change: int,
    shortage_mode: str,
    surplus_mode: str,
):
    if quantity_change > 0:
        if surplus_mode == SURPLUS_MODE_SUSPEND:
            return {
                "status": "ok",
                "reconciliation_mode": RECONCILIATION_MODE_SUSPEND,
                "prompted": False,
            }
        if surplus_mode == SURPLUS_MODE_DIRECT:
            return {
                "status": "ok",
                "reconciliation_mode": RECONCILIATION_MODE_DIRECT,
                "prompted": False,
            }

        prompt = "Handle found stock how?"
        suspense_label = "Reconcile with suspense"
    else:
        if shortage_mode == SHORTAGE_MODE_ALWAYS:
            return {
                "status": "ok",
                "reconciliation_mode": RECONCILIATION_MODE_SUSPEND,
                "prompted": False,
            }
        if shortage_mode == SHORTAGE_MODE_NEVER:
            return {
                "status": "ok",
                "reconciliation_mode": RECONCILIATION_MODE_DIRECT,
                "prompted": False,
            }

        prompt = "Handle shortage how?"
        suspense_label = "Move to suspense"

    while True:
        response = await client.handset_input(
            prompt,
            type="select",
            options=["Direct adjustment", suspense_label, BACK_OPTION],
        )
        choice = _normalize_choice(response)
        if choice == BACK_OPTION:
            return {"status": "cancel", "prompted": True}
        if choice == "direct adjustment":
            return {
                "status": "ok",
                "reconciliation_mode": RECONCILIATION_MODE_DIRECT,
                "prompted": True,
            }
        if choice == _normalize_choice(suspense_label):
            return {
                "status": "ok",
                "reconciliation_mode": RECONCILIATION_MODE_SUSPEND,
                "prompted": True,
            }
        await client.alert("Choose one of the listed options.")


def _build_confirm_prompt(
    *,
    location_id: str,
    container_id: Optional[str],
    product: Dict[str, Any],
    owner_id: str,
    inventory_summary: Dict[str, Any],
    quantity_change: int,
    counted_quantity: Optional[int],
    reason_code: str,
    reconciliation_mode: str,
    show_inventory_breakdown: bool,
    traceability: Dict[str, Any],
    serial_numbers: Optional[List[str]] = None,
) -> str:
    lines = [
        "Confirm Inventory Adjustment",
        f"Scope: {_scope_label(location_id, container_id)}",
        f"Product: {str(product.get('id') or '').strip()}",
        f"Owner: {owner_id}",
        (
            f"Current: {int(inventory_summary['on_hand'])} on hand / "
            f"{int(inventory_summary['unallocated'])} free / "
            f"{int(inventory_summary['allocated'])} allocated"
        ),
    ]

    receipt_id = _normalize_text(traceability.get("receipt_id"))
    lot_code = _normalize_text(traceability.get("lot_code"))
    expiry_date = _normalize_text(traceability.get("expiry_date"))
    if receipt_id:
        lines.append(f"Receipt: {receipt_id}")
    if lot_code:
        lines.append(f"Lot: {lot_code}")
    if expiry_date:
        lines.append(f"Expiry: {expiry_date}")

    if counted_quantity is not None:
        lines.append(f"Counted: {counted_quantity}")
    lines.append(f"Change: {_format_signed_quantity(quantity_change)}")
    lines.append(f"Reason: {reason_code}")
    if serial_numbers:
        lines.append(f"Serials: {len(serial_numbers)} scanned")
    lines.append(
        "Reconciliation: With suspense"
        if reconciliation_mode == RECONCILIATION_MODE_SUSPEND
        else "Reconciliation: Direct adjustment"
    )

    if show_inventory_breakdown and inventory_summary["rows"]:
        lines.append("Layers:")
        lines.extend(_layer_summary_lines(inventory_summary["rows"]))

    return "\n".join(lines)


async def _post_adjustment(session, *, headers, payload: Dict[str, Any]) -> Dict[str, Any]:
    async with post_stock(session,
        f"{API_BASE_URL}/inventory/adjust",
        json=payload,
        headers=headers,
    ) as response:
        if response.status != 200:
            raise await response_failure(response)
        payload = await response.json()
        data = extract_data(payload)
        if not isinstance(data, dict):
            raise ValueError("Inventory adjustment response was malformed")
        return data


def _build_success_message(result: Dict[str, Any], *, location_id: str, quantity_change: int) -> str:
    operation_type = str(result.get("operation_type") or "ADJUSTMENT").strip()
    reconciliation_mode = str(result.get("reconciliation_mode") or RECONCILIATION_MODE_DIRECT).strip()
    moved_quantity = int(result.get("moved_quantity") or 0)
    adjusted_quantity = int(result.get("adjusted_quantity") or 0)

    lines = [
        f"Inventory updated at {location_id}",
        f"Change: {_format_signed_quantity(quantity_change)}",
        (
            "Reconciliation: With suspense"
            if reconciliation_mode == RECONCILIATION_MODE_SUSPEND
            else "Reconciliation: Direct adjustment"
        ),
        f"Operation: {operation_type}",
    ]
    if moved_quantity:
        lines.append(f"Moved: {moved_quantity}")
    if adjusted_quantity:
        lines.append(f"Adjusted: {adjusted_quantity}")
    return "\n".join(lines)


def _needs_serials(
    product: Dict[str, Any],
    *,
    quantity_change: int,
    reconciliation_mode: str,
    location: Optional[Dict[str, Any]],
) -> bool:
    """Whether the adjust API needs one serial per unit for this adjustment.

    IN_OUT and FULL products name serials on direct write-offs and found stock.
    Suspense moves and restores are moves, and write-offs from the suspense
    location can't name serials, so neither asks for them.
    """
    if not scan_serials.captures_on_adjustment(product) or not quantity_change:
        return False
    if reconciliation_mode != RECONCILIATION_MODE_DIRECT:
        return False
    # The locations API flags the configured suspense location.
    if bool((location or {}).get("is_suspense")):
        return False
    return True


def _serials_cancel_stage(*, reconciliation_prompted: bool, reason_prompted: bool) -> str:
    return _confirm_cancel_stage(
        reconciliation_prompted=reconciliation_prompted,
        reason_prompted=reason_prompted,
    )


def _product_cancel_stage(*, location_prompted: bool, container_scope_prompted: bool) -> Optional[str]:
    if container_scope_prompted:
        return "container_scope"
    if location_prompted:
        return "location"
    return None


def _traceability_cancel_stage(*, owner_prompted: bool) -> str:
    if owner_prompted:
        return "owner"
    return "product"


def _quantity_cancel_stage(*, entry_mode_setting: str, traceability_prompted: bool) -> str:
    if entry_mode_setting == ENTRY_MODE_PROMPT:
        return "entry_mode"
    if traceability_prompted:
        return "traceability"
    return "product"


def _reconciliation_cancel_stage(*, reason_prompted: bool) -> str:
    if reason_prompted:
        return "reason"
    return "quantity"


def _confirm_cancel_stage(*, reconciliation_prompted: bool, reason_prompted: bool) -> str:
    if reconciliation_prompted:
        return "shortage_mode"
    if reason_prompted:
        return "reason"
    return "quantity"


async def start(client, user, config, **kwargs):
    await client.title(__name__)

    default_location_id = _normalize_text(
        await config.get(
            "default_location_id",
            default="",
            type="String",
            description="Optional fixed location. Leave blank to prompt for a location scan.",
            category="Scope",
            order=10,
        )
    )
    reuse_location_between_adjustments = bool(
        await config.get(
            "reuse_location_between_adjustments",
            default=True,
            type="Boolean",
            description="After a successful adjustment, keep the same location for the next product.",
            category="Scope",
            order=20,
        )
    )
    default_owner_id = _normalize_text(
        await config.get(
            "default_owner_id",
            default="",
            type="String",
            description="Optional owner id to use by default when adjusting stock.",
            category="Scope",
            order=30,
        )
    )
    always_prompt_owner = bool(
        await config.get(
            "always_prompt_owner",
            default=False,
            type="Boolean",
            description="Prompt for an owner every time instead of auto-using a configured or single active owner.",
            category="Scope",
            order=40,
        )
    )
    container_scope_mode = str(
        await config.get(
            "container_scope_mode",
            default="select_each_time",
            type="String",
            description="How the process should scope stock to loose inventory or a container.",
            category="Scope",
            order=50,
            options=[
                "loose_only",
                "select_each_time",
                "required",
            ],
        )
        or CONTAINER_SCOPE_SELECT
    ).strip()
    allow_create_container_if_missing = bool(
        await config.get(
            "allow_create_container_if_missing",
            default=False,
            type="Boolean",
            description="When container scope is used, allow scanning a new container id that does not already exist.",
            category="Scope",
            order=60,
        )
    )
    entry_mode_setting = str(
        await config.get(
            "entry_mode",
            default="quantity_change",
            type="String",
            description="Use adjustment quantity by default, stock count, or prompt the operator each time.",
            category="Adjustment",
            order=110,
            options=[
                "quantity_change",
                "counted_quantity",
                "prompt_each_time",
            ],
        )
        or ENTRY_MODE_DELTA
    ).strip()
    selection_mode = str(
        await config.get(
            "selection_mode",
            default="FEFO",
            type="String",
            description="Stock layer selection mode when multiple inventory layers match the chosen scope.",
            category="Adjustment",
            order=120,
            options=["STRICT", "FIFO", "FEFO", "LIFO", "LEFO"],
        )
        or "FEFO"
    ).strip().upper()
    surplus_mode = str(
        await config.get(
            "surplus_mode",
            default="direct_adjustment",
            type="String",
            description="How to handle positive variances: direct adjustment, suspense reconciliation, or prompt each time.",
            category="Adjustment",
            order=130,
            options=[
                "direct_adjustment",
                "reconcile_with_suspense",
                "prompt_each_time",
            ],
        )
        or SURPLUS_MODE_DIRECT
    ).strip()
    shortage_mode = str(
        await config.get(
            "shortage_mode",
            default="prompt_each_time",
            type="String",
            description="How to handle negative variances: direct adjustment, move to suspense, or prompt each time.",
            category="Adjustment",
            order=140,
            options=[
                "never_suspend",
                "always_suspend",
                "prompt_each_time",
            ],
        )
        or SHORTAGE_MODE_PROMPT
    ).strip()
    increase_reason_code_type = _normalize_reason_code_type(
        await config.get(
            "increase_reason_code_type",
            default="ADJUSTMENT_POSITIVE",
            type="String",
            description="Reason code type to use when offering increase-adjustment reasons.",
            category="Reason Codes",
            order=210,
        )
    )
    decrease_reason_code_type = _normalize_reason_code_type(
        await config.get(
            "decrease_reason_code_type",
            default="ADJUSTMENT_NEGATIVE",
            type="String",
            description="Reason code type to use when offering decrease-adjustment reasons.",
            category="Reason Codes",
            order=220,
        )
    )
    default_increase_reason_code = _normalize_text(
        await config.get(
            "default_increase_reason_code",
            default="",
            type="String",
            description="Default reason code for increase adjustments. Leave blank to prompt or use the configured type.",
            category="Reason Codes",
            order=230,
        )
    )
    default_decrease_reason_code = _normalize_text(
        await config.get(
            "default_decrease_reason_code",
            default="",
            type="String",
            description="Default reason code for decrease adjustments. Leave blank to prompt or use the configured type.",
            category="Reason Codes",
            order=240,
        )
    )
    always_prompt_reason_code = bool(
        await config.get(
            "always_prompt_reason_code",
            default=False,
            type="Boolean",
            description="Always prompt for a reason code even when a default is configured for the adjustment direction.",
            category="Reason Codes",
            order=250,
        )
    )
    allow_manual_reason_code_entry = bool(
        await config.get(
            "allow_manual_reason_code_entry",
            default=False,
            type="Boolean",
            description="Allow operators to type a free-text reason code when no configured type or default applies. Disable this to force controlled reason selection.",
            category="Reason Codes",
            order=260,
        )
    )
    confirm_before_submit = bool(
        await config.get(
            "confirm_before_submit",
            default=True,
            type="Boolean",
            description="Require an explicit confirmation screen before posting the adjustment.",
            category="Review",
            order=310,
        )
    )
    show_inventory_breakdown = bool(
        await config.get(
            "show_inventory_breakdown",
            default=True,
            type="Boolean",
            description="Show a short breakdown of matching inventory layers on the confirmation screen.",
            category="Review",
            order=320,
        )
    )

    headers = build_headers(client, include_content_type=True)
    last_location_id: Optional[str] = None
    auto_use_last_location = False
    context: Dict[str, Any] = {}
    stage = "location"

    async with handset_session() as session:
        try:
            positive_reason_codes = await _list_reason_codes_for_type(
                session,
                headers=build_headers(client),
                type_code=increase_reason_code_type,
            )
            negative_reason_codes = await _list_reason_codes_for_type(
                session,
                headers=build_headers(client),
                type_code=decrease_reason_code_type,
            )
        except ValueError as exc:
            message = f"Unable to load reason code options: {exc}"
            await client.alert(message)
            return {"status": "error", "outputs": {}, "message": message}

        while True:
            if stage == "location":
                context = {}

                sticky_location_id = default_location_id
                if sticky_location_id is None and auto_use_last_location and last_location_id:
                    sticky_location_id = last_location_id
                    auto_use_last_location = False

                if sticky_location_id:
                    location, error = await get_location(session, build_headers(client), sticky_location_id)
                    if location is None:
                        if default_location_id and sticky_location_id == default_location_id:
                            await client.alert(
                                f"Configured default location '{default_location_id}' was not found. "
                                "Scan a location instead."
                            )
                            default_location_id = None
                            continue
                        last_location_id = None
                        continue

                    context["location_id"] = sticky_location_id
                    context["location"] = location
                    context["location_prompted"] = False
                    stage = "container_scope"
                    continue

                result = await scan_location(
                    client,
                    user,
                    prompt="Scan Adjustment Location",
                    back_option=BACK_OPTION,
                    session=session,
                    headers=build_headers(client),
                )
                if result["status"] == "cancel":
                    return {"status": "cancel", "outputs": {}}
                context["location_id"] = result["outputs"]["location_id"]
                context["location"] = result["outputs"]["location"]
                context["location_prompted"] = True
                stage = "container_scope"

            elif stage == "container_scope":
                context.pop("container_id", None)
                context.pop("container", None)

                if container_scope_mode == CONTAINER_SCOPE_LOOSE:
                    context["container_scope_prompted"] = False
                    stage = "product"
                    continue

                if container_scope_mode == CONTAINER_SCOPE_REQUIRED:
                    context["container_scope_prompted"] = True
                    result = await scan_container(
                        client,
                        user,
                        prompt="Scan Container",
                        required_location_id=context["location_id"],
                        allow_create_if_missing=allow_create_container_if_missing,
                        allow_if_empty=True,
                        back_option=BACK_OPTION,
                        session=session,
                        headers=build_headers(client),
                    )
                    if result["status"] == "cancel":
                        stage = "location"
                        continue
                    context["container_id"] = result["outputs"]["container_id"]
                    context["container"] = result["outputs"].get("container")
                    stage = "product"
                    continue

                response = await client.handset_input(
                    "Choose stock scope",
                    type="select",
                    options=["Loose stock", "Container", BACK_OPTION],
                )
                context["container_scope_prompted"] = True
                choice = _normalize_choice(response)
                if choice == BACK_OPTION:
                    stage = "location"
                    continue
                if choice == "loose stock":
                    stage = "product"
                    continue
                if choice != "container":
                    await client.alert("Choose loose stock or container.")
                    continue

                result = await scan_container(
                    client,
                    user,
                    prompt="Scan Container",
                    required_location_id=context["location_id"],
                    allow_create_if_missing=allow_create_container_if_missing,
                    allow_if_empty=True,
                    back_option=BACK_OPTION,
                    session=session,
                    headers=build_headers(client),
                )
                if result["status"] == "cancel":
                    continue
                context["container_id"] = result["outputs"]["container_id"]
                context["container"] = result["outputs"].get("container")
                stage = "product"

            elif stage == "product":
                result = await scan_product(
                    client,
                    user,
                    prompt="Scan Product",
                    back_option=BACK_OPTION,
                    session=session,
                    headers=build_headers(client),
                )
                if result["status"] == "cancel":
                    previous_stage = _product_cancel_stage(
                        location_prompted=bool(context.get("location_prompted")),
                        container_scope_prompted=bool(context.get("container_scope_prompted")),
                    )
                    if previous_stage is None:
                        return {"status": "cancel", "outputs": {}}
                    stage = previous_stage
                    continue
                context["product"] = result["outputs"]["product"]
                context["product_id"] = result["outputs"]["product_id"]
                context.pop("serial_numbers", None)
                stage = "owner"

            elif stage == "owner":
                try:
                    owner_result = await _resolve_owner(
                        client,
                        session=session,
                        headers=build_headers(client),
                        product=context["product"],
                        default_owner_id=default_owner_id,
                        always_prompt_owner=always_prompt_owner,
                    )
                except ValueError as exc:
                    await client.alert(str(exc))
                    stage = "product"
                    continue

                if owner_result["status"] != "ok":
                    stage = "product"
                    continue

                context["owner_id"] = owner_result["owner_id"]
                context["owner_prompted"] = bool(owner_result.get("prompted"))
                stage = "traceability"

            elif stage == "traceability":
                result = await _capture_traceability(
                    client,
                    product=context["product"],
                    capture_condition=True,
                    receipt_id=context.get("receipt_id"),
                    lot_code=context.get("lot_code"),
                    expiry_date=context.get("expiry_date"),
                    condition_code=context.get("condition_code"),
                )
                if result["status"] != "ok":
                    stage = _traceability_cancel_stage(
                        owner_prompted=bool(context.get("owner_prompted"))
                    )
                    continue
                context.update(result["outputs"])
                context["traceability_prompted"] = bool(result["outputs"].get("prompted"))
                stage = "inventory"

            elif stage == "inventory":
                try:
                    context["inventory_summary"] = await _load_inventory_scope(
                        session,
                        headers=build_headers(client),
                        product_id=context["product_id"],
                        owner_id=context["owner_id"],
                        location_id=context["location_id"],
                        container_id=context.get("container_id"),
                        receipt_id=context.get("receipt_id"),
                        lot_code=context.get("lot_code"),
                        expiry_date=context.get("expiry_date"),
                    condition_code=context.get("condition_code", "GOOD"),
                    )
                except ValueError as exc:
                    await client.alert(str(exc))
                    stage = "traceability"
                    continue
                stage = "quantity" if context.pop("recount", False) else "entry_mode"

            elif stage == "entry_mode":
                entry_mode = await _resolve_entry_mode(client, entry_mode_setting)
                if entry_mode is None:
                    stage = "traceability"
                    continue
                context["entry_mode"] = entry_mode
                stage = "quantity"

            elif stage == "quantity":
                result = await _resolve_quantity_change(
                    client,
                    product_id=context["product_id"],
                    inventory_summary=context["inventory_summary"],
                    entry_mode=context["entry_mode"],
                )
                if result["status"] == "cancel":
                    stage = _quantity_cancel_stage(
                        entry_mode_setting=entry_mode_setting,
                        traceability_prompted=bool(context.get("traceability_prompted")),
                    )
                    continue
                if result["status"] == "retry":
                    continue

                context["quantity_change"] = int(result["quantity_change"])
                context["counted_quantity"] = result["counted_quantity"]
                context["entered_qty"] = result.get("entered_qty")
                context["entered_uom_code"] = result.get("entered_uom_code")

                if context["quantity_change"] == 0:
                    await client.alert(
                        "Count matches current stock for this scope. No adjustment was posted.",
                        severity="info",
                    )
                    stage = "product"
                    continue

                stage = "reason"

            elif stage == "reason":
                context["reason_code_type"] = (
                    increase_reason_code_type
                    if context["quantity_change"] > 0
                    else decrease_reason_code_type
                )
                result = await _resolve_reason_code(
                    client,
                    positive_reason_codes=positive_reason_codes,
                    negative_reason_codes=negative_reason_codes,
                    always_prompt_reason_code=always_prompt_reason_code,
                    default_increase_reason_code=default_increase_reason_code,
                    default_decrease_reason_code=default_decrease_reason_code,
                    allow_manual_reason_code_entry=allow_manual_reason_code_entry,
                    quantity_change=context["quantity_change"],
                )
                if result["status"] == "error":
                    await client.alert(result["message"])
                    return {"status": "error", "outputs": {}, "message": result["message"]}
                if result["status"] != "ok":
                    stage = "quantity"
                    continue
                context["reason_code"] = result["reason_code"]
                context["reason_prompted"] = bool(result.get("prompted"))
                stage = "shortage_mode"

            elif stage == "shortage_mode":
                result = await _resolve_reconciliation_mode(
                    client,
                    quantity_change=context["quantity_change"],
                    shortage_mode=shortage_mode,
                    surplus_mode=surplus_mode,
                )
                if result["status"] != "ok":
                    stage = _reconciliation_cancel_stage(
                        reason_prompted=bool(context.get("reason_prompted"))
                    )
                    continue
                context["reconciliation_mode"] = result["reconciliation_mode"]
                context["reconciliation_prompted"] = bool(result.get("prompted"))
                stage = "serials"

            elif stage == "serials":
                if not _needs_serials(
                    context["product"],
                    quantity_change=context["quantity_change"],
                    reconciliation_mode=context["reconciliation_mode"],
                    location=context.get("location"),
                ):
                    context.pop("serial_numbers", None)
                    stage = "confirm"
                    continue
                result = await scan_serials.run(
                    client,
                    user,
                    quantity=abs(int(context["quantity_change"])),
                    product_id=context["product_id"],
                    description=context["product"].get("description"),
                    action="found" if context["quantity_change"] > 0 else "removed",
                    initial=context.get("serial_numbers"),
                    back_option=BACK_OPTION,
                )
                context["serial_numbers"] = result["outputs"].get("serial_numbers", [])
                if result["status"] != "ok":
                    stage = _serials_cancel_stage(
                        reconciliation_prompted=bool(context.get("reconciliation_prompted")),
                        reason_prompted=bool(context.get("reason_prompted")),
                    )
                    continue
                stage = "confirm"

            elif stage == "confirm":
                if not confirm_before_submit:
                    stage = "submit"
                    continue

                prompt = _build_confirm_prompt(
                    location_id=context["location_id"],
                    container_id=context.get("container_id"),
                    product=context["product"],
                    owner_id=context["owner_id"],
                    inventory_summary=context["inventory_summary"],
                    quantity_change=context["quantity_change"],
                    counted_quantity=context.get("counted_quantity"),
                    reason_code=context["reason_code"],
                    reconciliation_mode=context["reconciliation_mode"],
                    show_inventory_breakdown=show_inventory_breakdown,
                    traceability=context,
                    serial_numbers=context.get("serial_numbers"),
                )
                response = await client.handset_input(
                    prompt,
                    type="buttons",
                    options=["Confirm", BACK_OPTION],
                )
                if _normalize_choice(response) == BACK_OPTION:
                    stage = "serials" if context.get("serial_numbers") else _confirm_cancel_stage(
                        reconciliation_prompted=bool(context.get("reconciliation_prompted")),
                        reason_prompted=bool(context.get("reason_prompted")),
                    )
                    continue
                stage = "submit"

            elif stage == "submit":
                payload = {
                    "product_id": context["product_id"],
                    "location_id": context["location_id"],
                    "owner_id": context["owner_id"],
                    "quantity_change": context["quantity_change"],
                    "reason_code": context["reason_code"],
                    "reason_code_type": context.get("reason_code_type"),
                    "reconciliation_mode": context["reconciliation_mode"],
                    "selection_mode": selection_mode,
                    "condition_code": context.get("condition_code", "GOOD"),
                }
                if context.get("receipt_id"):
                    payload["receipt_id"] = context["receipt_id"]
                if context.get("container_id"):
                    payload["container_id"] = context["container_id"]
                if context.get("lot_code"):
                    payload["lot_code"] = context["lot_code"]
                if context.get("expiry_date"):
                    payload["expiry_date"] = context["expiry_date"]
                if context.get("lot_attributes"):
                    payload["lot_attributes"] = context["lot_attributes"]
                if context.get("serial_numbers"):
                    payload["serial_numbers"] = list(context["serial_numbers"])
                if context.get("counted_quantity") is not None:
                    # The change is a difference against the snapshot read
                    # before counting; the server rejects it if stock moved.
                    payload["expected_scope_quantity"] = int(context["inventory_summary"]["on_hand"])

                try:
                    result = await _post_adjustment(
                        session,
                        headers=headers,
                        payload=payload,
                    )
                except ValueError as exc:
                    message = str(exc)
                    if STALE_COUNT_MESSAGE in message.lower():
                        await client.alert(
                            f"{message}\nStock in this scope changed while you were counting. "
                            "Count it again."
                        )
                        context.pop("serial_numbers", None)
                        context.pop("counted_quantity", None)
                        context["recount"] = True
                        stage = "inventory"
                        continue
                    resolved = await scan_serials.resolve_serial_error(
                        client,
                        exc,
                        [{
                            "product_id": context["product_id"],
                            "description": context["product"].get("description"),
                            "serial_numbers": context.get("serial_numbers") or [],
                        }],
                        session=session,
                        headers=build_headers(client),
                        back_option=BACK_OPTION,
                    )
                    if resolved["status"] == "ok":
                        context["serial_numbers"] = resolved["serial_numbers"][0]
                        stage = "confirm"
                        continue
                    if resolved["status"] == "reenter":
                        context.pop("serial_numbers", None)
                        stage = "serials"
                        continue
                    if resolved["status"] == "cancel":
                        stage = "serials"
                        continue
                    if (
                        context["quantity_change"] > 0
                        and "missing required lot attributes" in message.lower()
                    ):
                        await client.alert(
                            "This lot needs additional traceability attributes before stock can be added."
                        )
                        traceability_result = await _capture_traceability(
                            client,
                            product=context["product"],
                            receipt_id=context.get("receipt_id"),
                            lot_code=context.get("lot_code"),
                            expiry_date=context.get("expiry_date"),
                    condition_code=context.get("condition_code", "GOOD"),
                            capture_lot_attributes=True,
                        )
                        if traceability_result["status"] != "ok":
                            stage = "traceability"
                            continue
                        context.update(traceability_result["outputs"])
                        continue

                    await client.alert(message)
                    stage = "confirm"
                    continue

                await client.refresh_desktop_ui()
                await client.alert(
                    _build_success_message(
                        result,
                        location_id=context["location_id"],
                        quantity_change=context["quantity_change"],
                    ),
                    severity="info",
                )

                last_location_id = context["location_id"]
                auto_use_last_location = reuse_location_between_adjustments and not default_location_id
                stage = "location"

            else:
                await client.alert("Unexpected adjustment flow state.")
                return {"status": "error", "outputs": {}, "message": "Unexpected flow state"}
