import aiohttp
from Handset_Server.diagnostic_http import handset_session
from SettingsManager import SettingsManager
from runtime_config import API_BASE_URL

def extract_items(payload):
    """Extract items list from various API response shapes."""
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        data = payload.get("data") or {}
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return data["items"]
        if isinstance(payload.get("items"), list):
            return payload["items"]
        # Handle case where data is the list itself
        if isinstance(data, list):
            return data
    return []

def get_user_value(user, key, default=None):
    """Safely get user value from dict or object."""
    if isinstance(user, dict):
        return user.get(key, default)
    return getattr(user, key, default)

__version__ = "1.0.0"
__description__ = "Change equipment - login or logout of equipment"
__name__ = "Change Equipment"
__default_handset_path__ = "Settings/Change Equipment"

async def start(client, user, config, **kwargs):
    """Equipment login/logout process."""
    await client.title(__name__)
    headers = {"X-Handset-Token": client.handset_token} if hasattr(client, 'handset_token') else {}
    
    state = "START"
    context = {
        "headers": headers,
        "user_id": get_user_value(user, "id"),
        "current_equipment": None
    }

    async with handset_session() as session:
        while state:
            if state == "START":
                # Check if user is currently logged into equipment
                state = "CHECK_CURRENT_EQUIPMENT"
                
            elif state == "CHECK_CURRENT_EQUIPMENT":
                # Query equipment API for equipment assigned to current user
                url = f"{API_BASE_URL}/equipment"
                params = {"filter[current_user_id]": context["user_id"]}
                
                try:
                    async with session.get(url, headers=headers, params=params) as resp:
                        if resp.status == 200:
                            payload = await resp.json()
                            equipment_list = extract_items(payload)
                            
                            if equipment_list:
                                # User is logged into equipment
                                context["current_equipment"] = equipment_list[0]
                                state = "SHOW_LOGOUT_SCREEN"
                            else:
                                # User is not logged into equipment
                                state = "SHOW_SCAN_EQUIPMENT_SCREEN"
                        else:
                            await client.alert(f"Error checking equipment status: {resp.status}")
                            return {"status": "error", "outputs": {}, "message": "Failed to check equipment status"}
                except Exception as e:
                    await client.alert(f"Error connecting to server: {str(e)}")
                    return {"status": "error", "outputs": {}, "message": str(e)}
                    
            elif state == "SHOW_LOGOUT_SCREEN":
                # Show logout confirmation screen
                equipment_id = context["current_equipment"].get("id", "Unknown")
                prompt = f"You are currently assigned to equipment {equipment_id}. Click below to logout. Must logout before changing to a new equipment."
                response = await client.handset_input(
                    prompt,
                    type="buttons",
                    options=["back", "Logout"]
                )
                
                if response and response.lower() == "back":
                    state = "END"
                elif response == "Logout":
                    state = "LOGOUT_API_CALL"
                else:
                    state = "END"
                    
            elif state == "LOGOUT_API_CALL":
                # Call logout API
                equipment_id = context["current_equipment"].get("id")
                url = f"{API_BASE_URL}/equipment/{equipment_id}/log-off"
                
                try:
                    async with session.post(url, headers=headers, json={}) as resp:
                        if resp.status == 200:
                            await client.refresh_desktop_ui()
                            await client.alert("Successfully logged out!", severity="info")
                            state = "END"
                        elif resp.status == 404:
                            await client.alert("Equipment not found")
                            state = "END"
                        elif resp.status == 422:
                            await client.alert("Equipment is not logged on")
                            state = "END"
                        else:
                            error_text = await resp.text()
                            await client.alert(f"Error logging out: {error_text}")
                            state = "END"
                except Exception as e:
                    await client.alert(f"Error logging out: {str(e)}")
                    state = "END"
                    
            elif state == "SHOW_SCAN_EQUIPMENT_SCREEN":
                # Show scan equipment screen
                response = await client.handset_input(
                    "Scan equipment to login",
                    type="input",
                    options=["back"]
                )
                
                if response and response.lower() == "back":
                    state = "END"
                elif response:
                    context["scanned_equipment_id"] = response.strip()
                    state = "LOGIN_API_CALL"
                else:
                    state = "SHOW_SCAN_EQUIPMENT_SCREEN"
                    
            elif state == "LOGIN_API_CALL":
                # Call login API
                equipment_id = context.get("scanned_equipment_id")
                url = f"{API_BASE_URL}/equipment/{equipment_id}/log-on"
                
                try:
                    async with session.post(
                        url,
                        headers=headers,
                        json={"user_id": context["user_id"]}
                    ) as resp:
                        if resp.status == 200:
                            await client.refresh_desktop_ui()
                            state = "SHOW_SUCCESS_ALERT"
                        elif resp.status == 404:
                            await client.alert(f"Equipment '{equipment_id}' not found")
                            state = "SHOW_SCAN_EQUIPMENT_SCREEN"
                        elif resp.status == 409:
                            await client.alert("Equipment is already in use by another user")
                            state = "SHOW_SCAN_EQUIPMENT_SCREEN"
                        elif resp.status == 422:
                            payload = await resp.json()
                            message = payload.get("message", "Invalid equipment or user")
                            await client.alert(message)
                            state = "SHOW_SCAN_EQUIPMENT_SCREEN"
                        else:
                            error_text = await resp.text()
                            await client.alert(f"Error logging in: {error_text}")
                            state = "SHOW_SCAN_EQUIPMENT_SCREEN"
                except Exception as e:
                    await client.alert(f"Error logging in: {str(e)}")
                    state = "SHOW_SCAN_EQUIPMENT_SCREEN"
                    
            elif state == "SHOW_SUCCESS_ALERT":
                # Show success message
                await client.alert("Logged in!", severity="info")
                state = "END"
                
            elif state == "END":
                # Exit process
                return {"status": "ok", "outputs": {}}
                
    # Fallback return
    return {"status": "ok", "outputs": {}}
