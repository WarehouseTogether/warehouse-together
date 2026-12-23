import aiohttp
from Handset_Server.diagnostic_http import handset_session

from Handset.Common.Flows._api import build_headers, lookup_product


async def call(client, user=None, **kwargs):
    return await run(client, user=user, **kwargs)


async def run(
    client,
    user=None,
    *,
    prompt="Scan product",
    allow_back=True,
    back_option="back",
    additional_options=None,
    not_found_message="Product not found. Scan another product.",
    blank_message="Product code cannot be blank.",
    session=None,
    headers=None,
):
    own_session = session is None
    if own_session:
        session = handset_session()

    headers = headers or build_headers(client)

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

            code = normalized_response
            if not code:
                await client.alert(blank_message)
                continue

            product, error = await lookup_product(session, headers, code, client=client)
            if product is None:
                await client.alert(error or not_found_message)
                continue

            product_id = str(product.get("id") or "").strip()
            if not product_id:
                await client.alert("Product lookup returned no product id.")
                continue

            return {
                "status": "ok",
                "outputs": {
                    "product": product,
                    "product_id": product_id,
                    "scanned_code": code,
                },
            }
    finally:
        if own_session:
            await session.close()
