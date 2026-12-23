import aiohttp
from Handset_Server.diagnostic_http import handset_session

from runtime_config import API_BASE_URL

__version__ = "1.0.0"
__description__ = "Assign child containers to a parent container."
__name__ = "Assign Parent Container"
__default_handset_path__ = "Utilities/Assign Parent Container"


def _normalize_csv_upper(value):
    if not value:
        return []
    return [item.strip().upper() for item in str(value).split(",") if item.strip()]


def _to_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "y", "on"}
    return bool(value)


def _extract_data(payload):
    if isinstance(payload, dict):
        return payload.get("data", payload)
    return payload


async def _response_error(resp):
    try:
        payload = await resp.json()
        if isinstance(payload, dict):
            if payload.get("message"):
                return str(payload.get("message"))
            if payload.get("error"):
                return str(payload.get("error"))
    except Exception:
        pass
    text = await resp.text()
    return text[:200] if text else f"HTTP {resp.status}"


async def _get_container(session, headers, container_id):
    async with session.get(f"{API_BASE_URL}/containers/{container_id}", headers=headers) as resp:
        if resp.status == 200:
            payload = await resp.json()
            return _extract_data(payload), None
        if resp.status == 404:
            return None, "Container not found"
        return None, await _response_error(resp)


async def _create_container(session, headers, container_id, container_type):
    async with session.post(
        f"{API_BASE_URL}/containers",
        json={"id": container_id, "type_id": container_type},
        headers=headers,
    ) as resp:
        if resp.status in (200, 201):
            payload = await resp.json()
            return _extract_data(payload), None
        if resp.status == 409:
            return None, "Container already exists"
        return None, await _response_error(resp)


async def _set_parent(session, headers, child_id, parent_id):
    async with session.patch(
        f"{API_BASE_URL}/containers/{child_id}",
        json={"parent_container_id": parent_id},
        headers=headers,
    ) as resp:
        if resp.status == 200:
            payload = await resp.json()
            return _extract_data(payload), None
        return None, await _response_error(resp)


