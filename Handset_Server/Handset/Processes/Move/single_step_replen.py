import asyncio
import sys
import requests
import json
import aiohttp
from Handset.Common.Flows._api import post_stock
from Handset_Server.diagnostic_http import handset_session
from decimal import Decimal, InvalidOperation
from configparser import ConfigParser
import SettingsManager
from Handset.Common.Flows.scan_confirm_product import call as scan_confirm_product
from Handset.Common.Flows.scan_location import call as scan_location
from Handset.Common.Flows._api import build_headers, extract_data, response_error
from Handset.Processes.Stock.inventory_adjustment import (
    _list_reason_codes_for_type,
    _normalize_reason_code_type,
)

from runtime_config import API_BASE_URL, APP_BASE_URL

__version__ = "1.1.0"
__description__ = "Single step replenishment process using new Tasks API"
__name__ = "Single Step Replen"
__default_handset_path__ = "Move/Single Step Replen"


def _normalize_status(status):
    return str(status or "").strip().upper().replace(" ", "_")


def _is_in_progress_for_user(header, user_id):
    return _normalize_status(header.get("status")) == "IN_PROGRESS" and header.get("user_id") == user_id


def _normalize_text(value):
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _normalize_choice(value):
    return str(value or "").strip().lower()


class DispatchError(Exception):
    """The next-task lookup failed for a reason other than an empty queue."""


# Claims refused by another operator winning the same task are retried with the
# next task; anything else stops the process.
CLAIM_RACE_STATUSES = {409}
MAX_CLAIM_RETRIES = 5


async def _config_get(config, key, default, setting_type, description, *, category=None, order=None, options=None):
    kwargs = {
        "default": default,
        "type": setting_type,
        "description": description,
    }
    if category is not None:
        kwargs["category"] = category
    if order is not None:
        kwargs["order"] = order
    if options is not None:
        kwargs["options"] = options
    return await config.get(key, **kwargs)


async def _list_areas(session, headers):
    rows = []
    page_number = 1
    while True:
        params = {
            "page[number]": page_number,
            "page[size]": 200,
            "sort": "id",
        }
        async with session.get(f"{APP_BASE_URL}/api/areas/", params=params, headers=headers) as response:
            if response.status != 200:
                raise ValueError(await response_error(response))
            payload = await response.json()
            data = extract_data(payload)
            if not isinstance(data, list):
                raise ValueError("Area lookup returned an unexpected payload")
            rows.extend(item for item in data if isinstance(item, dict))
            meta = payload.get("meta") if isinstance(payload, dict) else {}
            page = meta.get("page") if isinstance(meta, dict) else {}
            total_pages = int(page.get("total_pages") or 1)
            if page_number >= total_pages:
                return rows
            page_number += 1


async def _select_area(client, session, headers, default_area=None):
    normalized_default = _normalize_text(default_area)
    if normalized_default is not None:
        return normalized_default

    try:
        areas = await _list_areas(session, headers)
    except Exception as exc:
        await client.alert(f"Area lookup failed: {exc}")
        areas = []

    area_ids = [
        str(row.get("id") or "").strip()
        for row in areas
        if _normalize_text(row.get("id")) is not None
    ]
    area_ids = sorted(dict.fromkeys(area_ids))

    if area_ids and len(area_ids) <= 20:
        options = area_ids + ["back"]
        while True:
            response = await client.handset_input("Select Replen Area", type="select", options=options)
            choice = str(response or "").strip()
            if _normalize_choice(choice) == "back":
                return None
            if choice in area_ids:
                return choice
            await client.alert("Choose one of the listed areas.")

    response = await client.handset_input("Enter or Scan Area", type="input", options=["back"])
    if _normalize_choice(response) == "back":
        return None
    return _normalize_text(response)


