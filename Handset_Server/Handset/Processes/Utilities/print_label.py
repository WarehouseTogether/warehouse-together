"""Print existing label pages through the normal operational print queue."""

import asyncio
from datetime import date
from decimal import Decimal, InvalidOperation

import aiohttp
from Handset_Server.diagnostic_http import handset_session

from Handset.Common.Flows._api import build_headers, extract_data, response_error
from Handset.Common.Flows.operational_enquiries import choose, path_id, read, read_all
from runtime_config import API_BASE_URL

__name__ = "Print / Reprint Label"
__description__ = "Select a label, scan its values, choose a printer and queue a print or reprint."
__default_handset_path__ = "8. Other/3. Print or Reprint Label"
__category__ = "Utilities"
__default_roles__ = ['admin', 'operative', 'shift_manager', 'stock_control', 'superuser']
__version__ = "1.0.0"


def parameter_value(raw, definition):
    value = str(raw or "").strip()
    if not value and definition.get("default") is not None:
        value = str(definition["default"])
    if not value:
        raise ValueError("Enter or scan a value.")
    if any(char in value for char in "^~") or any(ord(char) < 32 for char in value):
        raise ValueError("Label values cannot contain printer commands or control characters.")
    kind = str(definition.get("type") or "string").lower()
    try:
        if kind in {"int", "integer"}:
            return int(value)
        if kind in {"float", "number", "decimal"}:
            number = Decimal(value)
            if not number.is_finite():
                raise ValueError("Enter a finite number.")
            # JSON numeric string retains precision; the page runtime applies its declared type.
            return str(number)
        if kind in {"bool", "boolean"}:
            if value.lower() not in {"true", "false", "yes", "no", "1", "0"}:
                raise ValueError("Enter Yes or No.")
            return value.lower() in {"true", "yes", "1"}
        if kind == "date":
            return date.fromisoformat(value).isoformat()
    except (ValueError, InvalidOperation) as exc:
        raise ValueError(f"Enter a valid {kind} value.") from exc
    return value


async def capture_parameters(client, session, headers, label):
    values = {}
    for key, definition in (label.get("parameters") or {}).items():
        definition = definition or {}
        title = definition.get("description") or key.replace("_", " ")
        default = definition.get("default")
        prompt = f"Scan or enter {title}" + (f"\nDefault: {default}" if default is not None and default != "" else "")
        while True:
            raw = str(await client.handset_input(prompt, type="input", options=["Back"]) or "")
            if raw.strip().lower() == "back":
                return None
            try:
                value = parameter_value(raw, definition)
                # These standard label identifiers refer to existing records. Printing never creates stock.
                resource = {"container_id": "containers", "location_id": "locations", "product_id": "products"}.get(key.lower())
                if resource:
                    await read(session, headers, f"/{resource}/{path_id(value)}")
                values[key] = value
                break
            except ValueError as exc:
                await client.alert(str(exc))
    return values


async def queue_label(session, headers, page_name, printer_id, params, copies):
    async with session.post(
        f"{API_BASE_URL}/print-jobs", headers=headers,
        json={"page_name": page_name, "params": params, "printer_id": printer_id, "copies": copies},
    ) as response:
        if response.status != 201:
            message = await response_error(response)
            if response.status >= 500:
                raise RuntimeError(message)
            raise ValueError(message)
        try:
            result = extract_data(await response.json())
            if not isinstance(result, dict) or not result.get("id"):
                raise ValueError("Missing job acknowledgement")
            return {**result, "job_id": result["id"]}
        except ValueError as exc:
            raise RuntimeError("Print job acknowledgement could not be read") from exc


async def print_one(client, session, headers, label, printers, max_copies):
    params = await capture_parameters(client, session, headers, label)
    if params is None:
        return
    printer = await choose(client, "Choose label printer", printers, lambda row: f"{row['code']} — {row.get('name') or ''}")
    if printer is None:
        return
    while True:
        raw = str(await client.handset_input(
            f"Number of copies (1–{max_copies})", type="input", options=["Back"], input_type="number", input_mode="numeric",
        ) or "").strip()
        if raw.lower() == "back":
            return
        try:
            copies = int(raw)
            if 1 <= copies <= max_copies:
                break
        except ValueError:
            pass
        await client.alert(f"Enter a whole number from 1 to {max_copies}.")
    descriptions = label.get("parameters") or {}
    summary = [label.get("title") or label["page_name"],
               *(f"{(descriptions.get(key) or {}).get('description') or key.replace('_', ' ').capitalize()}: {value}" for key, value in params.items()),
               f"Printer: {printer['code']}", f"Copies: {copies}"]
    answer = str(await client.handset_input("\n".join(summary), type="buttons", options=["Print", "Back"]) or "")
    if answer != "Print":
        return
    try:
        result = await queue_label(session, headers, label["page_name"], printer["id"], params, copies)
    except (RuntimeError, aiohttp.ClientError, asyncio.TimeoutError):
        await client.alert("Print result is unconfirmed. Check the print queue and printer before reprinting; the job may already exist.")
        return
    await client.alert(f"Label queued — job {result['job_id']}\nPrinter: {printer['code']} | Copies: {copies}\nCollect and check the printed label.", severity="info")


async def start(client, user, config, **kwargs):
    await client.title(__name__)
    allowed_labels = await config.get(
        "allowed_label_pages", "", "String",
        "Comma-separated label page names available here; blank lists all active label pages.",
    )
    max_copies = await config.get(
        "max_copies", 20, "Integer", "Maximum copies per confirmed print request.",
    )
    try:
        max_copies = int(max_copies)
        if max_copies < 1:
            raise ValueError()
    except (ValueError, TypeError):
        await client.alert("Configure max_copies as a positive whole number.")
        return {"status": "error", "outputs": {}}
    allowed = {name.strip() for name in str(allowed_labels or "").split(",") if name.strip()}
    headers = build_headers(client)
    async with handset_session(timeout=aiohttp.ClientTimeout(total=30)) as session:
        while True:
            try:
                labels = await read_all(session, headers, "/printables", {"filter[type]": "label", "filter[active]": "true"})
                labels = [row for row in labels if row.get("type") == "label" and (not allowed or row["page_name"] in allowed)]
                printers = await read_all(session, headers, "/printers", {"filter[kind]": "label", "filter[active]": "true"})
                if not labels or not printers:
                    await client.alert("No label templates or active label printers are available. Configure them before printing.")
                    return {"status": "error", "outputs": {}}
                label = await choose(client, "Choose label to print or reprint", labels,
                                     lambda row: f"{row.get('title') or row['page_name']} ({row['page_name']})")
                if label is None:
                    return {"status": "cancel", "outputs": {}}
                await print_one(client, session, headers, label, printers, max_copies)
            except (ValueError, aiohttp.ClientError, asyncio.TimeoutError) as exc:
                await client.alert(f"Printing unavailable: {str(exc) or 'Connection timed out'}.")
                return {"status": "error", "outputs": {}}
