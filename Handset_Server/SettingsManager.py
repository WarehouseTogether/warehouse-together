from Handset_Server.diagnostic_http import handset_session
import asyncio
import json

from runtime_config import APP_BASE_URL


API_URL = APP_BASE_URL

class SettingsManager:
    API_URL = API_URL

    def __init__(self, target_id, scope: str = "process", auth_token=None):
        """
        scope:
          - "process": legacy settings stored on engine.handset_processes.settings
          - "install": per-button settings stored on engine.handset_process_installs.settings
        """
        self.scope = scope
        self.target_id = target_id
        self.auth_token = auth_token
        self.process_settings = None
        self.settings_fetch_error = None
        self.settings_loaded = asyncio.Event()
        asyncio.create_task(self._initialize_settings())

    def _headers(self):
        headers = {"Accept": "application/json"}
        if self.auth_token:
            headers["X-Handset-Token"] = self.auth_token
        return headers

    async def _initialize_settings(self):
        self.process_settings = await self._fetch_settings()
        self.settings_loaded.set()

    async def _fetch_settings(self):
        if self.scope == "install":
            url = f"{self.API_URL}/handset/process-installs/{self.target_id}/settings"
        else:
            url = f"{self.API_URL}/handset/processes/{self.target_id}/settings"
        print(f"Fetching settings from {url}")
        try:
            async with handset_session() as session:
                async with session.get(url, headers=self._headers()) as response:
                    text = await response.text()
                    if response.status == 200:
                        try:
                            data = json.loads(text) if text else {}
                        except Exception as e:
                            self.settings_fetch_error = f"Error parsing settings JSON: {e}"
                            print(self.settings_fetch_error)
                            print(f"Response text: {text}")
                            return {}

                        if not isinstance(data, dict):
                            self.settings_fetch_error = f"Unexpected settings payload type: {type(data).__name__}"
                            print(self.settings_fetch_error)
                            print(f"Response text: {text}")
                            return {}

                        print("Settings retrieved from API")
                        print(data)
                        self.settings_fetch_error = None
                        return data
                    else:
                        self.settings_fetch_error = f"Failed to retrieve settings. Status code: {response.status}"
                        print(self.settings_fetch_error)
                        print(f"Response text: {text}")
                        return {}
        except Exception as e:
            self.settings_fetch_error = f"An error occurred retrieving settings: {e}"
            print(self.settings_fetch_error)
            return {}

    async def _create_setting_in_api(
        self,
        setting_key,
        default,
        description,
        setting_type,
        setting_options=None,
        setting_category=None,
        setting_sort_order=None,
    ):
        """
        Calls the API to create a new setting for this process.
        Returns a normalized setting entry (dict) or an empty dict if creation fails.
        """
        if self.scope == "install":
            url = f"{self.API_URL}/handset/process-installs/{self.target_id}/settings"
        else:
            url = f"{self.API_URL}/handset/processes/{self.target_id}/settings"
        payload = {
            "name": setting_key,
            "type": setting_type if setting_type else "String",  # Fallback to "String" if None
            "default_value": default,
            "description": description or ""
        }
        if setting_options is not None:
            payload["options"] = list(setting_options)
        if setting_category is not None:
            payload["category"] = str(setting_category).strip() or None
        if setting_sort_order is not None:
            payload["sort_order"] = int(setting_sort_order)
        print(f"Creating a new setting in API: {payload}")

        try:
            async with handset_session() as session:
                async with session.post(url, json=payload, headers=self._headers()) as response:
                    text = await response.text()
                    if response.status == 201 or response.status == 200:
                        try:
                            data = json.loads(text) if text else {}
                            if isinstance(data, dict):
                                # Preferred response shape:
                                # { "message": "...", "settings": { "<key>": { ...setting... } } }
                                settings = data.get("settings")
                                if isinstance(settings, dict):
                                    created = settings.get(setting_key)
                                    if isinstance(created, dict):
                                        print("New setting created successfully:", created)
                                        return created

                                # Backward-compatible response shape:
                                # { "name": "...", "type": "...", "default_value": ..., "value": ... }
                                if any(k in data for k in ("default", "default_value", "value", "type", "description")):
                                    normalized = {
                                        "default": data.get("default", data.get("default_value", default)),
                                        "description": data.get("description", description or ""),
                                        "type": data.get("type", setting_type if setting_type else "String"),
                                        "value": data.get(
                                            "value",
                                            data.get("default", data.get("default_value", default))
                                        ),
                                        "options": data.get("options", setting_options),
                                        "category": data.get("category", setting_category),
                                        "sort_order": data.get("sort_order", setting_sort_order),
                                    }
                                    print("New setting created successfully:", normalized)
                                    return normalized

                            print("Unexpected create-setting response payload:", data)
                            return {}
                        except Exception as e:
                            print(f"Error parsing JSON from create-setting response: {e}")
                            print(f"Response text: {text}")
                            return {}
                    else:
                        print(f"Failed to create new setting. Status code: {response.status}")
                        print(f"Response text: {text}")
                        return {}
        except Exception as e:
            print(f"An error occurred while creating the setting: {e}")
            return {}


    async def get(
        self,
        setting_key,
        default=None,
        description=None,
        type=None,
        options=None,
        category=None,
        sort_order=None,
        order=None,
    ):
        await self.settings_loaded.wait()
        try:
            if self.process_settings is None:
                raise ValueError("Settings have not been initialized yet.")
            if self.scope == "install" and self.settings_fetch_error:
                raise RuntimeError(
                    f"Could not load install settings for install {self.target_id}: "
                    f"{self.settings_fetch_error}"
                )
            
            print(f"Current settings (before lookup): {self.process_settings}")
            
            setting = self.process_settings.get(setting_key)
            if setting is not None:
                value = setting.get("value")
                setting_type = setting.get("type", type)
                
                # Convert value based on type
                converted_value = self._convert_value(value, setting_type)
                print(f"Setting retrieved locally: {setting_key} = {converted_value} (raw: {value}, type: {setting_type})")
                return converted_value
            else:
                print(f"Setting key '{setting_key}' not found in local settings. Attempting to create setting...")

                # Safety guard: when install settings already contain other keys but this key is missing,
                # do not persist a default at runtime. This prevents silent "resets" from partial blobs.
                # Admin/UI "Refresh From Script" should repair/add missing keys explicitly.
                if (
                    self.scope == "install"
                    and isinstance(self.process_settings, dict)
                    and len(self.process_settings) > 0
                ):
                    # Defensive re-fetch in case local copy is stale/partial.
                    refreshed_settings = await self._fetch_settings()
                    if isinstance(refreshed_settings, dict):
                        self.process_settings = refreshed_settings
                        refreshed_setting = self.process_settings.get(setting_key)
                        if isinstance(refreshed_setting, dict):
                            refreshed_value = refreshed_setting.get("value")
                            refreshed_type = refreshed_setting.get("type", type)
                            converted_refreshed = self._convert_value(refreshed_value, refreshed_type)
                            print(
                                f"Setting '{setting_key}' recovered after refresh: "
                                f"{converted_refreshed} (raw: {refreshed_value}, type: {refreshed_type})"
                            )
                            return converted_refreshed

                    print(
                        f"Install setting '{setting_key}' is missing from a non-empty settings blob. "
                        "Returning default without persisting. Use 'Refresh From Script' to repair."
                    )
                    return default

                # Call the API to create the setting
                created_setting = await self._create_setting_in_api(
                    setting_key=setting_key,
                    default=default,
                    description=description,
                    setting_type=type,
                    setting_options=options,
                    setting_category=category,
                    setting_sort_order=sort_order if sort_order is not None else order,
                )

                # If creation succeeded and we got a valid response
                if created_setting:
                    created_default = created_setting.get(
                        "default",
                        created_setting.get("default_value", default)
                    )
                    created_type = created_setting.get("type", type)
                    created_value = created_setting.get("value", created_default)

                    self.process_settings[setting_key] = {
                        "default": created_default,
                        "description": created_setting.get("description", description),
                        "type": created_type,
                        "value": created_value,
                        "options": created_setting.get("options"),
                        "category": created_setting.get("category", category),
                        "sort_order": created_setting.get("sort_order", sort_order if sort_order is not None else order),
                    }

                    # Return the newly created setting's value (converted)
                    return self._convert_value(
                        self.process_settings[setting_key]["value"],
                        self.process_settings[setting_key]["type"]
                    )
                else:
                    # If we failed to create or parse it, return the default value provided
                    print(f"Failed to create setting; returning default value: {default}")
                    return default
        except RuntimeError:
            raise
        except Exception as e:
            print(f"An error occurred: {e}")
            return default
    
    def _convert_value(self, value, value_type):
        """Convert a value from the API to the appropriate Python type."""
        if value_type == "Boolean":
            # Handle various boolean representations
            if isinstance(value, bool):
                return value
            if isinstance(value, str):
                return value.lower() in ('true', '1', 'yes', 'on')
            if isinstance(value, (int, float)):
                return bool(value)
            return bool(value)
        elif value_type == "Integer":
            try:
                return int(value)
            except (ValueError, TypeError):
                return 0
        elif value_type == "Float":
            try:
                return float(value)
            except (ValueError, TypeError):
                return 0.0
        else:
            # Default to string or return as-is
            return value
