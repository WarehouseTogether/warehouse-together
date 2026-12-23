import aiohttp
from Handset_Server.diagnostic_http import handset_session
import sys
import importlib.util
import inspect
import logging
from Handset_Server.diagnostics import trace_process
from pathlib import Path
from Handset.Common.UserMenu import fetch_user_processes
from SettingsManager import SettingsManager

PROCESS_ROOT = Path(__file__).resolve().parents[1] / 'Processes'


def _resolve_process_path(script_location):
    path = (PROCESS_ROOT / script_location).resolve()
    if PROCESS_ROOT.resolve() not in path.parents:
        raise ValueError("Process script must be inside the handset process directory")
    return str(path)


def _load_process_module(script_path: str, module_name: str):
    """
    Always load a fresh copy of the process module.
    This prevents caching issues during development or rapid iteration.
    """
    # Shared handset flow helpers are imported by process modules and can otherwise
    # stay stale across edits even when the process script itself is reloaded.
    for cached_name in list(sys.modules.keys()):
        if cached_name.startswith("Handset.Common.Flows."):
            del sys.modules[cached_name]

    # Remove any previously cached module so we always reload from disk
    if module_name in sys.modules:
        del sys.modules[module_name]

    spec = importlib.util.spec_from_file_location(module_name, script_path)
    if spec is None:
        return None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


@trace_process
async def _execute_process(client, user, process_data, identifier, **kwargs):
    """
    Internal: executes a handset process given its process_data from the API.

    Returns the result of the process's start() function.
    """
    # 1. Get settings for the sub-process
    sub_settings = SettingsManager(process_data['id'], scope="process", auth_token=client.handset_token)

    # 2. Load the script module (all processes load from disk)
    script_location = process_data.get('script_location')
    if not script_location:
        await client.alert(f"Process '{identifier}' has no script_location set.")
        return {"status": "error", "outputs": {}, "message": "Missing script_location"}
    script_path = _resolve_process_path(script_location)
    # Use process_key for module name for stable sub-process linking
    module_key = process_data.get('process_key') or identifier.replace('/', '.')
    module_name = f"handset.process.{module_key}"

    module = _load_process_module(script_path, module_name)
    if module is None:
        await client.alert(f"Script not found: {script_path}")
        return None

    # 3. Call the start() function, injecting process_id/process_data if it accepts **kwargs
    try:
        sig = inspect.signature(module.start)
        accepts_var_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())

        if accepts_var_kwargs:
            # Script accepts **kwargs - inject process info
            safe_kwargs = dict(kwargs or {})
            safe_kwargs.setdefault('process_id', process_data.get('id'))
            safe_kwargs.setdefault('process_data', process_data)
            result = await module.start(client, user, sub_settings, **safe_kwargs)
        else:
            # Old-style script - call without extra kwargs
            result = await module.start(client, user, sub_settings)

        # Normalize sub-process results to a consistent shape
        if result is None:
            return {"status": "ok", "outputs": {}}
        if isinstance(result, dict):
            result.setdefault("status", "ok")
            # Ensure outputs is always a dict to prevent downstream TypeError
            if not isinstance(result.get("outputs"), dict):
                result["outputs"] = {}
            return result
        return {
            "status": "error",
            "outputs": {},
            "message": f"Sub-process '{identifier}' returned invalid result type.",
        }
    except Exception as e:
        logging.getLogger(__name__).exception("Handset process failed: %s", identifier)
        await client.alert(f"Error running process '{identifier}': {e}")
        return {"status": "error", "outputs": {}, "message": str(e)}


async def call_process_by_key(client, user, process_key, **kwargs):
    """
    Calls another handset process by its stable process_key and returns its result.

    This is the preferred method for sub-process composition as process_key
    is a stable identifier that won't change when the process is reorganized.

    Example:
        result = await call_process_by_key(client, user, "inbound.receivePO", sku="ABC123")

    The called process should return a dict with standard shape:
        {"status": "ok"|"cancel"|"error", "outputs": {...}, "message": "..."}

    This function:
    1. Looks up the process by process_key via API
    2. Loads the script dynamically
    3. Injects process_id and process_data if the target accepts **kwargs
    4. Executes and returns the result
    """
    # Look up process info via API by key
    url = f"{SettingsManager.API_URL}/handset/processes/by-key/{process_key}"
    headers = {'X-Handset-Token': client.handset_token}

    try:
        timeout = aiohttp.ClientTimeout(total=30)
        async with handset_session(timeout=timeout) as session:
            async with session.get(url, headers=headers) as resp:
                if resp.status != 200:
                    await client.alert(f"Sub-process with key '{process_key}' not found.")
                    return {"status": "error", "outputs": {}, "message": f"Process '{process_key}' not found"}
                process_data = await resp.json()
    except aiohttp.ClientError as e:
        await client.alert(f"Network error calling sub-process '{process_key}': {e}")
        return {"status": "error", "outputs": {}, "message": f"Network error: {e}"}
    except Exception as e:
        await client.alert(f"Error loading sub-process '{process_key}': {e}")
        return {"status": "error", "outputs": {}, "message": f"Error: {e}"}

    return await _execute_process(client, user, process_data, process_key, **kwargs)


