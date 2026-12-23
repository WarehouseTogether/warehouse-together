import aiohttp
from Handset_Server.diagnostic_http import handset_session
from decimal import Decimal
from SettingsManager import SettingsManager
from Handset.Processes.Picking.trolley_scan_and_link_containers import call as call_trolley_scan_and_link_containers
from runtime_config import API_BASE_URL
from Handset.Common.Flows import scan_serials
from Handset.Common.Flows._api import response_failure


def _api_message(text):
    """The ``message`` of a JSON error body, or ``None``."""
    import json

    try:
        payload = json.loads(text or "")
    except ValueError:
        return None
    message = payload.get("message") if isinstance(payload, dict) else None
    return str(message)[:160] if message else None

def extract_items(payload):
    """Extract list items from various API response shapes."""
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        data = payload.get("data") or {}
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return data["items"]
        if isinstance(payload.get("items"), list):
            return payload["items"]
        if isinstance(data, list):
            return data
    return []

def get_user_value(user, key, default=None):
    """Safely extract user attributes from dict-like user object."""
    if isinstance(user, dict):
        return user.get(key, default)
    return getattr(user, key, default)

def format_quantity(value):
    """Format quantities for display without scientific notation."""
    try:
        qty = Decimal(str(value))
    except Exception:
        return str(value)
    if qty == qty.to_integral_value():
        return str(int(qty))
    return format(qty.normalize(), "f").rstrip("0").rstrip(".")


def source_container(detail):
    """The LP the allocation currently points at, if the pick is from one."""
    return (detail or {}).get("effective_from_container_id") or (detail or {}).get("from_container_id")


def pick_location(detail):
    """The location the server will deduct from: the allocation's live location."""
    detail = detail or {}
    return detail.get("effective_from_location_id") or detail.get("from_location_id")


def task_has_picks(task):
    """True once any stock for this task has gone into its tote."""
    return any(
        Decimal(str(row.get("actual_quantity") or 0)) > 0
        for row in (task or {}).get("details") or []
    )


def next_trolley_pick(tasks):
    """The next open pick across every tote on the trolley, in walk order."""
    open_picks = [
        (detail, task)
        for task in tasks or []
        for detail in task.get("details") or []
        if detail.get("status") not in ("COMPLETE", "CANCELLED", "SHORT")
    ]
    if not open_picks:
        return None, None
    # Walk sequence of the live source location sets the physical route; ties
    # keep the trolley's tote order, then the detail's own sequence.
    task_rank = {id(task): index for index, task in enumerate(tasks)}
    return min(
        open_picks,
        key=lambda pair: (_detail_walk_sort_key(pair[0])[:2], task_rank[id(pair[1])], _detail_walk_sort_key(pair[0])[2:]),
    )


async def scan_matches_product(session, headers, scanned, product_id):
    """Accept the SKU itself or any active barcode that resolves to it."""
    scanned = str(scanned or "").strip()
    product_id = str(product_id or "")
    if not scanned:
        return False
    if scanned.upper() == product_id.upper():
        return True
    async with session.get(
        f"{API_BASE_URL}/products",
        params={"filter[code]": scanned},
        headers=headers,
    ) as resp:
        if resp.status != 200:
            return False
        products = extract_items(await resp.json())
    return any(str(product.get("id") or "").upper() == product_id.upper() for product in products)


def remaining_quantity(detail):
    return max(Decimal("0"), Decimal(str(detail.get("planned_quantity") or 0))
               - Decimal(str(detail.get("actual_quantity") or 0)))


def _detail_walk_sort_key(detail):
    """Order executable PICK work by location walk order, not insertion order."""
    sort_sequence = detail.get("effective_from_sort_sequence")
    return (
        sort_sequence is None,
        int(sort_sequence or 0),
        int(detail.get("sequence") or 0),
        int(detail.get("id") or 0),
    )

