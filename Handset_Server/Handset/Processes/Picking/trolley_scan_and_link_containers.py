import aiohttp
from Handset_Server.diagnostic_http import handset_session
from SettingsManager import SettingsManager
from runtime_config import API_BASE_URL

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


def same_user(left, right):
    if left is None or right is None:
        return False
    return str(left).strip() == str(right).strip()


def select_assignable_task(tasks, excluded_subtypes, skip_task_ids=()):
    excluded = {str(value).strip().upper() for value in excluded_subtypes if str(value).strip()}
    for task in tasks:
        if task.get("id") in skip_task_ids:
            continue
        subtype = str(task.get("task_subtype") or "").strip().upper()
        if subtype not in excluded:
            return task
    return None


async def find_assignable_task(session, headers, params, excluded_subtypes, skip_task_ids=()):
    """Scan sorted task pages until non-reserved work is found."""
    page_number = 1
    while True:
        page_params = dict(params)
        page_params["page[number]"] = str(page_number)
        async with session.get(
            f"{API_BASE_URL}/tasks",
            params=page_params,
            headers=headers,
        ) as resp:
            if resp.status != 200:
                return None, await resp.text()
            payload = await resp.json()

        task = select_assignable_task(extract_items(payload), excluded_subtypes, skip_task_ids)
        if task is not None:
            return task, None

        next_page = (
            payload.get("meta", {})
            .get("page", {})
            .get("next_page")
            if isinstance(payload, dict)
            else None
        )
        if not next_page:
            return None, None
        page_number = int(next_page)

PROCESS_ID = 38

__version__ = "1.0.0"
__description__ = "Create tote of pick_container_type for the scanned container and assign to trolley"
__name__ = "Assign Picking Totes to Trolley"
__default_handset_path__ = "5. Picking/Trolley Setup"

