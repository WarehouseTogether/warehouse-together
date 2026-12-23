import aiohttp
from Handset_Server.diagnostic_http import handset_session

from Handset.Common.Flows._api import build_headers, extract_data, response_error
from runtime_config import API_BASE_URL


def _normalize_text(value):
    text = str(value or "").strip()
    return text or None


async def _list_active_owners(session, headers, client_id):
    rows = []
    page_number = 1

    while True:
        async with session.get(
            f"{API_BASE_URL}/owners",
            params={
                "filter[client_id]": client_id,
                "filter[active]": "true",
                "page[number]": page_number,
                "page[size]": 100,
            },
            headers=headers,
        ) as response:
            if response.status != 200:
                raise ValueError(await response_error(response))
            payload = await response.json()

        data = extract_data(payload)
        if not isinstance(data, list):
            raise ValueError("Owner lookup returned an unexpected payload")

        rows.extend(owner for owner in data if isinstance(owner, dict))
        meta = payload.get("meta") if isinstance(payload, dict) else {}
        page = meta.get("page") if isinstance(meta, dict) else {}
        if int(page.get("number") or page_number) >= int(page.get("total_pages") or 1):
            break
        page_number += 1

    return rows


async def call(client, user=None, **kwargs):
    return await run(client, user=user, **kwargs)


async def run(
    client,
    user=None,
    *,
    product,
    default_owner_id=None,
    always_prompt_owner=False,
    back_option="back",
    session=None,
    headers=None,
):
    if not isinstance(product, dict):
        raise ValueError("Product lookup did not return owner information")

    client_id = _normalize_text(product.get("client_id"))
    if client_id is None:
        raise ValueError("Selected product does not have a client_id; owner cannot be resolved")

    own_session = session is None
    if own_session:
        session = handset_session()

    headers = headers or build_headers(client)

    try:
        active_owners = await _list_active_owners(session, headers, client_id)
    finally:
        if own_session:
            await session.close()

    if not active_owners:
        raise ValueError(f"No active owners configured for client {client_id}")

    owner_by_id = {
        str(owner.get("id") or "").strip(): owner
        for owner in active_owners
        if _normalize_text(owner.get("id")) is not None
    }
    owner_ids = sorted(owner_id for owner_id in owner_by_id.keys() if owner_id)
    normalized_default_owner_id = _normalize_text(default_owner_id)

    if normalized_default_owner_id and not always_prompt_owner:
        if normalized_default_owner_id in owner_by_id:
            return {
                "status": "ok",
                "outputs": {"owner_id": normalized_default_owner_id, "prompted": False},
            }
        await client.alert(
            f"Configured default owner '{normalized_default_owner_id}' is not active for client {client_id}. "
            "Choose an owner manually."
        )

    if len(owner_ids) == 1 and not always_prompt_owner:
        return {"status": "ok", "outputs": {"owner_id": owner_ids[0], "prompted": False}}

    while True:
        if len(owner_ids) <= 10:
            response = await client.handset_input(
                "Select Owner",
                type="select",
                options=owner_ids + [back_option],
            )
        else:
            response = await client.handset_input(
                "Enter Owner ID",
                type="input",
                options=[back_option],
            )

        choice = str(response or "").strip()
        if choice.lower() == str(back_option).lower():
            return {"status": "cancel", "outputs": {}}
        if choice in owner_by_id:
            return {"status": "ok", "outputs": {"owner_id": choice, "prompted": True}}

        await client.alert(f"Owner '{choice}' is not active for client {client_id}.")
