import aiohttp
from urllib.parse import quote

from Handset.Common.Flows._api import build_headers, extract_data, response_error
from runtime_config import API_BASE_URL


def _normalize(value):
    return str(value or "").strip()


def _normalize_upper(value):
    return _normalize(value).upper()


def _shipment_lookup_message(identifier):
    return f"Outbound shipment '{identifier}' not found"


def shipment_summary(shipment):
    shipment = shipment or {}
    lines = shipment.get("lines") or []

    container_ids = set()
    open_line_count = 0
    open_quantity = 0

    for line in lines:
        root_container_id = _normalize(line.get("root_container_id_snapshot"))
        source_container_id = _normalize(line.get("source_container_id_snapshot"))
        container_id = root_container_id or source_container_id
        if container_id:
            container_ids.add(container_id.upper())
        if _normalize_upper(line.get("status")) == "OPEN":
            open_line_count += 1
            open_quantity += int(line.get("quantity") or 0)

    return {
        "container_ids": container_ids,
        "container_count": len(container_ids),
        "open_line_count": open_line_count,
        "open_quantity": open_quantity,
        "total_line_count": len(lines),
    }


def shipment_label(shipment):
    shipment = shipment or {}
    reference = _normalize(shipment.get("reference")) or "(no reference)"
    shipment_id = _normalize(shipment.get("id")) or "(no id)"
    status = _normalize(shipment.get("status")) or "UNKNOWN"
    return f"{reference} [{shipment_id}] ({status})"


async def get_outbound_shipment(session, headers, shipment_id):
    safe_shipment_id = quote(_normalize(shipment_id), safe="")
    async with session.get(
        f"{API_BASE_URL}/outbound-shipments/{safe_shipment_id}",
        headers=headers,
    ) as resp:
        if resp.status == 200:
            payload = await resp.json()
            return extract_data(payload), None
        if resp.status == 404:
            return None, _shipment_lookup_message(shipment_id)
        return None, await response_error(resp)


async def find_outbound_shipment_by_reference(
    session,
    headers,
    reference,
    *,
    require_open=False,
):
    normalized_reference = _normalize(reference)
    params = {
        "filter[reference]": normalized_reference,
        "include": "lines",
        "page[size]": 25,
    }
    async with session.get(
        f"{API_BASE_URL}/outbound-shipments",
        headers=headers,
        params=params,
    ) as resp:
        if resp.status != 200:
            return None, await response_error(resp)

        payload = await resp.json()
        rows = payload.get("data", []) if isinstance(payload, dict) else payload
        if not isinstance(rows, list):
            return None, "Invalid outbound shipment response"

        exact_matches = [
            row for row in rows
            if _normalize_upper(row.get("reference")) == normalized_reference.upper()
        ]
        if not exact_matches:
            return None, _shipment_lookup_message(reference)

        shipment = exact_matches[0]
        if require_open and _normalize_upper(shipment.get("status")) != "OPEN":
            return None, f"Outbound shipment is not open (status={shipment.get('status')})"
        return shipment, None


async def resolve_outbound_shipment(
    session,
    headers,
    identifier,
    *,
    require_open=False,
    allow_reference_lookup=True,
):
    normalized_identifier = _normalize(identifier)
    if not normalized_identifier:
        return None, "Shipment id cannot be blank"

    shipment, error = await get_outbound_shipment(session, headers, normalized_identifier)
    if shipment is not None:
        if require_open and _normalize_upper(shipment.get("status")) != "OPEN":
            return None, f"Outbound shipment is not open (status={shipment.get('status')})"
        return shipment, None

    if not allow_reference_lookup:
        return None, error or _shipment_lookup_message(identifier)

    return await find_outbound_shipment_by_reference(
        session,
        headers,
        normalized_identifier,
        require_open=require_open,
    )


async def create_outbound_shipment(session, headers, payload):
    async with session.post(
        f"{API_BASE_URL}/outbound-shipments",
        headers=headers,
        json=payload,
    ) as resp:
        if resp.status in (200, 201):
            response_payload = await resp.json()
            return extract_data(response_payload), None
        return None, await response_error(resp)


async def add_containers_to_outbound_shipment(
    session,
    headers,
    shipment_id,
    *,
    container_ids,
    strict=True,
):
    safe_shipment_id = quote(_normalize(shipment_id), safe="")
    async with session.post(
        f"{API_BASE_URL}/outbound-shipments/{safe_shipment_id}/lines",
        headers=headers,
        json={"container_ids": list(container_ids), "strict": bool(strict)},
    ) as resp:
        if resp.status == 200:
            payload = await resp.json()
            return extract_data(payload), None
        return None, await response_error(resp)


async def ship_outbound_shipment(session, headers, shipment_id, *, tracking_reference=None):
    safe_shipment_id = quote(_normalize(shipment_id), safe="")
    payload = {}
    normalized_tracking_reference = _normalize(tracking_reference)
    if normalized_tracking_reference:
        payload["tracking_reference"] = normalized_tracking_reference

    async with session.post(
        f"{API_BASE_URL}/outbound-shipments/{safe_shipment_id}/ship",
        headers=headers,
        json=payload,
    ) as resp:
        if resp.status == 200:
            response_payload = await resp.json()
            return extract_data(response_payload), None
        return None, await response_error(resp)


async def get_next_sequence_value(session, headers, sequence_code):
    normalized_sequence_code = _normalize(sequence_code)
    if not normalized_sequence_code:
        return None, "Sequence code cannot be blank"

    safe_sequence_code = quote(normalized_sequence_code, safe="")
    async with session.post(
        f"{API_BASE_URL}/sequences/{safe_sequence_code}/next",
        headers=headers,
        json={"count": 1, "format": True},
    ) as resp:
        if resp.status != 200:
            return None, await response_error(resp)

        payload = await resp.json()
        data = extract_data(payload)
        formatted = data.get("formatted") if isinstance(data, dict) else None
        values = data.get("values") if isinstance(data, dict) else None

        if isinstance(formatted, list) and formatted:
            return _normalize(formatted[0]), None
        if isinstance(values, list) and values:
            return str(values[0]), None
        return None, "Sequence did not return a value"


def api_headers(client, *, include_content_type=False):
    return build_headers(client=client, include_content_type=include_content_type)
