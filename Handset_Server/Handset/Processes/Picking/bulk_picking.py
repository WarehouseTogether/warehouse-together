import json
from decimal import Decimal

import aiohttp
from Handset_Server.diagnostic_http import handset_session

from Handset.Common.Flows._api import build_headers, extract_data, response_error, response_failure
from Handset.Common.Flows.scan_product import run as scan_product
from Handset.Common.Flows import scan_serials
from runtime_config import API_BASE_URL


__version__ = "1.0.0"
__description__ = "Bulk pick grouped same-stock work to a staging location"
__name__ = "Bulk Picking"
__default_handset_path__ = "5. Picking/Bulk Picking"


TERMINAL_DETAIL_STATUSES = {"COMPLETE", "CANCELLED", "SHORT"}


def _get_user_value(user, key, default=None):
    if isinstance(user, dict):
        return user.get(key, default)
    return getattr(user, key, default)


def _extract_items(payload):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        data = payload.get("data")
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return data["items"]
        if isinstance(data, list):
            return data
        if isinstance(payload.get("items"), list):
            return payload["items"]
    return []


def _parse_csv(value):
    return [item.strip().upper() for item in str(value or "").split(",") if item.strip()]


def _same_user(left, right):
    if left is None or right is None:
        return False
    return str(left).strip() == str(right).strip()


def _format_qty(value):
    qty = Decimal(str(value or 0))
    if qty == qty.to_integral_value():
        return str(int(qty))
    return format(qty.normalize(), "f").rstrip("0").rstrip(".")


def _remaining_qty(detail):
    return Decimal(str(detail.get("planned_quantity") or 0)) - Decimal(str(detail.get("actual_quantity") or 0))


def _is_open_detail(detail):
    status = str(detail.get("status") or "").strip().upper().replace(" ", "_")
    return status not in TERMINAL_DETAIL_STATUSES and _remaining_qty(detail) > 0


def _source_location(detail):
    return detail.get("effective_from_location_id") or detail.get("from_location_id")


def _source_container(detail):
    return detail.get("effective_from_container_id") or detail.get("from_container_id")


def _destination_container(task, detail):
    return detail.get("to_container_id") or task.get("container_id")


def _stable_attributes_key(value):
    if not isinstance(value, dict):
        return ""
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _group_key(task, detail, destination_location_id):
    return (
        detail.get("product_id"),
        _source_location(detail),
        _source_container(detail),
        detail.get("source_owner_id"),
        detail.get("source_lot_id"),
        detail.get("source_lot_code"),
        detail.get("source_expiry_date"),
        _stable_attributes_key(detail.get("source_attributes")),
        destination_location_id,
        _destination_container(task, detail),
    )


def _sort_details(details):
    return sorted(
        details,
        key=lambda detail: (
            int(detail.get("sequence") or 0),
            int(detail.get("id") or 0),
        ),
    )


def _build_group(task, details, anchor, destination_location_id):
    key = _group_key(task, anchor, destination_location_id)
    return [
        detail
        for detail in _sort_details(details)
        if _is_open_detail(detail) and _group_key(task, detail, destination_location_id) == key
    ]



async def _request_json(session, method, url, *, headers, **kwargs):
    async with session.request(method, url, headers=headers, **kwargs) as resp:
        if 200 <= resp.status < 300:
            if resp.status == 204:
                return {}
            payload = await resp.json()
            return extract_data(payload)
        # ApiError is a RuntimeError, as before, and keeps the body for serial rejections.
        raise await response_failure(resp)


async def _fetch_equipment(session, headers, equipment_id):
    async with session.get(
        f"{API_BASE_URL}/equipment/{equipment_id}",
        headers=headers,
    ) as resp:
        if resp.status == 200:
            payload = await resp.json()
            return extract_data(payload)
        if resp.status == 404:
            raise RuntimeError("Equipment not found")
        if resp.status == 409:
            raise RuntimeError("Equipment is already in use by another user")
        raise RuntimeError(await response_error(resp))