async def _scan_start_location(client, user, session, headers):
    location_result = await scan_location(
        client,
        user,
        prompt="Scan Start Location",
        back_option="back",
        session=session,
        headers=headers,
    )
    if location_result["status"] == "cancel":
        return None
    return location_result["outputs"]["location_id"]


async def _resolve_under_replenishment_reason(client, session, headers, reason_type):
    normalized_reason_type = _normalize_reason_code_type(reason_type)
    if normalized_reason_type is None:
        return {
            "status": "error",
            "message": "Set under_replenishment_reason_type before capturing under-replenishment reasons.",
        }

    reason_codes = await _list_reason_codes_for_type(
        session,
        headers=headers,
        type_code=normalized_reason_type,
    )
    if not reason_codes:
        return {
            "status": "error",
            "message": f"No active reason codes found for reason type {normalized_reason_type}.",
        }

    options = reason_codes + ["back"]
    while True:
        response = await client.handset_input("Select Under Replen Reason", type="select", options=options)
        choice = str(response or "").strip()
        if _normalize_choice(choice) == "back":
            return {"status": "cancel"}
        if choice in reason_codes:
            return {"status": "ok", "reason_code": choice}
        await client.alert("Choose one of the listed reason codes.")


async def start(client, user, config: SettingsManager, mode=None):
    await client.title("Single Step Replenishment")

    userID = user['id']

    prompt_for_area = await _config_get(config, 'prompt_for_area', False, "Boolean", "Prompt users to select an area before starting replenishment.", category="Dispatch", order=10)
    default_area = await _config_get(config, 'default_area', "", "String", "Default area to use if area selection is not required.", category="Dispatch", order=20)
    require_start_location_scan = await _config_get(config, 'require_start_location_scan', False, "Boolean", "Prompt users to scan a start location so work starts from the next location in walk sequence.", category="Dispatch", order=30)
    require_from_location_scan = await _config_get(config, 'require_from_location_scan', True, "Boolean", "Require users to scan the source location.", category="Scanning", order=40)
    require_product_scan = await _config_get(config, 'require_product_scan', True, "Boolean", "Require users to scan the product before confirming quantity.", category="Scanning", order=50)
    require_to_location_scan = await _config_get(config, 'require_to_location_scan', True, "Boolean", "Require users to scan the destination location.", category="Scanning", order=60)
    allow_over_replenish = await _config_get(config, 'allow_over_replenish', False, "Boolean", "Legacy setting: additional quantities require a separate reserved replenishment task; this process cannot exceed remaining task quantity.", category="Quantity", order=70)
    capture_under_replenishment_reason = await _config_get(config, 'capture_under_replenishment_reason', False, "Boolean", "Capture a reason code when the confirmed quantity is below the planned replenishment quantity.", category="Under Replenishment", order=80)
    under_replenishment_reason_type = await _config_get(config, 'under_replenishment_reason_type', "", "String", "Reason code type used to list valid under-replenishment reason codes.", category="Under Replenishment", order=90)

    headers = build_headers(client, include_content_type=True)

    async with handset_session() as session:
        area = None
        if prompt_for_area:
            area = await _select_area(client, session, headers, default_area)
            if area is None:
                return
        elif default_area:
            area = default_area

        last_from_location_id = None
        if require_start_location_scan:
            last_from_location_id = await _scan_start_location(client, user, session, headers)
            if last_from_location_id is None:
                return

        claim_retries = 0
        while True:
            try:
                move_task = await get_next_move_task(area, userID, client.handset_token, last_from_location_id)
            except DispatchError as exc:
                await client.alert(f"Could not fetch the next replenishment task: {exc}")
                return
            if not move_task:
                await client.alert("No move tasks found", severity="info")
                return

            try:
                # New API structure: {"data": {"task_header": {...}, "task_detail": {...}}}
                header = move_task['task_header']
                detail = move_task['task_detail']

                # The server moves stock from the allocation's live location,
                # which can differ from the location stored when the task was made.
                from_location = detail.get('effective_from_location_id') or detail['from_location_id']
                to_location = detail['to_location_id']
                item_code = detail['product_id']
                move_quantity_str = detail['planned_quantity']
                task_detail_id = detail['id']
                task_header_id = header['id']
                task_header_status = header.get('status')
                task_header_user_id = header.get('user_id')
                from_container = detail.get('effective_from_container_id') or detail.get('from_container_id')

                print(f"Processing task header: {task_header_id}, detail: {task_detail_id}, status: {task_header_status}, user: {task_header_user_id}")
                if from_container:
                    print(f"Moving from container: {from_container}")

                try:
                    remaining = Decimal(str(move_quantity_str)) - Decimal(str(detail.get('actual_quantity') or 0))
                    if remaining != remaining.to_integral_value() or remaining <= 0:
                        raise ValueError("No whole-unit quantity remains")
                    move_quantity = int(remaining)
                except (ValueError, InvalidOperation):
                    await client.alert(f"Error: Invalid quantity format: {move_quantity_str}")
                    return

            except KeyError as e:
                await client.alert(f"Error: Missing expected key in move task data: {e}")
                return

            # Resume the user's existing in-progress replenishment instead of trying to re-claim it.
            if not _is_in_progress_for_user(header, userID):
                claim_ok, claim_message = await update_task_status(
                    'IN PROGRESS',
                    task_header_id,
                    task_detail_id,
                    userID,
                    client.handset_token,
                )
                if not claim_ok:
                    # Another replenisher claimed it first: fetch the next task.
                    if _claim_was_lost(claim_message) and claim_retries < MAX_CLAIM_RETRIES:
                        claim_retries += 1
                        continue
                    await client.alert(f"Failed to claim task: {claim_message}")
                    return
            claim_retries = 0

            current_step = "from_location"
            entered_quantity = None
            under_replenishment_reason_code = None

            while current_step != "complete":
                if current_step == "from_location":
                    if require_from_location_scan:
                        location_result = await scan_location(
                            client,
                            user,
                            prompt=f"Scan From Location ({from_location})",
                            expected_location_id=from_location,
                            back_option="back",
                            session=session,
                            headers=headers,
                        )
                        if location_result["status"] == "cancel":
                            await _release_task(client, task_header_id, task_detail_id, userID)
                            return
                        last_from_location_id = from_location
                        current_step = "product_scan"
                    else:
                        response = await client.handset_input(f"Go to From Location: {from_location}", type='buttons', options=['Next', 'back'])
                        if response == 'back':
                            await _release_task(client, task_header_id, task_detail_id, userID)
                            return
                        else:
                            last_from_location_id = from_location
                            current_step = "product_scan"

                elif current_step == "product_scan":
                    if require_product_scan:
                        product_result = await scan_confirm_product(
                            client,
                            user,
                            expected_product_id=item_code,
                            prompt=f"Scan Product ({item_code})",
                            back_option="back",
                            session=session,
                            headers=headers,
                        )
                        if product_result["status"] == "cancel":
                            current_step = "from_location"
                        else:
                            current_step = "quantity_input"
                    else:
                        response = await client.handset_input(f"Take {move_quantity} of {item_code} from {from_location}", type='buttons', options=['Next', 'back'])
                        if response == 'back':
                            current_step = "from_location"
                        else:
                            current_step = "quantity_input"

                elif current_step == "quantity_input":
                    while True:
                        quantity_response = await client.handset_input(f"Replenish item {item_code} to location {to_location}, recommended quantity is {move_quantity}. Confirm quantity:", type="input", options=['back'])
                        if quantity_response == 'back':
                            current_step = "product_scan"
                            break
                        try:
                            entered_quantity = int(quantity_response)
                        except ValueError:
                            await client.alert("Invalid quantity entered. Try again.")
                            continue

                        if entered_quantity < 0:
                            await client.alert("Quantity cannot be negative. Try again.")
                            continue
                        if entered_quantity > move_quantity:
                            message = (
                                "Over-replenishment is not supported for this task. Reserve the extra stock in a separate task before moving it."
                                if allow_over_replenish else "Quantity exceeds the remaining task quantity. Try again."
                            )
                            await client.alert(message)
                            continue
                        if entered_quantity != move_quantity:
                            warning_message = "Quantity smaller than recommended. Confirm to finish this task short."
                            if await client.handset_input(warning_message, type='buttons', options=['yes', 'no']) == 'no':
                                continue

                        under_replenishment_reason_code = "UNDER_REPLEN" if entered_quantity < move_quantity else None
                        if entered_quantity < move_quantity and capture_under_replenishment_reason:
                            reason_result = await _resolve_under_replenishment_reason(
                                client,
                                session,
                                headers,
                                under_replenishment_reason_type,
                            )
                            if reason_result["status"] == "cancel":
                                continue
                            if reason_result["status"] == "error":
                                await client.alert(reason_result["message"])
                                continue
                            under_replenishment_reason_code = reason_result["reason_code"]

                        current_step = "to_location"
                        break

                elif current_step == "to_location":
                    if require_to_location_scan:
                        location_result = await scan_location(
                            client,
                            user,
                            prompt=f"Scan To Location {to_location}",
                            expected_location_id=to_location,
                            back_option="back",
                            session=session,
                            headers=headers,
                        )
                        if location_result["status"] == "cancel":
                            current_step = "quantity_input"
                        else:
                            current_step = "post_replenishment"
                    else:
                        response = await client.handset_input(f"Go to To Location: {to_location}", type='buttons', options=['Next', 'back'])
                        if response == 'back':
                            current_step = "quantity_input"
                        else:
                            current_step = "post_replenishment"

                elif current_step == "post_replenishment":
                    try:
                        complete_ok, complete_message = await update_task_status(
                            'COMPLETE',
                            task_header_id,
                            task_detail_id,
                            userID,
                            client.handset_token,
                            actual_qty=entered_quantity,
                            expected_actual_quantity=detail.get('actual_quantity') or 0,
                            reason_code=under_replenishment_reason_code,
                        )
                        if not complete_ok:
                            await client.alert(f"Failed to complete task step: {complete_message}")
                        else:
                            await client.refresh_desktop_ui()
                            message = "Replenishment finished short" if entered_quantity < move_quantity else "Replenishment successful"
                            if complete_message != "OK":
                                message += f". {complete_message}"
                            await client.alert(message, severity="info")
                        current_step = "complete"
                    except Exception as e:
                        await client.alert(f"Replenishment failed: {e}")
                        current_step = "complete"