async def start(client, user, config, **kwargs):
    await client.title(__name__)
    headers = {"X-Handset-Token": client.handset_token} if hasattr(client, "handset_token") else {}

    create_parent_container = await config.get(
        "create_parent_container",
        default=False,
        type="Boolean",
        description=(
            "If true, a scanned parent container will be created when missing. "
            "If false, the scanned parent must already exist."
        ),
    )
    create_parent_container_type = await config.get(
        "create_parent_container_type",
        default="PALLET",
        type="String",
        description="Container type to use when creating a missing parent container.",
    )
    allowed_container_types = await config.get(
        "allowed_container_types",
        default="",
        type="String",
        description=(
            "Comma separated list of allowed parent container types. "
            "If populated, scanned parent containers must match one of these types."
        ),
    )
    force_parent_scan_each_time = await config.get(
        "force_parent_container_scan_each_time",
        default=False,
        type="Boolean",
        description=(
            "If true, force scanning the parent container before each child "
            "container assignment."
        ),
    )
    create_parent_container = _to_bool(create_parent_container)
    force_parent_scan_each_time = _to_bool(force_parent_scan_each_time)

    allowed_parent_types = _normalize_csv_upper(allowed_container_types)
    create_type = str(create_parent_container_type or "").strip()

    state = "SCAN_PARENT"
    context = {
        "parent_container_id": None,
        "children_linked": 0,
    }

    async with handset_session() as session:
        while state:
            if state == "SCAN_PARENT":
                if force_parent_scan_each_time and context["parent_container_id"]:
                    prompt = (
                        f"Re-scan parent container {context['parent_container_id']}\n"
                        f"{context['children_linked']} child containers linked"
                    )
                else:
                    prompt = "Scan parent container"

                response = await client.handset_input(prompt, type="input", options=["back"])
                if response.lower() == "back":
                    return {"status": "cancel", "outputs": {}}

                scanned_parent = response.strip()
                if not scanned_parent:
                    await client.alert("Parent container cannot be blank")
                    continue

                if force_parent_scan_each_time and context["parent_container_id"]:
                    if scanned_parent != context["parent_container_id"]:
                        await client.alert(
                            f"Expected parent container {context['parent_container_id']}. "
                            "Scan the same parent to continue."
                        )
                        continue

                context["scanned_parent"] = scanned_parent
                state = "VALIDATE_PARENT"

            elif state == "VALIDATE_PARENT":
                parent_id = context["scanned_parent"]
                parent_container, parent_error = await _get_container(session, headers, parent_id)

                if parent_container is None:
                    if create_parent_container and "not found" in (parent_error or "").strip().lower():
                        state = "CREATE_PARENT"
                    else:
                        await client.alert(f"Parent container error: {parent_error}")
                        state = "SCAN_PARENT"
                else:
                    if allowed_parent_types:
                        parent_type = str(parent_container.get("type_id") or "").upper()
                        if parent_type not in allowed_parent_types:
                            await client.alert(
                                "Parent container has invalid type. "
                                f"Allowed types: {', '.join(allowed_parent_types)}"
                            )
                            state = "SCAN_PARENT"
                            continue

                    context["parent_container_id"] = parent_id
                    state = "SCAN_CHILD"

            elif state == "CREATE_PARENT":
                parent_id = context["scanned_parent"]
                if not create_type:
                    await client.alert(
                        "create_parent_container_type is empty. "
                        "Set a valid type before creating parent containers."
                    )
                    state = "SCAN_PARENT"
                    continue

                created_container, create_error = await _create_container(
                    session,
                    headers,
                    parent_id,
                    create_type,
                )
                if created_container is None:
                    # Handle a race where container was created by another user/session.
                    if create_error == "Container already exists":
                        existing_container, existing_error = await _get_container(session, headers, parent_id)
                        if existing_container is None:
                            await client.alert(f"Could not load parent container: {existing_error}")
                            state = "SCAN_PARENT"
                            continue
                        context["parent_container_id"] = parent_id
                        state = "SCAN_CHILD"
                        continue

                    await client.alert(f"Failed to create parent container: {create_error}")
                    state = "SCAN_PARENT"
                else:
                    context["parent_container_id"] = parent_id
                    await client.refresh_desktop_ui()
                    state = "SCAN_CHILD"

            elif state == "SCAN_CHILD":
                parent_id = context["parent_container_id"]
                response = await client.handset_input(
                    (
                        f"Scan child containers for parent {parent_id}\n"
                        f"{context['children_linked']} linked so far"
                    ),
                    type="input",
                    options=["Complete", "back"],
                )

                if response.lower() == "back":
                    return {"status": "cancel", "outputs": {}}
                if response == "Complete":
                    return {
                        "status": "ok",
                        "outputs": {
                            "parent_container_id": context["parent_container_id"],
                            "children_linked": context["children_linked"],
                        },
                    }

                child_id = response.strip()
                if not child_id:
                    await client.alert("Child container cannot be blank")
                    continue
                if child_id == parent_id:
                    await client.alert("Parent and child container cannot be the same")
                    continue

                context["child_container_id"] = child_id
                state = "VALIDATE_CHILD"

            elif state == "VALIDATE_CHILD":
                child_id = context["child_container_id"]
                child_container, child_error = await _get_container(session, headers, child_id)
                if child_container is None:
                    await client.alert(f"Child container error: {child_error}")
                    state = "SCAN_CHILD"
                    continue

                # Skip re-linking if already linked to this parent.
                if child_container.get("parent_container_id") == context["parent_container_id"]:
                    state = "POST_LINK_STEP"
                    continue

                _, set_error = await _set_parent(
                    session,
                    headers,
                    child_id,
                    context["parent_container_id"],
                )
                if set_error:
                    await client.alert(f"Failed to assign parent: {set_error}")
                    state = "SCAN_CHILD"
                    continue

                context["children_linked"] += 1
                await client.refresh_desktop_ui()
                state = "POST_LINK_STEP"

            elif state == "POST_LINK_STEP":
                if force_parent_scan_each_time:
                    state = "SCAN_PARENT"
                else:
                    state = "SCAN_CHILD"

            else:
                await client.alert(f"Unknown state: {state}")
                return {"status": "error", "outputs": {}, "message": f"Unknown state {state}"}