async def _fetch_current_equipment(session, headers, user_id, valid_equipment_types):
    payload = await _request_json(
        session,
        "GET",
        f"{API_BASE_URL}/equipment",
        headers=headers,
        params={
            "filter[current_user_id]": user_id,
            "filter[active]": "true",
            "page[size]": "50",
            "sort": "id",
        },
    )
    equipment_list = _extract_items({"data": payload})
    for equipment in equipment_list:
        equipment_type = str(equipment.get("equipment_type_id") or "").upper()
        if not valid_equipment_types or equipment_type in valid_equipment_types:
            return equipment
    return None


async def _fetch_tasks(session, headers, params):
    payload = await _request_json(session, "GET", f"{API_BASE_URL}/tasks", headers=headers, params=params)
    return _extract_items({"data": payload})


async def _fetch_task_details(session, headers, task_id):
    payload = await _request_json(
        session,
        "GET",
        f"{API_BASE_URL}/task-details",
        headers=headers,
        params={
            "filter[task_header_id]": task_id,
            "page[size]": "500",
            "sort": "sequence",
        },
    )
    return _extract_items({"data": payload})


async def _fetch_product(session, headers, product_id):
    try:
        product = await _request_json(session, "GET", f"{API_BASE_URL}/products/{product_id}", headers=headers)
        return product if isinstance(product, dict) else {}
    except Exception:
        return {}


async def _fetch_product_description(session, headers, product_id):
    return (await _fetch_product(session, headers, product_id)).get("description") or product_id


async def _claim_equipment(session, headers, equipment_id, user_id, equipment=None):
    if equipment is None:
        equipment = await _fetch_equipment(session, headers, equipment_id)
    current_user_id = equipment.get("current_user_id")
    if _same_user(current_user_id, user_id):
        return equipment
    if current_user_id is not None:
        raise RuntimeError("Equipment is already in use by another user")
    await _request_json(
        session,
        "POST",
        f"{API_BASE_URL}/equipment/{equipment_id}/log-on",
        headers=headers,
        json={"user_id": user_id},
    )
    return equipment


async def _logoff_equipment(session, headers, equipment_id, user_id):
    if not equipment_id:
        return
    await _request_json(
        session,
        "POST",
        f"{API_BASE_URL}/equipment/{equipment_id}/log-off",
        headers=headers,
        json={"user_id": user_id},
    )


async def _cleanup_equipment(session, headers, equipment_id, user_id):
    """Best-effort equipment cleanup for every process exit path."""
    if not equipment_id:
        return False
    try:
        await _logoff_equipment(session, headers, equipment_id, user_id)
        return True
    except Exception:
        return False


async def _cleanup_process(
    session,
    headers,
    *,
    task,
    process_succeeded,
    task_status_on_exit,
    clear_assignment_on_exit,
    equipment_id,
    user_id,
):
    """Release unfinished work and equipment without hiding the main outcome."""
    if task and not process_succeeded:
        try:
            await _release_task(session, headers, task, task_status_on_exit, clear_assignment_on_exit)
        except Exception:
            pass
    return await _cleanup_equipment(session, headers, equipment_id, user_id)


async def _claim_task(session, headers, task, user_id, equipment_id, status_when_claimed):
    status = str(task.get("status") or "").strip().upper().replace(" ", "_")
    if status in {"IN_PROGRESS", "IN PROGRESS", "COMPLETE"}:
        return task
    await _request_json(
        session,
        "POST",
        f"{API_BASE_URL}/tasks/claim",
        headers=headers,
        json={
            "task_ids": [task["id"]],
            "user_id": user_id,
            "equipment_id": equipment_id,
            "set_status": status_when_claimed,
        },
    )
    task["status"] = status_when_claimed
    task["user_id"] = user_id
    task["equipment_id"] = equipment_id
    return task


async def _release_task(session, headers, task, status_on_exit, clear_assignment_on_exit):
    clear = ["user_id"] if clear_assignment_on_exit else []
    await _request_json(
        session,
        "POST",
        f"{API_BASE_URL}/tasks/release",
        headers=headers,
        json={
            "task_ids": [task["id"]],
            "status": status_on_exit,
            "clear": clear,
            "reason": "Bulk picking exited by user",
            "force": True,
        },
    )