def _claim_was_lost(message):
    text = str(message or "")
    return any(text.startswith(f"HTTP {status}") for status in CLAIM_RACE_STATUSES)


async def _release_task(client, task_header_id, task_detail_id, user_id):
    """Release the task on back-out, telling the operator if the server refused."""
    try:
        released, message = await update_task_status(
            'RELEASED', task_header_id, task_detail_id, user_id, client.handset_token,
        )
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        released, message = False, f"Network error: {exc}"
    if not released:
        await client.alert(
            f"Task {task_header_id} could not be released and is still assigned to you: {message}. "
            "Resume it or ask a supervisor to release it."
        )
    return released


async def get_next_move_task(area, user_id, handset_token=None, last_from_location_id=None):
    """Return the next task, None when the queue is empty, or raise DispatchError."""
    base_url = APP_BASE_URL
    # New Tasks API endpoint
    endpoint = '/api/tasks/next'
    params = {
        'unit': 'detail',
        'filter[user_id]': user_id,
        'filter[task_type]': 'REPLENISHMENT',
        'prefer': 'in_progress'
    }
    if area:
        params['filter[area]'] = area
    if last_from_location_id:
        params['filter[start_from_location_id]'] = last_from_location_id
    
    headers = {}
    if handset_token:
        headers['X-Handset-Token'] = handset_token
    
    try:
        async with handset_session() as session:
            async with session.get(base_url + endpoint, params=params, headers=headers) as response:
                if response.status == 200:
                    try:
                        res_json = await response.json()
                    except aiohttp.ContentTypeError:
                        content = await response.text()
                        raise DispatchError(f"Expected JSON but got: {content[:200]}")
                    return res_json.get('data')
                if response.status == 404:
                    return None
                raise DispatchError(await _read_error_response(response))
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        raise DispatchError(f"Network error: {exc}") from exc