async def run(client, user, config, **kwargs):
    await client.title(__name__)
    headers = {"X-Handset-Token": client.handset_token} if hasattr(client, 'handset_token') else {}
    
    # Get user_id safely
    user_id = get_user_value(user, "id")
    if not user_id:
        await client.alert("User ID not found")
        return {"status": "error", "outputs": {}, "message": "User ID not found"}
    
    # Load settings
    max_containers_per_trolley = await config.get(
        "max_containers_per_trolley",
        default="10",
        type="String",
        description="Maximum number of containers per trolley"
    )
    try:
        max_containers = int(max_containers_per_trolley)
    except:
        max_containers = 10
    
    create_container_if_does_not_exist = await config.get(
        "create_container_if_does_not_exist",
        default=True,
        type="Boolean",
        description="Should containers be automatically created in the WMS if scanned? If not, an existing and empty container with no active tasks must be scanned."
    )
    
    pick_container_type = await config.get(
        "pick_container_type",
        default="TOTE",
        type="String",
        description="This is a comma separated list of acceptable picking container ID types."
    )
    pick_container_types = [t.strip().upper() for t in pick_container_type.split(",")]
    
    picking_task_type = await config.get(
        "picking_task_type",
        default="PICK",
        type="String",
        description="Task header type to pull from"
    )
    picking_task_types = [t.strip().upper() for t in picking_task_type.split(",")]

    excluded_task_subtype = await config.get(
        "excluded_task_subtype",
        default="BULK_PICK,STORE_PICK,FULL_PALLET",
        type="String",
        description="Task subtypes reserved for other picking processes. Comma separated list."
    )
    excluded_task_subtypes = [
        subtype.strip().upper()
        for subtype in excluded_task_subtype.split(",")
        if subtype.strip()
    ]
    
    VALID_EQUIPMENT_TYPES = await config.get(
        "VALID_EQUIPMENT_TYPES",
        default="TROLLEY",
        type="String",
        description="Valid equipment types - default value is TROLLEY. Comma separated list."
    )
    valid_equipment_types = [t.strip().upper() for t in VALID_EQUIPMENT_TYPES.split(",")]
    
    pre_assignment_task_status = await config.get(
        "pre_assignment_task_status",
        default="RELEASED",
        type="String",
        description="Task status to filter for assignment"
    )
    
    state = "START"
    context = {
        "headers": headers,
        "user_id": user_id,
        "trolley_id": None,
        "equipment_data": None,
        "assigned_task_ids": [],
        "skipped_task_ids": set(),
        "cancel_reason": None,
    }
    
    async with handset_session() as session:
        while state:
            
            if state == "START":
                state = "CHECK_AVAILABLE_WORK"

            elif state == "CHECK_AVAILABLE_WORK":
                task_types_param = picking_task_types
                work_statuses = list(dict.fromkeys([
                    pre_assignment_task_status,
                    "ASSIGNED",
                    "IN_PROGRESS",
                ]))
                task, task_error = await find_assignable_task(
                    session,
                    context["headers"],
                    {
                        "filter[status]": work_statuses,
                        "filter[task_type]": task_types_param,
                        "sort": "-priority,creation_date",
                        "page[size]": "100",
                    },
                    excluded_task_subtypes,
                )
                if task_error is not None:
                    await client.alert(f"Error checking for picking work: {task_error[:100]}")
                    state = "END_CANCEL"
                elif task is None:
                    response = await client.handset_input(
                        "No picking work is currently available",
                        type="buttons",
                        options=["Try Again", "Scan Trolley", "Exit"],
                    )
                    if response == "Try Again":
                        state = "CHECK_AVAILABLE_WORK"
                    elif response == "Scan Trolley":
                        state = "SCAN_TROLLEY"
                    else:
                        context["cancel_reason"] = "no_work"
                        state = "END_CANCEL"
                else:
                    state = "SCAN_TROLLEY"
            
            elif state == "SCAN_TROLLEY":
                response = await client.handset_input(
                    "Scan a trolley to start",
                    type="input",
                    options=["back"]
                )
                if response.lower() == "back":
                    state = "END_CANCEL"
                else:
                    context["trolley_id"] = response.strip()
                    state = "GET_EQUIPMENT"
            
            elif state == "GET_EQUIPMENT":
                trolley_id = context["trolley_id"]
                async with session.get(
                    f"{API_BASE_URL}/equipment/{trolley_id}",
                    headers=context["headers"]
                ) as resp:
                    if resp.status == 404:
                        context["equipment_data"] = None
                        state = "CHECK_EQUIPMENT_EXISTS"
                    elif resp.status == 200:
                        payload = await resp.json()
                        context["equipment_data"] = payload.get("data") if isinstance(payload, dict) else payload
                        state = "CHECK_EQUIPMENT_EXISTS"
                    else:
                        text = await resp.text()
                        await client.alert(f"Error retrieving equipment: {text[:100]}")
                        state = "SCAN_TROLLEY"
            
            elif state == "CHECK_EQUIPMENT_EXISTS":
                if context["equipment_data"] is None:
                    await client.alert("Trolley does not exist")
                    state = "SCAN_TROLLEY"
                else:
                    state = "CHECK_EQUIPMENT_TYPE"
            
            elif state == "CHECK_EQUIPMENT_TYPE":
                equipment = context["equipment_data"]
                equipment_type = equipment.get("equipment_type_id", "").upper()
                if equipment_type in valid_equipment_types:
                    state = "CHECK_EQUIPMENT_IN_USE"
                else:
                    await client.alert(f"Invalid equipment type. Allowed types are {', '.join(valid_equipment_types)}")
                    state = "SCAN_TROLLEY"
            
            elif state == "CHECK_EQUIPMENT_IN_USE":
                equipment = context["equipment_data"]
                current_user_id = equipment.get("current_user_id")
                if current_user_id is not None and not same_user(current_user_id, context["user_id"]):
                    await client.alert("Trolley already being used")
                    state = "SCAN_TROLLEY"
                else:
                    state = "GET_TASKS_ON_TROLLEY"
            
            elif state == "GET_TASKS_ON_TROLLEY":
                trolley_id = context["trolley_id"]
                async with session.get(
                    f"{API_BASE_URL}/tasks",
                    params={"filter[equipment_id]": trolley_id, "page[size]": "500", "sort": "-creation_date"},
                    headers=context["headers"]
                ) as resp:
                    if resp.status == 200:
                        payload = await resp.json()
                        tasks = extract_items(payload)
                        context["existing_tasks"] = tasks
                        state = "CHECK_RESUMING"
                    else:
                        await client.alert("Error checking tasks on trolley")
                        state = "SCAN_TROLLEY"
            
            elif state == "CHECK_RESUMING":
                tasks = context.get("existing_tasks", [])
                in_progress_tasks = [t for t in tasks if t.get("status") in {"IN_PROGRESS", "RELEASED"} and t.get("container_id")]
                assigned_tasks = [t for t in tasks if t.get("status") == "ASSIGNED"]
                if in_progress_tasks:
                    # Resuming existing picking
                    context["assigned_task_ids"] = [t.get("id") for t in in_progress_tasks]
                    await client.alert("Picking already started on trolley - resuming picking tasks.", severity="info")
                    state = "CLAIM_TROLLEY_RESUME"
                elif assigned_tasks:
                    # Continue assigning on an already setup trolley
                    context["assigned_task_ids"] = [t.get("id") for t in assigned_tasks]
                    await client.alert("Trolley already assigned - continuing tote assignment.", severity="info")
                    state = "CLAIM_TROLLEY"
                else:
                    state = "GET_INVENTORY_ON_TROLLEY"
            
            elif state == "CLAIM_TROLLEY_RESUME":
                trolley_id = context["trolley_id"]
                if same_user(context["equipment_data"].get("current_user_id"), context["user_id"]):
                    await client.refresh_desktop_ui()
                    state = "END_SUCCESS"
                    continue
                async with session.post(
                    f"{API_BASE_URL}/equipment/{trolley_id}/log-on",
                    json={"user_id": context["user_id"]},
                    headers=context["headers"]
                ) as resp:
                    if resp.status == 200:
                        await client.refresh_desktop_ui()
                        state = "END_SUCCESS"
                    elif resp.status == 409:
                        await client.alert("Equipment is already in use by another user")
                        state = "SCAN_TROLLEY"
                    else:
                        text = await resp.text()
                        await client.alert(f"Error claiming trolley: {text[:100]}")
                        state = "SCAN_TROLLEY"
            
            elif state == "GET_INVENTORY_ON_TROLLEY":
                equipment = context["equipment_data"]
                location_id = equipment.get("location_id")
                async with session.get(
                    f"{API_BASE_URL}/inventory",
                    params={"filter[location_id]": location_id},
                    headers=context["headers"]
                ) as resp:
                    if resp.status == 200:
                        payload = await resp.json()
                        inventory = extract_items(payload)
                        context["trolley_inventory"] = inventory
                        state = "CHECK_TROLLEY_EMPTY"
                    else:
                        await client.alert("Error checking trolley inventory")
                        state = "SCAN_TROLLEY"
            
            elif state == "CHECK_TROLLEY_EMPTY":
                # Zero-quantity rows are history, not stock on the trolley.
                inventory = [
                    row for row in context.get("trolley_inventory", [])
                    if isinstance(row, dict) and float(row.get("quantity") or 0) != 0
                ]
                if len(inventory) > 0:
                    completed_containers = {
                        task.get("container_id") for task in context.get("existing_tasks", [])
                        if task.get("status") == "COMPLETE" and task.get("container_id")
                    }
                    staging_containers = sorted({
                        row.get("container_id") for row in inventory
                        if row.get("container_id") in completed_containers and float(row.get("quantity") or 0) > 0
                    })
                    if staging_containers:
                        context["pending_staging_container_ids"] = staging_containers
                        await client.alert("Picked totes are waiting for staging. Resuming drop-off.", severity="info")
                        state = "CLAIM_TROLLEY_RESUME"
                    else:
                        await client.alert("Trolley has inventory - trolley must be empty to start assigning totes.")
                        state = "SCAN_TROLLEY"
                else:
                    state = "CLAIM_TROLLEY"
            
            elif state == "CLAIM_TROLLEY":
                trolley_id = context["trolley_id"]
                if same_user(context["equipment_data"].get("current_user_id"), context["user_id"]):
                    state = "GET_TROLLEY_TASK_COUNT"
                    continue
                async with session.post(
                    f"{API_BASE_URL}/equipment/{trolley_id}/log-on",
                    json={"user_id": context["user_id"]},
                    headers=context["headers"]
                ) as resp:
                    if resp.status == 200:
                        await client.refresh_desktop_ui()
                        state = "GET_TROLLEY_TASK_COUNT"
                    elif resp.status == 409:
                        await client.alert("Equipment is already in use by another user")
                        state = "SCAN_TROLLEY"
                    else:
                        text = await resp.text()
                        await client.alert(f"Error claiming trolley: {text[:100]}")
                        state = "SCAN_TROLLEY"
            
            elif state == "GET_TROLLEY_TASK_COUNT":
                trolley_id = context["trolley_id"]
                async with session.get(
                    f"{API_BASE_URL}/tasks",
                    params={
                        "filter[equipment_id]": trolley_id,
                        "filter[status]": "ASSIGNED"
                    },
                    headers=context["headers"]
                ) as resp:
                    if resp.status == 200:
                        payload = await resp.json()
                        tasks = extract_items(payload)
                        context["assigned_task_ids"] = [t.get("id") for t in tasks]
                        state = "CHECK_AT_CAPACITY"
                    else:
                        state = "CHECK_AT_CAPACITY"
            
            elif state == "CHECK_AT_CAPACITY":
                task_count = len(context.get("assigned_task_ids", []))
                if task_count >= max_containers:
                    state = "COMPLETE_ASSIGNMENT"
                else:
                    state = "SCAN_TOTE"
            
            elif state == "SCAN_TOTE":
                task_count = len(context.get("assigned_task_ids", []))
                trolley_id = context.get("trolley_id", "")
                response = await client.handset_input(
                    f"Scan Totes For Trolley {trolley_id}\n{task_count} Tasks Assigned So Far",
                    type="input",
                    options=["back", "Complete (No More Totes)"]
                )
                if response.lower() == "back":
                    state = "CONFIRM_BACK"
                elif response == "Complete (No More Totes)":
                    state = "COMPLETE_ASSIGNMENT"
                else:
                    context["scanned_container_id"] = response.strip()
                    state = "GET_CONTAINER"
            
            elif state == "GET_CONTAINER":
                container_id = context["scanned_container_id"]
                async with session.get(
                    f"{API_BASE_URL}/containers/{container_id}",
                    headers=context["headers"]
                ) as resp:
                    if resp.status == 404:
                        context["container_data"] = None
                        state = "CHECK_CONTAINER_EXISTS"
                    elif resp.status == 200:
                        payload = await resp.json()
                        context["container_data"] = payload.get("data") if isinstance(payload, dict) else payload
                        state = "CHECK_CONTAINER_EXISTS"
                    else:
                        await client.alert("Error retrieving container")
                        state = "SCAN_TOTE"
            
            elif state == "CHECK_CONTAINER_EXISTS":
                if context["container_data"] is None:
                    state = "CHECK_SHOULD_CREATE"
                else:
                    state = "CHECK_CONTAINER_EMPTY"
            
            elif state == "CHECK_SHOULD_CREATE":
                if create_container_if_does_not_exist:
                    state = "CREATE_CONTAINER"
                else:
                    await client.alert("Container does not exist")
                    state = "SCAN_TOTE"
            
            elif state == "CREATE_CONTAINER":
                container_id = context["scanned_container_id"]
                # Use first type from pick_container_types
                container_type = pick_container_types[0] if pick_container_types else "TOTE"
                async with session.post(
                    f"{API_BASE_URL}/containers",
                    json={"id": container_id, "type_id": container_type},
                    headers=context["headers"]
                ) as resp:
                    if resp.status in [200, 201]:
                        payload = await resp.json()
                        context["container_data"] = payload.get("data") if isinstance(payload, dict) else payload
                        await client.refresh_desktop_ui()
                        state = "CHECK_CONTAINER_NOT_IN_USE"
                    else:
                        text = await resp.text()
                        await client.alert(f"Error creating container: {text[:100]}")
                        state = "SCAN_TOTE"
            
            elif state == "CHECK_CONTAINER_EMPTY":
                container = context["container_data"]
                inventory_rows = container.get("inventory_rows", [])
                if len(inventory_rows) > 0:
                    await client.alert("Container has inventory - cannot be used.")
                    state = "SCAN_TOTE"
                else:
                    state = "CHECK_CONTAINER_NOT_IN_USE"
            
            elif state == "CHECK_CONTAINER_NOT_IN_USE":
                container_id = context["scanned_container_id"]
                # Check if container is already assigned to any IN_PROGRESS or ASSIGNED tasks
                async with session.get(
                    f"{API_BASE_URL}/tasks",
                    params={
                        "filter[container_id]": container_id,
                        "filter[status]": ["IN_PROGRESS", "ASSIGNED"]
                    },
                    headers=context["headers"]
                ) as resp:
                    if resp.status == 200:
                        payload = await resp.json()
                        tasks = extract_items(payload)
                        if len(tasks) > 0:
                            await client.alert("Container is already in use")
                            state = "SCAN_TOTE"
                        else:
                            state = "CHECK_CONTAINER_TYPE"
                    else:
                        state = "CHECK_CONTAINER_TYPE"
            
            elif state == "CHECK_CONTAINER_TYPE":
                container = context["container_data"]
                container_type = container.get("type_id", "").upper()
                if container_type in pick_container_types:
                    state = "FIND_AND_ASSIGN_TASK"
                else:
                    await client.alert("Container is the wrong type")
                    state = "SCAN_TOTE"
            
            elif state == "FIND_AND_ASSIGN_TASK":
                # Find highest priority task matching criteria
                task_types_param = picking_task_types
                task, task_error = await find_assignable_task(
                    session,
                    context["headers"],
                    {
                        "filter[status]": pre_assignment_task_status,
                        "filter[task_type]": task_types_param,
                        "sort": "-priority,creation_date",
                        "page[size]": "100"
                    },
                    excluded_task_subtypes,
                    skip_task_ids=context["skipped_task_ids"],
                )
                if task_error is None:
                    if task is not None:
                        task_id = task.get("id")
                        container_id = context["scanned_container_id"]
                        trolley_id = context["trolley_id"]

                        # Claim the task
                        async with session.post(
                            f"{API_BASE_URL}/tasks/claim",
                            json={
                                "task_ids": [task_id],
                                "user_id": context["user_id"],
                                "equipment_id": trolley_id,
                                "container_id": container_id,
                                "set_status": "ASSIGNED"
                            },
                            headers=context["headers"]
                        ) as claim_resp:
                            if claim_resp.status == 200:
                                context["assigned_task_ids"].append(task_id)
                                await client.refresh_desktop_ui()
                                state = "CHECK_AT_CAPACITY"
                            elif claim_resp.status == 409:
                                # Taken meanwhile, or already part-picked into
                                # another trolley's tote: try the next task.
                                context["skipped_task_ids"].add(task_id)
                                state = "FIND_AND_ASSIGN_TASK"
                            else:
                                text = await claim_resp.text()
                                await client.alert(f"Error assigning task: {text[:100]}")
                                state = "SCAN_TOTE"
                    else:
                        await client.alert("No available tasks to assign", severity="info")
                        state = "COMPLETE_ASSIGNMENT"
                else:
                    await client.alert(f"Error finding tasks: {task_error[:100]}")
                    state = "SCAN_TOTE"
            
            elif state == "CONFIRM_BACK":
                response = await client.handset_input(
                    "Are you sure you want to go back? This will release all totes.",
                    type="buttons",
                    options=["Yes", "No"]
                )
                if response == "Yes":
                    state = "RELEASE_TASKS"
                else:
                    state = "SCAN_TOTE"
            
            elif state == "RELEASE_TASKS":
                task_ids = context.get("assigned_task_ids", [])
                if len(task_ids) > 0:
                    async with session.post(
                        f"{API_BASE_URL}/tasks/release",
                        json={
                            "task_ids": task_ids,
                            "status": pre_assignment_task_status,
                            # Unlink the totes and trolley too, so the totes can
                            # be reused and the trolley does not look mid-pick.
                            "clear": ["user_id", "equipment_id", "container_id"],
                            "reason": "User canceled trolley assignment"
                        },
                        headers=context["headers"]
                    ) as resp:
                        if resp.status == 200:
                            await client.refresh_desktop_ui()
                        else:
                            text = await resp.text()
                            await client.alert(f"Error releasing totes: {text[:100]}")
                state = "LOGOFF_TROLLEY"
            
            elif state == "LOGOFF_TROLLEY":
                trolley_id = context["trolley_id"]
                if trolley_id:
                    async with session.post(
                        f"{API_BASE_URL}/equipment/{trolley_id}/log-off",
                        json={"user_id": context["user_id"]},
                        headers=context["headers"]
                    ) as resp:
                        if resp.status == 200:
                            await client.refresh_desktop_ui()
                state = "END_CANCEL"
            
            elif state == "COMPLETE_ASSIGNMENT":
                state = "END_SUCCESS"
            
            elif state == "END_SUCCESS":
                return {
                    "status": "ok",
                    "outputs": {
                        "equipment_id": context.get("trolley_id"),
                        "pending_staging_container_ids": context.get("pending_staging_container_ids", [])
                    }
                }
            
            elif state == "END_CANCEL":
                return {
                    "status": "cancel",
                    "outputs": {},
                    "reason": context.get("cancel_reason"),
                }
            
            else:
                await client.alert(f"Unknown state: {state}")
                return {"status": "error", "outputs": {}, "message": f"Unknown state: {state}"}


async def call(client, user, **kwargs):
    """Directly call this handset script from another handset script."""
    config = SettingsManager(PROCESS_ID, scope="process")
    return await run(client, user, config, **kwargs)


async def start(client, user, config, **kwargs):
    return await run(client, user, config, **kwargs)