async def _find_task(
    session,
    headers,
    *,
    work_selection_mode,
    task_type_filter,
    task_subtype_filter,
    task_status_to_pick,
    user_id,
    equipment_id,
    client,
):
    task_type_param = task_type_filter
    task_subtype_param = task_subtype_filter

    resume_params = {
        "filter[task_type]": task_type_param,
        "filter[task_subtype]": task_subtype_param,
        "filter[status]": ["IN_PROGRESS", "IN PROGRESS", "ASSIGNED", "RELEASED"],
        "sort": "-priority,creation_date",
        "page[size]": "1",
    }
    if equipment_id:
        resume_params["filter[equipment_id]"] = equipment_id
    else:
        resume_params["filter[user_id]"] = user_id

    resume_tasks = await _fetch_tasks(session, headers, resume_params)
    if resume_tasks:
        return resume_tasks[0]
    if equipment_id:
        equipment = await _fetch_equipment(session, headers, equipment_id)
        inventory_payload = await _request_json(
            session, "GET", f"{API_BASE_URL}/inventory", headers=headers,
            params={"filter[location_id]": equipment.get("location_id"), "page[size]": "500"},
        )
        containers_on_equipment = {
            row.get("container_id") for row in _extract_items({"data": inventory_payload})
            if Decimal(str(row.get("quantity") or 0)) > 0
        }
        if containers_on_equipment:
            pending_tasks = await _fetch_tasks(session, headers, {
                **resume_params, "filter[status]": "COMPLETE", "page[size]": "500", "sort": "-creation_date",
            })
            for pending_task in pending_tasks:
                if pending_task.get("container_id") in containers_on_equipment:
                    return pending_task

    mode = str(work_selection_mode or "AUTO_NEXT").strip().upper()
    params = {
        "filter[task_type]": task_type_param,
        "filter[task_subtype]": task_subtype_param,
        "filter[status]": task_status_to_pick,
        "sort": "-priority,creation_date",
        "page[size]": "1",
    }

    if mode == "SCAN_TASK_REFERENCE":
        reference = await client.handset_input("Scan Bulk Pick Task Reference", type="input", options=["back"])
        if str(reference).strip().lower() == "back":
            return None
        params["filter[reference]"] = str(reference).strip()
    elif mode == "SCAN_CONTAINER":
        container_id = await client.handset_input("Scan Bulk Pick Container", type="input", options=["back"])
        if str(container_id).strip().lower() == "back":
            return None
        params["filter[container_id]"] = str(container_id).strip()
    elif mode == "SCAN_WAVE":
        wave_id = await client.handset_input("Scan or Enter Wave ID", type="input", options=["back"])
        if str(wave_id).strip().lower() == "back":
            return None
        params["filter[wave_id]"] = str(wave_id).strip()

    tasks = await _fetch_tasks(session, headers, params)
    return tasks[0] if tasks else None


async def _complete_group(
    session,
    headers,
    *,
    group,
    user_id,
    quantity,
    source_location_id,
    scanned_product_id,
    destination_location_id,
    destination_container_id,
    reason_code,
    generate_cycle_count_on_shortage,
    accept_short_as_fulfilment,
    picked_container_id=None,
    picked_serials=None,
    allow_inventory_swap=False,
):
    payload = {
        "task_detail_ids": [int(detail["id"]) for detail in group],
        "user_id": int(user_id),
        "actual_qty": str(quantity),
        "from_location_id": source_location_id,
        "to_location_id": destination_location_id,
        "generate_cycle_count_on_shortage": generate_cycle_count_on_shortage,
        "accept_short_as_fulfilment": accept_short_as_fulfilment,
    }
    if scanned_product_id:
        payload["scanned_product_id"] = scanned_product_id
    if destination_container_id:
        payload["to_container_id"] = destination_container_id
    if reason_code:
        payload["reason_code"] = reason_code
    if picked_serials:
        # One serial per unit across the group. Swaps onto unallocated serials
        # need no setting; exchanging with another order's serial follows it.
        payload["picked_serials"] = list(picked_serials)
        payload["allow_inventory_swap"] = bool(allow_inventory_swap)
    if picked_container_id:
        payload["picked_container_id"] = picked_container_id
        payload["allow_inventory_swap"] = True

    return await _request_json(
        session,
        "POST",
        f"{API_BASE_URL}/task-details/complete-batch",
        headers=headers,
        json=payload,
    )


