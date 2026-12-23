from urllib.parse import quote

from Handset.Common.Flows._api import build_headers, extract_data, response_error
from runtime_config import API_BASE_URL


def _normalize(value):
    return str(value or "").strip()


def journey_label(journey):
    journey = journey or {}
    reference = _normalize(journey.get("reference")) or "(no reference)"
    journey_id = _normalize(journey.get("id")) or "(no id)"
    status = _normalize(journey.get("status")) or "UNKNOWN"
    return f"{reference} [{journey_id}] ({status})"


def loading_prompt(journey):
    journey = journey or {}
    sequence = journey.get("next_delivery_sequence")
    sequence_label = sequence if sequence is not None else "complete"
    expected = []
    for shipment in journey.get("shipments") or []:
        if shipment.get("delivery_sequence") != sequence:
            continue
        for container in shipment.get("planned_containers") or []:
            if not container.get("loaded"):
                expected.append(str(container.get("id")))
    expected_label = ", ".join(expected[:4]) or "none"
    if len(expected) > 4:
        expected_label += f" (+{len(expected) - 4})"
    return (
        f"{journey_label(journey)}\n"
        f"Dock: {journey.get('dock_location_id') or 'unassigned'}\n"
        f"Next delivery sequence: {sequence_label}\n"
        f"Expected: {expected_label}\n"
        f"Loaded: {journey.get('loaded_container_count', 0)}/"
        f"{journey.get('planned_container_count', 0)}\n"
        "Scan root container"
    )


async def get_journey(session, headers, journey_id):
    safe_id = quote(_normalize(journey_id), safe="")
    async with session.get(f"{API_BASE_URL}/journeys/{safe_id}", headers=headers) as response:
        if response.status == 200:
            return extract_data(await response.json()), None
        return None, await response_error(response)


async def resolve_journey(session, headers, identifier, *, allow_reference_lookup=True):
    normalized = _normalize(identifier)
    if not normalized:
        return None, "Journey id cannot be blank"
    journey, error = await get_journey(session, headers, normalized)
    if journey is not None or not allow_reference_lookup:
        return journey, error

    params = {"filter[reference]": normalized, "page[size]": 25}
    async with session.get(f"{API_BASE_URL}/journeys", headers=headers, params=params) as response:
        if response.status != 200:
            return None, await response_error(response)
        payload = await response.json()
        rows = payload.get("data", []) if isinstance(payload, dict) else []
        exact = [
            row for row in rows
            if _normalize(row.get("reference")).upper() == normalized.upper()
        ]
        if not exact:
            return None, f"Journey '{normalized}' not found"
        return exact[0], None


async def transition_journey(session, headers, journey_id, action, **values):
    safe_id = quote(_normalize(journey_id), safe="")
    payload = {"action": action, **values}
    async with session.post(
        f"{API_BASE_URL}/journeys/{safe_id}/transitions",
        headers=headers,
        json=payload,
    ) as response:
        if response.status == 200:
            return extract_data(await response.json()), None
        return None, await response_error(response)


async def move_journey_container(session, headers, journey_id, action, container_id, **values):
    safe_id = quote(_normalize(journey_id), safe="")
    payload = {"action": action, "container_id": container_id, **values}
    async with session.post(
        f"{API_BASE_URL}/journeys/{safe_id}/container-movements",
        headers=headers,
        json=payload,
    ) as response:
        if response.status == 200:
            return extract_data(await response.json()), None
        return None, await response_error(response)


def api_headers(client, *, include_content_type=False):
    return build_headers(client=client, include_content_type=include_content_type)
