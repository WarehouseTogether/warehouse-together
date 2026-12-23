import aiohttp
from Handset_Server.diagnostic_http import handset_session
from urllib.parse import quote

from Handset.Common.Flows._api import build_headers, extract_data, response_error
from runtime_config import API_BASE_URL


def _normalize(value):
    return str(value or "").strip().upper()


def _container_location_error(container_id, expected_location_id, container):
    actual_location_id = str(container.get("location_id") or "").strip()
    is_empty = bool(container.get("is_empty"))

    if actual_location_id:
        return (
            f"Container {container_id} is already in {actual_location_id}. "
            f"Scan one already in {expected_location_id} or an empty container."
        )

    if not is_empty:
        return (
            f"Container {container_id} is not empty and does not have a single location. "
            f"Scan one already in {expected_location_id} or an empty container."
        )

    return None


async def _get_container(session, headers, container_id):
    safe_container_id = quote(str(container_id).strip(), safe="")
    async with session.get(
        f"{API_BASE_URL}/containers/{safe_container_id}",
        headers=headers,
    ) as resp:
        if resp.status == 200:
            payload = await resp.json()
            return extract_data(payload), None
        if resp.status == 404:
            return None, "Container not found"
        return None, await response_error(resp)


async def call(client, user=None, **kwargs):
    return await run(client, user=user, **kwargs)


async def run(
    client,
    user=None,
    *,
    prompt="Scan container",
    required_location_id=None,
    allow_create_if_missing=False,
    allow_if_empty=True,
    allow_back=True,
    back_option="back",
    additional_options=None,
    blank_message="Container cannot be blank.",
    session=None,
    headers=None,
):
    own_session = session is None
    if own_session:
        session = handset_session()

    headers = headers or build_headers(client)
    required_location_id = str(required_location_id or "").strip()

    try:
        while True:
            options = []
            if allow_back:
                options.append(back_option)
            options.extend(additional_options or [])
            options = options or None
            response = await client.handset_input(prompt, type="input", options=options)
            normalized_response = str(response).strip()
            if allow_back and normalized_response.lower() == str(back_option).lower():
                return {"status": "cancel", "outputs": {}}
            if normalized_response in (additional_options or []):
                return {"status": "option", "option": normalized_response, "outputs": {}}

            container_id = normalized_response
            if not container_id:
                await client.alert(blank_message)
                continue

            container, error = await _get_container(session, headers, container_id)
            if container is None:
                if allow_create_if_missing and (error or "").strip().lower() == "container not found":
                    return {
                        "status": "ok",
                        "outputs": {
                            "container": None,
                            "container_id": container_id,
                            "exists": False,
                            "location_id": None,
                            "is_empty": True,
                        },
                    }

                await client.alert(error or "Container not found")
                continue

            container_location_id = str(container.get("location_id") or "").strip()
            is_empty = bool(container.get("is_empty"))

            if required_location_id:
                location_matches = (
                    container_location_id
                    and _normalize(container_location_id) == _normalize(required_location_id)
                )
                empty_allowed = allow_if_empty and is_empty
                if not location_matches and not empty_allowed:
                    await client.alert(
                        _container_location_error(container_id, required_location_id, container)
                        or "Container is not valid for this location."
                    )
                    continue

            return {
                "status": "ok",
                "outputs": {
                    "container": container,
                    "container_id": container_id,
                    "exists": True,
                    "location_id": container_location_id or None,
                    "is_empty": is_empty,
                },
            }
    finally:
        if own_session:
            await session.close()