async def _move_container_to_staging(session, headers, container_id, staging_location_id):
    await _request_json(
        session,
        "POST",
        f"{API_BASE_URL}/containers/movements",
        headers=headers,
        json={
            "container_ids": [container_id],
            "to_location_id": staging_location_id,
            "mode": "atomic",
            "allocation_policy": "allow_all_stock_moves",
        },
    )


async def start(client, user, config, **kwargs):
    headers = build_headers(client)
    user_id = _get_user_value(user, "id")
    if not user_id:
        await client.title(__name__)
        await client.alert("User ID not found")
        return {"status": "error", "outputs": {}, "message": "User ID not found"}
    title = str(await config.get(
        "screen_title",
        default=__name__,
        type="String",
        description="Name shown to the picker, for an install that picks another kind of task, such as Store Picking.",
        category="Control",
        sort_order=5,
    ) or __name__).strip()
    await client.title(title)

    task_type_filter = _parse_csv(await config.get(
        "task_type_filter",
        default="PICK",
        type="String",
        description="Comma-separated task header types eligible for this bulk picking process.",
        category="Control",
        sort_order=10,
    ))
    task_subtype_filter = _parse_csv(await config.get(
        "task_subtype_filter",
        default="BULK_PICK",
        type="String",
        description="Comma-separated task subtypes eligible for this bulk picking process.",
        category="Control",
        sort_order=20,
    ))
    task_status_to_pick = await config.get(
        "task_status_to_pick",
        default="RELEASED",
        type="String",
        description="Task header status used when finding new bulk picking work.",
        category="Control",
        sort_order=30,
    )
    task_status_when_claimed = await config.get(
        "task_status_when_claimed",
        default="IN_PROGRESS",
        type="String",
        description="Task header status to set after the picker claims the bulk pick task.",
        category="Control",
        sort_order=40,
    )
    task_status_on_exit = await config.get(
        "task_status_on_exit",
        default="RELEASED",
        type="String",
        description="Task header status to set if the picker exits before completion.",
        category="Control",
        sort_order=50,
    )
    clear_assignment_on_exit = await config.get(
        "clear_assignment_on_exit",
        default=True,
        type="Boolean",
        description="Clear user and equipment assignment when a picker exits before completion.",
        category="Control",
        sort_order=60,
    )
    work_selection_mode = await config.get(
        "work_selection_mode",
        default="AUTO_NEXT",
        type="String",
        description="How the process selects bulk picking work.",
        options=["AUTO_NEXT", "SCAN_TASK_REFERENCE", "SCAN_CONTAINER", "SCAN_WAVE"],
        category="Process",
        sort_order=100,
    )
    valid_equipment_types = _parse_csv(await config.get(
        "valid_equipment_types",
        default="TROLLEY,CAGE",
        type="String",
        description="Comma-separated equipment type IDs allowed for bulk picking.",
        category="Process",
        sort_order=110,
    ))
    require_equipment_scan = await config.get(
        "require_equipment_scan",
        default=True,
        type="Boolean",
        description="Require the picker to scan equipment before starting work.",
        category="Process",
        sort_order=120,
    )
    enable_scan_location = await config.get(
        "enable_scan_location",
        default=True,
        type="Boolean",
        description="Require scanning the source location before picking a grouped line.",
        category="Process",
        sort_order=130,
    )
    enable_scan_product = await config.get(
        "enable_scan_product",
        default=True,
        type="Boolean",
        description="Require scanning the product before entering grouped pick quantity.",
        category="Process",
        sort_order=140,
    )
    confirm_destination_container_each_group = await config.get(
        "confirm_destination_container_each_group",
        default=True,
        type="Boolean",
        description="Require scanning the destination bulk container for each grouped pick.",
        category="Process",
        sort_order=150,
    )
    prevent_overpick = await config.get(
        "prevent_overpick",
        default=True,
        type="Boolean",
        description="Reject quantities greater than the grouped remaining quantity.",
        category="Process",
        sort_order=160,
    )
    allow_short_pick = await config.get(
        "allow_short_pick",
        default=True,
        type="Boolean",
        description="Allow the picker to enter less than the grouped remaining quantity.",
        category="Process",
        sort_order=170,
    )
    require_short_reason = await config.get(
        "require_short_reason",
        default=True,
        type="Boolean",
        description="Require a reason selection when a grouped pick is short.",
        category="Process",
        sort_order=180,
    )
    short_pick_reasons = await config.get(
        "short_pick_reasons",
        default="Damaged Item,Not Enough,Location Empty",
        type="String",
        description="Comma-separated short pick reasons shown to the picker.",
        category="Process",
        sort_order=190,
    )
    generate_cycle_count_on_shortage = await config.get(
        "generate_cycle_count_on_shortage",
        default=False,
        type="Boolean",
        description="Create or reuse a location count task when a grouped pick is short.",
        category="Process",
        sort_order=200,
    )
    accept_short_as_fulfilment = await config.get(
        "accept_short_as_fulfilment",
        default=False,
        type="Boolean",
        description="Reduce orderline fulfilment targets for accepted grouped-pick shortages instead of requeueing them.",
        category="Process",
        sort_order=205,
    )
    staging_location_id = str(await config.get(
        "staging_location_id",
        default="",
        type="String",
        description="Required staging location where completed bulk containers are dropped.",
        category="Staging",
        sort_order=210,
    ) or "").strip()
    require_staging_location_scan = await config.get(
        "require_staging_location_scan",
        default=True,
        type="Boolean",
        description="Require scanning the configured staging location before finishing.",
        category="Staging",
        sort_order=220,
    )
    allow_inventory_swap = await config.get(
        "allow_inventory_swap",
        default=False,
        type="Boolean",
        description="Ask for the LP actually picked and allow an equivalent LP in the same location instead of the allocated one, including one allocated to another order's unstarted pick.",
        category="Process",
        sort_order=225,
    )
    refresh_desktop_ui_after_each_group = await config.get(
        "refresh_desktop_ui_after_each_group",
        default=True,
        type="Boolean",
        description="Refresh the desktop UI after each grouped pick completion.",
        category="Process",
        sort_order=230,
    )

    if not staging_location_id:
        await client.alert(f"staging_location_id is required for {title}")
        return {"status": "error", "outputs": {}, "message": "Missing staging_location_id setting"}

    task = None
    equipment_id = None
    equipment_location_id = None
    process_succeeded = False

    async with handset_session() as session:
        try:
            stage = "find_task"
            if require_equipment_scan:
                current_equipment = await _fetch_current_equipment(session, headers, user_id, valid_equipment_types)
                if current_equipment:
                    equipment_id = current_equipment.get("id")
                    equipment_location_id = current_equipment.get("location_id")
                else:
                    stage = "scan_equipment"

            while True:
                if stage == "scan_equipment":
                    # Kept from the original: after Back, cleanup logs off equipment named by the answer.
                    equipment_id = await client.handset_input("Scan Picking Equipment", type="input", options=["back"])
                    if str(equipment_id).strip().lower() == "back":
                        return {"status": "cancel", "outputs": {}}
                    equipment_id = str(equipment_id).strip()
                    try:
                        equipment = await _fetch_equipment(session, headers, equipment_id)
                        equipment_type = str(equipment.get("equipment_type_id") or "").upper()
                        if valid_equipment_types and equipment_type not in valid_equipment_types:
                            await client.alert(f"Invalid equipment type. Allowed: {', '.join(valid_equipment_types)}")
                            continue
                        await _claim_equipment(session, headers, equipment_id, user_id, equipment=equipment)
                        equipment_location_id = equipment.get("location_id")
                        await client.refresh_desktop_ui()
                        stage = "find_task"
                    except RuntimeError as exc:
                        await client.alert(str(exc)[:120])
                    except Exception as exc:
                        await client.alert(f"Unable to use equipment: {str(exc)[:120]}")

                elif stage == "find_task":
                    task = await _find_task(
                        session,
                        headers,
                        work_selection_mode=work_selection_mode,
                        task_type_filter=task_type_filter,
                        task_subtype_filter=task_subtype_filter,
                        task_status_to_pick=task_status_to_pick,
                        user_id=user_id,
                        equipment_id=equipment_id,
                        client=client,
                    )
                    if not task:
                        await client.alert(f"No {title.lower()} work found", severity="info")
                        return {"status": "cancel", "outputs": {}}
                    task = await _claim_task(session, headers, task, user_id, equipment_id, task_status_when_claimed)
                    await client.refresh_desktop_ui()
                    confirmed_location_id = None
                    stage = "next_group"

                # Every way back to the work reloads it, so each group is picked from fresh task details.
                elif stage == "next_group":
                    details = await _fetch_task_details(session, headers, task["id"])
                    open_details = _sort_details([detail for detail in details if _is_open_detail(detail)])
                    if not open_details:
                        stage = "drop_off"
                        continue

                    same_location_open = [
                        detail
                        for detail in open_details
                        if confirmed_location_id and str(_source_location(detail)) == str(confirmed_location_id)
                    ]
                    anchor = same_location_open[0] if same_location_open else open_details[0]
                    source_location_id = _source_location(anchor)
                    destination_location_id = equipment_location_id or anchor.get("to_location_id")
                    destination_container_id = _destination_container(task, anchor)
                    if not destination_location_id:
                        await client.alert("No destination location found for picked work")
                        return {"status": "error", "outputs": {}, "message": "Missing destination location"}

                    group = _build_group(task, open_details, anchor, destination_location_id)
                    total_qty = sum((_remaining_qty(detail) for detail in group), Decimal("0"))
                    product_id = anchor.get("product_id")
                    product = await _fetch_product(session, headers, product_id)
                    description = product.get("description") or product_id
                    if not confirmed_location_id or str(confirmed_location_id) != str(source_location_id):
                        stage = "confirm_location"
                    else:
                        stage = "scan_picked_lp"

                elif stage == "confirm_location":
                    orders_text = f"{len(group)} order lines" if len(group) != 1 else "1 order line"
                    trace_bits = []
                    if anchor.get("source_lot_code"):
                        trace_bits.append(f"Lot {anchor.get('source_lot_code')}")
                    if anchor.get("source_expiry_date"):
                        trace_bits.append(f"Exp {anchor.get('source_expiry_date')}")
                    trace_text = f"\n{' / '.join(trace_bits)}" if trace_bits else ""
                    location_prompt = (
                        f"Scan Location {source_location_id}\n"
                        f"{description}\n"
                        f"Qty {_format_qty(total_qty)} | {orders_text}{trace_text}\n"
                        f"To {destination_container_id or 'bulk container'}"
                    )
                    if enable_scan_location:
                        scanned_location = await client.handset_input(location_prompt, type="input", options=["back"])
                        if str(scanned_location).strip().lower() == "back":
                            stage = "confirm_exit"
                            continue
                        if str(scanned_location).strip().upper() != str(source_location_id).upper():
                            await client.alert(f"Wrong location. Expected {source_location_id}")
                            stage = "next_group"
                            continue
                    else:
                        response = await client.handset_input(location_prompt, type="buttons", options=["back", "Next"])
                        if str(response).strip().lower() == "back":
                            await _release_task(session, headers, task, task_status_on_exit, clear_assignment_on_exit)
                            return {"status": "cancel", "outputs": {}}
                    confirmed_location_id = source_location_id
                    stage = "scan_picked_lp"

                elif stage == "confirm_exit":
                    confirm = await client.handset_input(f"Exit {title.lower()}?", type="buttons", options=["No", "Yes"])
                    if confirm == "Yes":
                        await _release_task(session, headers, task, task_status_on_exit, clear_assignment_on_exit)
                        return {"status": "cancel", "outputs": {}}
                    else:
                        stage = "next_group"

                elif stage == "scan_picked_lp":
                    picked_container_id = None
                    allocated_container_id = _source_container(anchor)
                    if allow_inventory_swap and allocated_container_id:
                        scanned_lp = await client.handset_input(
                            f"Scan LP picked\nAllocated LP {allocated_container_id}",
                            type="input",
                            options=["back"],
                        )
                        if str(scanned_lp).strip().lower() == "back":
                            confirmed_location_id = None
                            stage = "next_group"
                            continue
                        scanned_lp = str(scanned_lp).strip()
                        if scanned_lp and scanned_lp.upper() != str(allocated_container_id).upper():
                            picked_container_id = scanned_lp
                    stage = "scan_product"

                elif stage == "scan_product":
                    scanned_product_id = None
                    if enable_scan_product:
                        product_result = await scan_product(
                            client,
                            user,
                            prompt=f"Scan Product\n{description}\nQty {_format_qty(total_qty)}",
                            session=session,
                            headers=headers,
                        )
                        if product_result.get("status") != "ok":
                            confirmed_location_id = None
                            stage = "next_group"
                            continue
                        scanned_product_id = product_result["outputs"]["product_id"]
                    stage = "enter_quantity"

                elif stage == "enter_quantity":
                    entered_qty = await client.handset_input(
                        f"Pick {_format_qty(total_qty)} of\n{description}\nTo {destination_container_id}",
                        type="input",
                        options=["back"],
                    )
                    if str(entered_qty).strip().lower() == "back":
                        stage = "next_group"
                        continue
                    try:
                        picked_qty = Decimal(str(entered_qty).strip())
                    except Exception:
                        await client.alert("Invalid quantity")
                        continue
                    if picked_qty < 0:
                        await client.alert("Quantity cannot be negative")
                        continue
                    if picked_qty != picked_qty.to_integral_value():
                        await client.alert("Quantity must be a whole number")
                        continue
                    if prevent_overpick and picked_qty > total_qty:
                        await client.alert("Cannot overpick this group")
                        continue
                    if picked_qty < total_qty and not allow_short_pick:
                        await client.alert("Short picking is not allowed")
                        continue
                    reason_code = None
                    if picked_qty >= total_qty:
                        stage = "scan_destination"
                    elif require_short_reason:
                        stage = "short_reason"
                    else:
                        reason_code = "SHORT_PICK"
                        stage = "scan_destination"

                elif stage == "short_reason":
                    reason = await client.handset_input(
                        "Select short pick reason",
                        type="buttons",
                        options=["back"] + [reason.strip() for reason in str(short_pick_reasons).split(",") if reason.strip()],
                    )
                    if str(reason).strip().lower() == "back":
                        stage = "next_group"
                    else:
                        reason_code = f"SHORT: {reason}"
                        stage = "scan_destination"

                elif stage == "scan_destination":
                    if confirm_destination_container_each_group and destination_container_id:
                        scanned_container = await client.handset_input(
                            f"Scan Destination Container\n{destination_container_id}",
                            type="input",
                            options=["back"],
                        )
                        if str(scanned_container).strip().lower() == "back":
                            stage = "next_group"
                            continue
                        if str(scanned_container).strip().upper() != str(destination_container_id).upper():
                            await client.alert("Wrong destination container")
                            stage = "next_group"
                            continue
                    stage = "scan_serials"

                elif stage == "scan_serials":
                    picked_serials = None
                    if scan_serials.capture_mode(product) == "FULL" and picked_qty > 0:
                        serial_result = await scan_serials.run(
                            client,
                            user,
                            quantity=int(picked_qty),
                            product_id=product_id,
                            description=description,
                            action="picked",
                        )
                        if serial_result["status"] != "ok":
                            stage = "next_group"
                            continue
                        picked_serials = serial_result["outputs"]["serial_numbers"]
                    stage = "complete_pick"

                elif stage == "complete_pick":
                    while True:
                        try:
                            completed = await _complete_group(
                                session,
                                headers,
                                group=group,
                                user_id=user_id,
                                quantity=picked_qty,
                                source_location_id=source_location_id,
                                scanned_product_id=scanned_product_id,
                                destination_location_id=destination_location_id,
                                destination_container_id=destination_container_id,
                                reason_code=reason_code,
                                generate_cycle_count_on_shortage=generate_cycle_count_on_shortage,
                                accept_short_as_fulfilment=accept_short_as_fulfilment,
                                picked_container_id=picked_container_id,
                                picked_serials=picked_serials,
                                allow_inventory_swap=allow_inventory_swap,
                            )
                            held = int((completed or {}).get("short_held_quantity") or 0)
                            if held:
                                await client.alert(
                                    f"Location {source_location_id} is held until it is counted ({held} unit(s) held).",
                                    severity="info",
                                )
                            if refresh_desktop_ui_after_each_group:
                                await client.refresh_desktop_ui()
                            break
                        except Exception as exc:
                            if picked_serials:
                                resolved = await scan_serials.resolve_serial_error(
                                    client,
                                    exc,
                                    [{"product_id": product_id, "description": description, "serial_numbers": picked_serials}],
                                    session=session,
                                    headers=headers,
                                )
                                if resolved["status"] == "ok":
                                    # Resubmit the same group with the rescanned serials.
                                    picked_serials = resolved["serial_numbers"][0]
                                    continue
                                if resolved["status"] == "reenter":
                                    serial_result = await scan_serials.run(
                                        client,
                                        user,
                                        quantity=int(picked_qty),
                                        product_id=product_id,
                                        description=description,
                                        action="picked",
                                    )
                                    if serial_result["status"] == "ok":
                                        picked_serials = serial_result["outputs"]["serial_numbers"]
                                        continue
                                    confirmed_location_id = None
                                    break
                                if resolved["status"] == "cancel":
                                    confirmed_location_id = None
                                    break
                            await client.alert(f"Pick changed. Refreshing work.\n{str(exc)[:120]}")
                            confirmed_location_id = None
                            break
                    stage = "next_group"

                elif stage == "drop_off":
                    bulk_container_id = task.get("container_id")
                    if not bulk_container_id:
                        await client.alert("Picking complete, but no bulk container was found for staging")
                        return {"status": "error", "outputs": {}, "message": "Task has no container_id"}
                    completed_details = await _fetch_task_details(session, headers, task["id"])
                    has_picked_stock = any(Decimal(str(row.get("actual_quantity") or 0)) > 0 for row in completed_details)
                    staging_scanned_wrong = False
                    if require_staging_location_scan and has_picked_stock:
                        stage = "scan_staging"
                    elif has_picked_stock:
                        stage = "confirm_drop"
                    else:
                        stage = "finish"

                elif stage == "scan_staging":
                    scanned_stage = await client.handset_input(
                        f"Drop {bulk_container_id} at staging\nScan {staging_location_id}",
                        type="input",
                        options=["back"],
                    )
                    if str(scanned_stage).strip().lower() == "back":
                        # Kept from the original: the warning is only shown before any wrong scan.
                        if not staging_scanned_wrong:
                            await client.alert("Staging drop-off is required to finish")
                        return {"status": "cancel", "outputs": {}}
                    if str(scanned_stage).strip().upper() != staging_location_id.upper():
                        await client.alert(f"Wrong staging location. Expected {staging_location_id}")
                        staging_scanned_wrong = True
                    else:
                        stage = "finish"

                elif stage == "confirm_drop":
                    await client.handset_input(
                        f"Drop {bulk_container_id} at staging {staging_location_id}",
                        type="buttons",
                        options=["Next"],
                    )
                    stage = "finish"

                elif stage == "finish":
                    if has_picked_stock:
                        await _move_container_to_staging(session, headers, bulk_container_id, staging_location_id)
                    process_succeeded = True
                    await client.refresh_desktop_ui()
                    await client.alert(f"{title} Complete", severity="info")
                    return {"status": "ok", "outputs": {"task_id": task.get("id"), "container_id": bulk_container_id}}
        except Exception as exc:
            await client.alert(f"{title.capitalize()} error: {str(exc)[:160]}")
            return {"status": "error", "outputs": {}, "message": str(exc)}
        finally:
            equipment_cleaned = await _cleanup_process(
                session,
                headers,
                task=task,
                process_succeeded=process_succeeded,
                task_status_on_exit=task_status_on_exit,
                clear_assignment_on_exit=clear_assignment_on_exit,
                equipment_id=equipment_id,
                user_id=user_id,
            )
            if equipment_cleaned:
                try:
                    await client.refresh_desktop_ui()
                except Exception:
                    pass