@trace_process
async def _execute_process_install(client, user, install_data, identifier, **kwargs):
    """
    Executes an installed process (menu button). Settings come from the install,
    but the script/module comes from the underlying process definition.
    """
    process_data = install_data.get("process") or {}

    # 1. Settings are per-install
    install_id = install_data.get("id")
    if not install_id:
        await client.alert("Install is missing id.")
        return {"status": "error", "outputs": {}, "message": "Missing install_id"}
    sub_settings = SettingsManager(install_id, scope="install", auth_token=client.handset_token)

    # 2. Load the script module (definition points to disk)
    script_location = process_data.get('script_location')
    if not script_location:
        await client.alert(f"Install '{identifier}' has no script_location set on its process.")
        return {"status": "error", "outputs": {}, "message": "Missing script_location"}
    script_path = _resolve_process_path(script_location)

    # Use process_key for module name for stable sub-process linking
    module_key = process_data.get('process_key') or identifier.replace('/', '.')
    module_name = f"handset.process.{module_key}"

    module = _load_process_module(script_path, module_name)
    if module is None:
        await client.alert(f"Script not found: {script_path}")
        return {"status": "error", "outputs": {}, "message": "Script not found"}

    # 3. Call start() with injected ids/data when supported
    try:
        sig = inspect.signature(module.start)
        accepts_var_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())

        safe_kwargs = dict(kwargs or {})
        safe_kwargs.setdefault('install_id', install_id)
        safe_kwargs.setdefault('install_data', install_data)
        # Keep legacy naming: process_id/process_data refer to the definition
        safe_kwargs.setdefault('process_id', process_data.get('id'))
        safe_kwargs.setdefault('process_data', process_data)

        if accepts_var_kwargs:
            result = await module.start(client, user, sub_settings, **safe_kwargs)
        else:
            result = await module.start(client, user, sub_settings)

        if result is None:
            return {"status": "ok", "outputs": {}}
        if isinstance(result, dict):
            result.setdefault("status", "ok")
            result.setdefault("outputs", {})
            return result
        return {"status": "error", "outputs": {}, "message": f"Install '{identifier}' returned invalid result type."}
    except Exception as e:
        logging.getLogger(__name__).exception("Handset installation failed: %s", identifier)
        await client.alert(f"Error running install '{identifier}': {e}")
        return {"status": "error", "outputs": {}, "message": str(e)}


async def call_process_install(client, user, install_id, **kwargs):
    """
    Executes a process by install_id (menu button).
    """
    try:
        allowed_installs = await fetch_user_processes(client.handset_token)
    except Exception:
        await client.alert("Unable to verify access to this handset process. Please try again.")
        return {"status": "error", "outputs": {}, "message": "Unable to verify process access"}
    if not any(row.get('id') == install_id and row.get('active', True) for row in allowed_installs):
        await client.alert("This handset process is unavailable or you do not have permission to run it.")
        return {"status": "error", "outputs": {}, "message": "Process access denied"}

    url = f"{SettingsManager.API_URL}/handset/process-installs/{install_id}"
    headers = {'X-Handset-Token': client.handset_token}

    try:
        timeout = aiohttp.ClientTimeout(total=30)
        async with handset_session(timeout=timeout) as session:
            async with session.get(url, headers=headers) as resp:
                if resp.status != 200:
                    await client.alert(f"Install '{install_id}' not found.")
                    return {"status": "error", "outputs": {}, "message": "Install not found"}
                install_data = await resp.json()
    except aiohttp.ClientError as e:
        await client.alert(f"Network error loading install '{install_id}': {e}")
        return {"status": "error", "outputs": {}, "message": f"Network error: {e}"}
    except Exception as e:
        await client.alert(f"Error loading install '{install_id}': {e}")
        return {"status": "error", "outputs": {}, "message": f"Error: {e}"}

    if not install_data.get('active', True):
        await client.alert("This handset process has been disabled.")
        return {"status": "error", "outputs": {}, "message": "Process disabled"}

    identifier = install_data.get("menu_path") or install_data.get("display_name") or str(install_id)
    return await _execute_process_install(client, user, install_data, identifier, **kwargs)
