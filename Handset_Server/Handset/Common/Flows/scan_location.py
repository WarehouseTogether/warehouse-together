import aiohttp
from Handset_Server.diagnostic_http import handset_session

from Handset.Common.Flows._api import build_headers, get_location


def _normalize(value):
    return str(value or "").strip().upper()


async def call(client, user=None, **kwargs):
    return await run(client, user=user, **kwargs)


async def run(
    client,
    user=None,
    *,
    prompt="Scan location",
    expected_location_id=None,
    allow_back=True,
    back_option="back",
    session=None,
    headers=None,
):
    own_session = session is None
    if own_session:
        session = handset_session()

    headers = headers or build_headers(client)
    expected_location_id = str(expected_location_id or "").strip()

    try:
        while True:
            options = [back_option] if allow_back else None
            response = await client.handset_input(prompt, type="input", options=options)
            if allow_back and str(response).strip().lower() == str(back_option).lower():
                return {"status": "cancel", "outputs": {}}

            location_id = str(response or "").strip()
            if not location_id:
                await client.alert("Location cannot be blank.")
                continue

            if expected_location_id and _normalize(location_id) != _normalize(expected_location_id):
                await client.alert(f"Incorrect location scanned. Expected {expected_location_id}.")
                continue

            location, error = await get_location(session, headers, location_id)
            if location is None:
                await client.alert(error or "Location not found")
                continue

            return {
                "status": "ok",
                "outputs": {
                    "location": location,
                    "location_id": location_id,
                },
            }
    finally:
        if own_session:
            await session.close()
