import aiohttp
from Handset_Server.diagnostic_http import handset_session

from runtime_config import API_BASE_URL

__version__ = "1.0.0"
__description__ = "Drop a piece of equipment into a target location via the API."
__name__ = "Drop Equipment"
__default_handset_path__ = "Utilities/Drop Equipment"


def _get_user_value(user, key, default=None):
    if isinstance(user, dict):
        return user.get(key, default)
    return getattr(user, key, default)


def _extract_data(payload):
    if isinstance(payload, dict):
        return payload.get("data", payload)
    return payload


async def _response_error(resp):
    try:
        payload = await resp.json()
        if isinstance(payload, dict):
            if payload.get("message"):
                return str(payload["message"])
            if payload.get("error"):
                return str(payload["error"])
    except Exception:
        pass
    text = await resp.text()
    return text[:200] if text else f"HTTP {resp.status}"


async def _get_equipment(session, headers, equipment_id):
    async with session.get(f"{API_BASE_URL}/equipment/{equipment_id}", headers=headers) as resp:
        if resp.status == 200:
            payload = await resp.json()
            return _extract_data(payload), None
        if resp.status == 404:
            return None, "Equipment not found"
        return None, await _response_error(resp)


async def _find_current_equipment(session, headers, user_id):
    params = {"filter[current_user_id]": user_id}
    async with session.get(f"{API_BASE_URL}/equipment", headers=headers, params=params) as resp:
        if resp.status != 200:
            return None, await _response_error(resp)
        payload = await resp.json()
        items = payload.get("data", []) if isinstance(payload, dict) else payload
        if not isinstance(items, list):
            return None, "Invalid equipment response"
        if not items:
            return None, "No equipment is currently assigned to this user"
        return items[0], None


async def _patch_equipment_location(session, headers, equipment_id, target_location):
    async with session.patch(
        f"{API_BASE_URL}/equipment/{equipment_id}",
        headers=headers,
        json={"location_id": target_location},
    ) as resp:
        if resp.status == 200:
            payload = await resp.json()
            return _extract_data(payload), None
        return None, await _response_error(resp)


async def start(client, user, config, **kwargs):
    await client.title(__name__)

    headers = {"X-Handset-Token": client.handset_token} if getattr(client, "handset_token", None) else {}
    user_id = _get_user_value(user, "id")
    if not user_id:
        await client.alert("Unable to determine the current user.")
        return {"status": "error", "outputs": {}, "message": "Missing user_id"}

    require_user_logged_on = await config.get(
        "require_user_logged_on",
        default=True,
        type="Boolean",
        description="Require the current user to be logged onto the equipment before it can be dropped.",
    )
    prompt_for_equipment = await config.get(
        "prompt_for_equipment",
        default=False,
        type="Boolean",
        description="Prompt for an equipment id when one is not passed in via kwargs.",
    )

    equipment_id = (kwargs.get("equipment_id") or "").strip()
    target_location = (kwargs.get("target_location") or "").strip()

    async with handset_session() as session:
        if not equipment_id:
            if prompt_for_equipment:
                response = await client.handset_input("Scan equipment", type="input", options=["back"])
                if response.lower() == "back":
                    return {"status": "cancel", "outputs": {}}
                equipment_id = response.strip()
            else:
                current_equipment, current_error = await _find_current_equipment(session, headers, user_id)
                if current_equipment is None:
                    await client.alert(current_error)
                    return {"status": "error", "outputs": {}, "message": current_error}
                equipment_id = str(current_equipment.get("id") or "").strip()

        equipment, equipment_error = await _get_equipment(session, headers, equipment_id)
        if equipment is None:
            await client.alert(equipment_error)
            return {"status": "error", "outputs": {}, "message": equipment_error}

        current_user_id = equipment.get("current_user_id")
        if require_user_logged_on and current_user_id not in (None, user_id):
            message = "Equipment is currently assigned to another user."
            await client.alert(message)
            return {"status": "error", "outputs": {}, "message": message}
        if require_user_logged_on and current_user_id != user_id:
            message = "You must be logged on to the equipment before dropping it."
            await client.alert(message)
            return {"status": "error", "outputs": {}, "message": message}

        if not target_location:
            prompt = f"Drop {equipment_id}. Scan target location."
            response = await client.handset_input(prompt, type="input", options=["back"])
            if response.lower() == "back":
                return {"status": "cancel", "outputs": {}}
            target_location = response.strip()

        if not target_location:
            await client.alert("Target location cannot be blank.")
            return {"status": "error", "outputs": {}, "message": "Missing target_location"}

        updated_equipment, update_error = await _patch_equipment_location(
            session,
            headers,
            equipment_id,
            target_location,
        )
        if updated_equipment is None:
            await client.alert(update_error)
            return {"status": "error", "outputs": {}, "message": update_error}

    await client.refresh_desktop_ui()
    await client.alert(f"{equipment_id} moved to {target_location}", severity="info")
    return {
        "status": "ok",
        "outputs": {
            "equipment_id": equipment_id,
            "target_location": target_location,
        },
    }