async def move_container_to_staging(session, headers, container_id, staging_location_id):
    async with session.post(
        f"{API_BASE_URL}/containers/movements",
        json={
            "container_ids": [container_id],
            "to_location_id": staging_location_id,
            "mode": "atomic",
            "allocation_policy": "allow_all_stock_moves",
        },
        headers=headers,
    ) as resp:
        if resp.status != 200:
            text = await resp.text()
            raise RuntimeError(text[:200])

__version__ = "1.0.3"
__description__ = "Pick a trolley of totes in one walk via API"
__name__ = "Container Picking"
__default_handset_path__ = "3. Pick/1. Container Picking"

async def start(client, user, config, **kwargs):
    await client.title(__name__)
    headers = {"X-Handset-Token": client.handset_token} if hasattr(client, 'handset_token') else {}
    
    # Get user_id safely
    user_id = get_user_value(user, "id")
    if not user_id:
        await client.alert("User ID not found")
        return {"status": "error", "outputs": {}, "message": "User ID not found"}
    
    # Load settings
    enable_scan_location = await config.get(
        "enable_scan_location",
        default=True,
        type="Boolean",
        description="If this setting is enabled, user will be asked to scan location. If not, the location will just be prompted and user will click next."
    )
    
    enable_scan_item = await config.get(
        "enable_scan_item",
        default=True,
        type="Boolean",
        description="If this setting is enabled, user will be asked to scan item barcode."
    )
    
    confirm_tote_with_scan = await config.get(
        "confirm_tote_with_scan",
        default=True,
        type="Boolean",
        description="Should user scan the tote to confirm?"
    )

    generate_cycle_count_on_shortage = await config.get(
        "generate_cycle_count_on_shortage",
        default=False,
        type="Boolean",
        description="If enabled, short picks also raise a committing COUNT task for the shorted pick location."
    )

    accept_short_as_fulfilment = await config.get(
        "accept_short_as_fulfilment",
        default=False,
        type="Boolean",
        description="If enabled, an accepted short reduces the orderline fulfilment target instead of requeueing the shortage."
    )

    reallocate_short = await config.get(
        "reallocate_short",
        default=False,
        type="Boolean",
        description="If enabled, short picks try to reallocate the full shortage and keep the new PICK work with the current picker."
    )

    reallocate_short_area_id = str(await config.get(
        "reallocate_short_area_id",
        default="",
        type="String",
        description="Optional Area gate for inline short reallocation. The normal allocation result must be entirely inside this Area; blank applies no Area gate."
    ) or "").strip()

    staging_location_id = str(await config.get(
        "staging_location_id",
        default="",
        type="String",
        description="Optional staging location where completed picked totes are dropped."
    ) or "").strip()

    require_staging_location_scan = await config.get(
        "require_staging_location_scan",
        default=True,
        type="Boolean",
        description="Require scanning the configured staging location before finishing."
    )

    allow_inventory_swap = await config.get(
        "allow_inventory_swap",
        default=False,
        type="Boolean",
        description="If enabled, the picker scans the LP actually picked and may take an equivalent LP in the same location instead of the allocated one, including one allocated to another order's unstarted pick."
    )
    
    state = "START"
    context = {
        "headers": headers,
        "user_id": user_id,
        "equipment_id": None,
        "equipment_location_id": None,
        "tasks": [],
        "current_task": None,
        "current_detail": None,
        "scanned_location": None,
        "scanned_item": None,
        "quantity": None,
        "product_description": None,
        "picked_source_container_id": None,
        "serial_capture": None,
        "picked_serials": None,
        "picked_container_ids": set()
    }
    
    async with handset_session() as session:
        while state:
            
            if state == "START":
                state = "CALL_TROLLEY_SCAN"
            
            elif state == "CALL_TROLLEY_SCAN":
                # Directly call the shared trolley setup script.
                result = await call_trolley_scan_and_link_containers(client, user)
                context["trolley_result"] = result
                state = "CHECK_TROLLEY_RESULT"
            
            elif state == "CHECK_TROLLEY_RESULT":
                result = context["trolley_result"]
                if result["status"] == "cancel":
                    state = "END_CANCEL" if result.get("reason") == "no_work" else "ALERT_CANCEL"
                elif result["status"] == "ok":
                    context["equipment_id"] = result["outputs"].get("equipment_id")
                    context["picked_container_ids"].update(result["outputs"].get("pending_staging_container_ids") or [])
                    state = "FETCH_EQUIPMENT_LOCATION"
                else:
                    await client.alert(f"Error: {result.get('message', 'Unknown error')}")
                    state = "END_CANCEL"
            
            elif state == "FETCH_EQUIPMENT_LOCATION":
                # Fetch equipment details to get location_id
                equipment_id = context["equipment_id"]
                async with session.get(
                    f"{API_BASE_URL}/equipment/{equipment_id}",
                    params={"include": "location"},
                    headers=context["headers"]
                ) as resp:
                    if resp.status == 200:
                        payload = await resp.json()
                        equipment = payload.get("data") if isinstance(payload, dict) else payload
                        context["equipment_location_id"] = equipment.get("location_id")
                        state = "ALERT_SUCCESS"
                    else:
                        await client.alert("Error fetching equipment details")
                        state = "END_CANCEL"
            
            elif state == "ALERT_CANCEL":
                await client.alert("Exiting Process...", severity="info")
                state = "END_CANCEL"
            
            elif state == "ALERT_SUCCESS":
                await client.alert("Scan Trolley Success - Starting Picking", severity="info")
                state = "START_PICKING"
            
            elif state == "START_PICKING":
                equipment_id = context["equipment_id"]
                # Promote assigned tasks on this trolley to IN_PROGRESS
                async with session.get(
                    f"{API_BASE_URL}/tasks",
                    params={
                        "filter[equipment_id]": equipment_id,
                        "filter[status]": ["ASSIGNED", "RELEASED"]
                    },
                    headers=context["headers"]
                ) as resp:
                    if resp.status == 200:
                        payload = await resp.json()
                        assigned_tasks = extract_items(payload)
                        assigned_ids = [t.get("id") for t in assigned_tasks if t.get("id")]
                        if assigned_ids:
                            async with session.post(
                                f"{API_BASE_URL}/tasks/claim",
                                json={
                                    "task_ids": assigned_ids,
                                    "user_id": user_id,
                                    "equipment_id": equipment_id,
                                    "set_status": "IN_PROGRESS"
                                },
                                headers=context["headers"]
                            ) as claim_resp:
                                if claim_resp.status != 200:
                                    error_text = await claim_resp.text()
                                    await client.alert(f"Error starting picks: {error_text[:100]}")
                                    state = "END_CANCEL"
                                else:
                                    await client.refresh_desktop_ui()
                                    state = "GET_TASKS"
                        else:
                            state = "GET_TASKS"
                    else:
                        error_text = await resp.text()
                        await client.alert(f"Error loading assigned tasks: {error_text[:100]}")
                        state = "END_CANCEL"
            
            elif state == "GET_TASKS":
                equipment_id = context["equipment_id"]
                async with session.get(
                    f"{API_BASE_URL}/tasks",
                    params={
                        "filter[equipment_id]": equipment_id,
                        "filter[status]": "IN_PROGRESS",
                        "include": "details"
                    },
                    headers=context["headers"]
                ) as resp:
                    if resp.status == 200:
                        try:
                            payload = await resp.json()
                            tasks = extract_items(payload)
                            context["tasks"] = tasks
                            for task in tasks:
                                if task.get("container_id") and any(float(row.get("actual_quantity") or 0) > 0 for row in task.get("details", [])):
                                    context["picked_container_ids"].add(task["container_id"])
                            state = "CHECK_TASKS_EXIST"
                        except Exception as e:
                            await client.alert(f"Error parsing task data: {str(e)[:100]}")
                            state = "END_CANCEL"
                    elif resp.status == 400:
                        # API backend error - likely the task_subtype schema issue
                        error_text = await resp.text()
                        if "task_subtype" in error_text.lower():
                            await client.alert("API Error: Database schema issue detected. Please contact system administrator.")
                        else:
                            await client.alert(f"API Error: {error_text[:100]}")
                        state = "END_CANCEL"
                    else:
                        error_text = await resp.text()
                        await client.alert(f"Error retrieving tasks (Status {resp.status})")
                        state = "END_CANCEL"
            
            elif state == "CHECK_TASKS_EXIST":
                tasks = context["tasks"]
                if len(tasks) == 0:
                    state = "ALERT_COMPLETE"
                else:
                    state = "PROCESS_NEXT_TASK"
            
            elif state == "PROCESS_NEXT_TASK":
                # One route across the whole trolley: the nearest open pick in
                # walk order, whichever tote it belongs to.
                next_detail, next_task = next_trolley_pick(context["tasks"])

                if next_detail is None:
                    # In-progress tasks with nothing left to pick. Refresh once in
                    # case the server is still closing them; if they are still
                    # there, stop rather than polling forever.
                    if context.get("empty_refreshes", 0) >= 1:
                        context["empty_refreshes"] = 0
                        await client.alert(
                            "Tasks on this trolley have no open picks. Ask a supervisor to check them.",
                        )
                        state = "ALERT_COMPLETE"
                    else:
                        context["empty_refreshes"] = context.get("empty_refreshes", 0) + 1
                        state = "GET_TASKS"
                else:
                    context["empty_refreshes"] = 0
                    context["current_task"] = next_task
                    context["current_detail"] = next_detail
                    context["serial_capture"] = None
                    context["picked_serials"] = None
                    # Get product description
                    product_id = next_detail.get("product_id")
                    async with session.get(
                        f"{API_BASE_URL}/products/{product_id}",
                        headers=context["headers"]
                    ) as resp:
                        if resp.status == 200:
                            payload = await resp.json()
                            product = payload.get("data") if isinstance(payload, dict) else payload
                            context["product_description"] = product.get("description", product_id)
                            context["serial_capture"] = scan_serials.capture_mode(product)
                        else:
                            context["product_description"] = product_id
                    
                    state = "CHECK_SCAN_LOCATION"
            
            elif state == "CHECK_SCAN_LOCATION":
                if enable_scan_location:
                    state = "SCAN_LOCATION"
                else:
                    state = "GO_TO_LOCATION"
            
            elif state == "SCAN_LOCATION":
                detail = context["current_detail"]
                to_location = pick_location(detail) or "Unknown"
                response = await client.handset_input(
                    f"Scan Location - {to_location}",
                    type="input",
                    options=["back"]
                )
                
                if response.lower() == "back":
                    state = "CONFIRM_EXIT"
                else:
                    context["scanned_location"] = response.strip()
                    state = "VALIDATE_LOCATION"
            
            elif state == "GO_TO_LOCATION":
                detail = context["current_detail"]
                to_location = pick_location(detail) or "Unknown"
                response = await client.handset_input(
                    f"Go To Location - {to_location}",
                    type="buttons",
                    options=["back", "Next"]
                )
                
                if response.lower() == "back":
                    state = "CONFIRM_EXIT"
                elif response == "Next":
                    state = "CHECK_SCAN_SOURCE_LP"
            
            elif state == "VALIDATE_LOCATION":
                detail = context["current_detail"]
                expected_location = str(pick_location(detail) or "")
                scanned_location = context["scanned_location"]

                if expected_location and scanned_location.upper() == expected_location.upper():
                    state = "CHECK_SCAN_SOURCE_LP"
                else:
                    state = "ERROR_WRONG_LOCATION"
            
            elif state == "CHECK_SCAN_SOURCE_LP":
                context["picked_source_container_id"] = None
                if allow_inventory_swap and source_container(context["current_detail"]):
                    state = "SCAN_SOURCE_LP"
                else:
                    state = "CHECK_SCAN_ITEM"
            
            elif state == "SCAN_SOURCE_LP":
                expected_lp = source_container(context["current_detail"])
                response = await client.handset_input(
                    f"Scan LP picked\nAllocated LP {expected_lp}",
                    type="input",
                    options=["back"]
                )
                if response.lower() == "back":
                    state = "CHECK_SCAN_LOCATION"
                else:
                    scanned_lp = response.strip()
                    if scanned_lp and scanned_lp.upper() != str(expected_lp).upper():
                        context["picked_source_container_id"] = scanned_lp
                    state = "CHECK_SCAN_ITEM"
            
            elif state == "ERROR_WRONG_LOCATION":
                await client.alert("Wrong Location Scanned!")
                state = "SCAN_LOCATION"
            
            elif state == "CHECK_SCAN_ITEM":
                if enable_scan_item:
                    state = "SCAN_ITEM"
                else:
                    state = "ENTER_QUANTITY"
            
            elif state == "SCAN_ITEM":
                description = context.get("product_description", "Unknown")
                response = await client.handset_input(
                    f"Scan Item Barcode\nDescription: {description}",
                    type="input",
                    options=["back"]
                )
                
                if response.lower() == "back":
                    state = "CHECK_SCAN_LOCATION"
                else:
                    context["scanned_item"] = response.strip()
                    state = "VALIDATE_ITEM"
            
            elif state == "VALIDATE_ITEM":
                detail = context["current_detail"]
                expected_product = detail.get("product_id")
                scanned_item = context["scanned_item"]
                
                if await scan_matches_product(session, context["headers"], scanned_item, expected_product):
                    state = "ENTER_QUANTITY"
                else:
                    state = "ERROR_WRONG_ITEM"
            
            elif state == "ERROR_WRONG_ITEM":
                await client.alert("Wrong Barcode Scanned.")
                state = "SCAN_ITEM"
            
            elif state == "ENTER_QUANTITY":
                detail = context["current_detail"]
                planned_qty = remaining_quantity(detail)
                planned_qty_display = format_quantity(planned_qty)
                description = context.get("product_description", "Unknown")
                to_container = context["current_task"].get("container_id", "Unknown")
                
                response = await client.handset_input(
                    f"Pick {planned_qty_display} units of\n{description}\ninto {to_container}\n\nConfirm quantity:",
                    type="input",
                    options=["back"]
                )
                
                if response.lower() == "back":
                    # Back logic: check if scan_item is enabled
                    if enable_scan_item:
                        state = "SCAN_ITEM"
                    else:
                        state = "CHECK_SCAN_LOCATION"
                else:
                    try:
                        context["quantity"] = Decimal(response.strip())
                        if not context["quantity"].is_finite() or context["quantity"] < 0:
                            await client.alert("Quantity must be zero or more")
                            state = "ENTER_QUANTITY"
                        elif context["quantity"] != context["quantity"].to_integral_value():
                            await client.alert("Quantity must be a whole number")
                            state = "ENTER_QUANTITY"
                        else:
                            state = "VALIDATE_QUANTITY_HIGH"
                    except:
                        await client.alert("Invalid quantity entered")
                        state = "ENTER_QUANTITY"
            
            elif state == "VALIDATE_QUANTITY_HIGH":
                detail = context["current_detail"]
                planned_qty = remaining_quantity(detail)
                entered_qty = context["quantity"]
                
                if entered_qty > planned_qty:
                    state = "ERROR_OVERPICK"
                else:
                    state = "VALIDATE_QUANTITY_LOW"
            
            elif state == "ERROR_OVERPICK":
                await client.alert("Cannot Overpick - Please check quantity")
                state = "ENTER_QUANTITY"
            
            elif state == "VALIDATE_QUANTITY_LOW":
                detail = context["current_detail"]
                planned_qty = remaining_quantity(detail)
                entered_qty = context["quantity"]
                
                if entered_qty < planned_qty:
                    state = "SHORT_PICK_REASON"
                else:
                    # A reason chosen for an earlier, lower quantity no longer applies.
                    context["short_reason"] = None
                    state = "CHECK_SCAN_SERIALS"
            
            elif state == "SHORT_PICK_REASON":
                response = await client.handset_input(
                    "Please select reason for short pick",
                    type="buttons",
                    options=["back", "Damaged Item", "Not Enough"]
                )
                
                if response.lower() == "back":
                    state = "ENTER_QUANTITY"
                else:
                    context["short_reason"] = response
                    state = "CHECK_SCAN_SERIALS"

            elif state == "CHECK_SCAN_SERIALS":
                # FULL products: one serial per unit picked. The server confirms
                # the allocated serial, swaps onto an equivalent serial line in
                # this location, or stamps stock that has no serial yet.
                if context.get("serial_capture") == "FULL" and context["quantity"] > 0:
                    state = "SCAN_SERIALS"
                else:
                    context["picked_serials"] = None
                    state = "CHECK_CONFIRM_TOTE"

            elif state == "SCAN_SERIALS":
                serial_result = await scan_serials.run(
                    client,
                    user,
                    quantity=int(context["quantity"]),
                    product_id=context["current_detail"].get("product_id"),
                    description=context.get("product_description"),
                    action="picked",
                    initial=context.get("picked_serials"),
                )
                context["picked_serials"] = serial_result["outputs"].get("serial_numbers") or None
                state = "CHECK_CONFIRM_TOTE" if serial_result["status"] == "ok" else "ENTER_QUANTITY"
            
            elif state == "CHECK_CONFIRM_TOTE":
                if confirm_tote_with_scan:
                    state = "SCAN_TOTE"
                else:
                    state = "COMPLETE_TASK_DETAIL"
            
            elif state == "SCAN_TOTE":
                to_container = context["current_task"].get("container_id", "Unknown")
                response = await client.handset_input(
                    f"Place in tote {to_container} and scan.",
                    type="input",
                    options=["back"]
                )
                
                if response.lower() == "back":
                    state = "ENTER_QUANTITY"
                else:
                    context["scanned_tote"] = response.strip()
                    state = "VALIDATE_TOTE"
            
            elif state == "VALIDATE_TOTE":
                expected_container = context["current_task"].get("container_id", "")
                scanned_tote = context["scanned_tote"]
                
                if scanned_tote.upper() == expected_container.upper():
                    state = "COMPLETE_TASK_DETAIL"
                else:
                    state = "ERROR_WRONG_TOTE"
            
            elif state == "ERROR_WRONG_TOTE":
                await client.alert("Error - Wrong Tote Scanned")
                state = "SCAN_TOTE"
            
            elif state == "COMPLETE_TASK_DETAIL":
                detail = context["current_detail"]
                detail_id = detail.get("id")
                quantity = context["quantity"]
                # The tote linked to this task on the trolley. A scan only confirms
                # it (case-insensitively), so always send the canonical ID; the
                # detail's to_container_id is the planned cluster container, not
                # the physical tote.
                to_container = context["current_task"].get("container_id") or detail.get("to_container_id")
                to_location = context["equipment_location_id"]
                reason = context.get("short_reason")
                
                payload = {
                    "user_id": user_id,
                    "actual_qty": str(quantity),
                    "expected_actual_quantity": str(detail.get("actual_quantity") or 0),
                }
                
                # Add to_location_id (equipment's location) for inventory move
                if to_location:
                    payload["to_location_id"] = to_location
                
                # Add to_container_id for inventory move
                if to_container:
                    payload["to_container_id"] = to_container
                
                if context.get("picked_serials"):
                    payload["picked_serials"] = list(context["picked_serials"])
                    # Swaps onto unallocated serials need no setting; exchanging
                    # with another order's serial follows the install setting.
                    payload["allow_inventory_swap"] = bool(allow_inventory_swap)
                if context.get("picked_source_container_id"):
                    payload["picked_container_id"] = context["picked_source_container_id"]
                    payload["allow_inventory_swap"] = True

                if reason:
                    payload["reason_code"] = f"SHORT: {reason}"
                    if generate_cycle_count_on_shortage:
                        payload["generate_cycle_count_on_shortage"] = True
                    if accept_short_as_fulfilment:
                        payload["accept_short_as_fulfilment"] = True
                    elif reallocate_short:
                        payload["reallocate_short"] = True
                        if reallocate_short_area_id:
                            payload["reallocate_short_area_id"] = reallocate_short_area_id
                
                async with session.post(
                    f"{API_BASE_URL}/task-details/{detail_id}/complete",
                    json=payload,
                    headers=context["headers"]
                ) as resp:
                    if resp.status == 200:
                        response_payload = await resp.json()
                        response_data = response_payload.get("data", {})
                        if to_container and float(payload.get("actual_qty") or 0) > 0:
                            context["picked_container_ids"].add(str(to_container))
                        # Reset context for next pick
                        context["scanned_location"] = None
                        context["scanned_item"] = None
                        context["quantity"] = None
                        context["short_reason"] = None
                        context["scanned_tote"] = None
                        context["picked_source_container_id"] = None
                        context["picked_serials"] = None
                        if response_data.get("short_reallocated"):
                            await client.alert(
                                response_data.get("short_reallocation_message")
                                or "Short quantity reallocated. Continue picking.",
                                severity="info",
                            )
                        elif reallocate_short and reason and response_data.get("short_reallocation_message"):
                            await client.alert(response_data["short_reallocation_message"], severity="info")
                        held = int(response_data.get("short_held_quantity") or 0)
                        if held:
                            await client.alert(
                                f"This location is held until it is counted ({held} unit(s) held).",
                                severity="info",
                            )
                        await client.refresh_desktop_ui()
                        state = "GET_TASKS"
                    else:
                        text = await resp.text()
                        if context.get("picked_serials") and resp.status in (400, 422):
                            resolved = await scan_serials.resolve_serial_error(
                                client,
                                await response_failure(resp),
                                [{
                                    "product_id": detail.get("product_id"),
                                    "description": context.get("product_description"),
                                    "serial_numbers": context["picked_serials"],
                                }],
                                session=session,
                                headers=context["headers"],
                            )
                            if resolved["status"] == "ok":
                                # Resubmit the same pick with the rescanned serials.
                                context["picked_serials"] = resolved["serial_numbers"][0]
                                continue
                            if resolved["status"] == "reenter":
                                context["picked_serials"] = None
                                state = "SCAN_SERIALS"
                                continue
                            if resolved["status"] == "cancel":
                                state = "SCAN_SERIALS"
                                continue
                        if resp.status == 409:
                            # The task changed (e.g. its stock was adjusted away): reload it.
                            await client.alert(_api_message(text) or "This pick has changed. Reloading your tasks.")
                            state = "GET_TASKS"
                            continue
                        await client.alert(f"Error completing task: {text[:100]}")
                        if context.get("picked_source_container_id"):
                            # The swap was refused; let the picker rescan the LP
                            # (or scan the allocated one) before confirming again.
                            state = "CHECK_SCAN_SOURCE_LP"
                        else:
                            state = "ENTER_QUANTITY"
            
            elif state == "CONFIRM_EXIT":
                response = await client.handset_input(
                    "This will exit picking and drop the trolley. Are you sure?",
                    type="buttons",
                    options=["Yes, Exit", "No, Continue Picking"]
                )
                
                if response == "Yes, Exit":
                    state = "UNCLAIM_TROLLEY"
                else:
                    state = "CHECK_SCAN_LOCATION"
            
            elif state == "ALERT_COMPLETE":
                await client.alert("Picking Complete", severity="info")
                if staging_location_id:
                    state = "DROP_TOTES_AT_STAGING"
                else:
                    state = "UNCLAIM_TROLLEY"

            elif state == "DROP_TOTES_AT_STAGING":
                container_ids = sorted(context.get("picked_container_ids") or [])
                if not container_ids:
                    state = "UNCLAIM_TROLLEY"
                    continue

                # Backing out (or a failed move) parks the trolley: it is logged
                # off so anyone can rescan it, and trolley setup resumes the
                # drop-off for totes still holding picked stock.
                backed_out = False
                try:
                    for container_id in container_ids:
                        if require_staging_location_scan:
                            scanned_stage = await client.handset_input(
                                f"Drop {container_id} at staging\nScan {staging_location_id}",
                                type="input",
                                options=["back"]
                            )
                            while str(scanned_stage).strip().lower() != "back" and \
                                    str(scanned_stage).strip().upper() != staging_location_id.upper():
                                await client.alert(f"Wrong staging location. Expected {staging_location_id}")
                                scanned_stage = await client.handset_input(
                                    f"Drop {container_id} at staging\nScan {staging_location_id}",
                                    type="input", options=["back"],
                                )
                            if str(scanned_stage).strip().lower() == "back":
                                await client.alert("Staging drop-off is required to finish. Rescan the trolley to resume.")
                                backed_out = True
                                break
                        else:
                            await client.handset_input(
                                f"Drop {container_id} at staging {staging_location_id}",
                                type="buttons",
                                options=["Next"]
                            )

                        await move_container_to_staging(
                            session,
                            context["headers"],
                            container_id,
                            staging_location_id,
                        )
                    await client.refresh_desktop_ui()
                except Exception as exc:
                    await client.alert(f"Error dropping tote at staging: {str(exc)[:120]}")
                    backed_out = True
                if backed_out:
                    context["end_state"] = "END_CANCEL"
                    state = "LOGOFF_TROLLEY"
                else:
                    state = "UNCLAIM_TROLLEY"
            
            elif state == "UNCLAIM_TROLLEY":
                equipment_id = context.get("equipment_id")

                # Release the open tasks on this trolley. Untouched work goes back
                # to the pool with its tote and trolley cleared; part-picked work
                # keeps its tote and trolley so only this trolley can resume it
                # (its stock is already in that tote).
                try:
                    async with session.get(
                        f"{API_BASE_URL}/tasks",
                        params={
                            "filter[equipment_id]": equipment_id,
                            "filter[status]": ["IN_PROGRESS", "ASSIGNED"],
                            "include": "details",
                        },
                        headers=context["headers"]
                    ) as resp:
                        if resp.status == 200:
                            tasks = extract_items(await resp.json())
                        else:
                            tasks = []
                            print(f"Warning: Failed to fetch tasks for release (Status {resp.status})")
                    started_ids = [t.get("id") for t in tasks if t.get("id") and task_has_picks(t)]
                    untouched_ids = [t.get("id") for t in tasks if t.get("id") and not task_has_picks(t)]
                    for task_ids, clear in (
                        (untouched_ids, ["user_id", "equipment_id", "container_id"]),
                        (started_ids, ["user_id"]),
                    ):
                        if not task_ids:
                            continue
                        async with session.post(
                            f"{API_BASE_URL}/tasks/release",
                            json={
                                "task_ids": task_ids,
                                "status": "RELEASED",
                                "clear": clear,
                                "reason": "User unclaimed trolley",
                                "force": True
                            },
                            headers=context["headers"]
                        ) as release_resp:
                            if release_resp.status != 200:
                                # Log error but continue - don't block trolley logoff
                                error_text = await release_resp.text()
                                print(f"Warning: Failed to release tasks: {error_text[:200]}")
                    if tasks:
                        await client.refresh_desktop_ui()
                except Exception as e:
                    # Log error but continue - don't block trolley logoff
                    print(f"Warning: Error during task release: {str(e)[:200]}")

                state = "LOGOFF_TROLLEY"

            elif state == "LOGOFF_TROLLEY":
                equipment_id = context.get("equipment_id")
                if equipment_id:
                    try:
                        async with session.post(
                            f"{API_BASE_URL}/equipment/{equipment_id}/log-off",
                            json={"user_id": user_id},
                            headers=context["headers"]
                        ) as resp:
                            if resp.status != 200:
                                error_text = await resp.text()
                                print(f"Warning: Equipment logoff failed: {error_text[:200]}")
                            else:
                                await client.refresh_desktop_ui()
                    except Exception as e:
                        print(f"Warning: Equipment logoff failed: {str(e)[:200]}")

                state = context.get("end_state") or "END_SUCCESS"
            
            elif state == "END_CANCEL":
                return {"status": "cancel", "outputs": {}}
            
            elif state == "END_SUCCESS":
                return {"status": "ok", "outputs": {}}
            
            else:
                await client.alert(f"Unknown state: {state}")
                return {"status": "error", "outputs": {}, "message": f"Unknown state: {state}"}