async def post_replenishment(from_location, item_code, to_location, quantity, from_container=None, handset_token=None):
    headers = {'Content-Type': 'application/json'}
    if handset_token:
        headers['X-Handset-Token'] = handset_token
    
    async with handset_session() as session:
        payload = {
            "from_location_id": from_location,
            "item_code": item_code,
            "to_location_id": to_location,
            "quantity_to_move": quantity
        }
        if from_container:
            payload["from_container"] = from_container
            
        async with post_stock(session, f"{API_BASE_URL}/move/move-loose", json=payload, headers=headers) as response:
            if response.status == 200:
                return "Replenishment successful"
            else:
                content = await response.json()
                return f"Error: {content.get('message', 'Unknown error')}"

async def update_task_status(status, task_header_id, task_detail_id, user_id, handset_token=None, actual_qty=0, reason_code=None, expected_actual_quantity=0):
    headers = {'Content-Type': 'application/json'}
    if handset_token:
        headers['X-Handset-Token'] = handset_token
    
    async with handset_session() as session:
        if status == 'IN PROGRESS':
            endpoint = f"{API_BASE_URL}/tasks/claim"
            payload = {
                "task_ids": [task_header_id],
                "user_id": user_id,
                "set_status": "IN_PROGRESS"
            }
            method = "POST"
        elif status == 'RELEASED':
            endpoint = f"{API_BASE_URL}/tasks/release"
            payload = {
                "task_ids": [task_header_id],
                "status": "RELEASED",
                "clear": ["user_id"]
            }
            method = "POST"
        elif status == 'COMPLETE':
            endpoint = f"{API_BASE_URL}/task-details/{task_detail_id}/complete"
            payload = {
                "user_id": user_id,
                "actual_qty": actual_qty,
                "expected_actual_quantity": str(expected_actual_quantity),
            }
            if reason_code:
                payload["reason_code"] = reason_code
            method = "POST"
        else:
            print(f"Unsupported status update: {status}")
            return False, f"Unsupported status update: {status}"

        if method == "POST":
            async with session.post(endpoint, json=payload, headers=headers) as response:
                if response.status == 200:
                    if status == "COMPLETE":
                        try:
                            data = (await response.json()).get("data") or {}
                        except (aiohttp.ContentTypeError, ValueError, AttributeError):
                            data = {}
                        held = int(data.get("short_held_quantity") or 0)
                        if held:
                            return True, f"The source location is held until it is counted ({held} unit(s) held)."
                    return True, "OK"
                return False, await _read_error_response(response)
        elif method == "PUT":
            async with session.put(endpoint, json=payload, headers=headers) as response:
                if response.status == 200:
                    return True, "OK"
                return False, await _read_error_response(response)
        
        return False, "Unsupported request method"


async def _read_error_response(response):
    try:
        content = await response.json()
    except aiohttp.ContentTypeError:
        content = await response.text()
        return f"HTTP {response.status}: {content}"

    if isinstance(content, dict):
        message = content.get('message')
        errors = content.get('errors')
        if errors:
            return f"HTTP {response.status}: {message or 'Request failed'} ({errors})"
        if message:
            return f"HTTP {response.status}: {message}"
    return f"HTTP {response.status}: {content}"
