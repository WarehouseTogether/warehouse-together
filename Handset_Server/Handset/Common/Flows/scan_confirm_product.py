import aiohttp
from Handset_Server.diagnostic_http import handset_session

from Handset.Common.Flows._api import build_headers, lookup_product


def _normalize(value):
    return str(value or "").strip().upper()


async def call(client, user=None, **kwargs):
    return await run(client, user=user, **kwargs)


async def run(
    client,
    user=None,
    *,
    expected_product_id,
    prompt=None,
    allow_back=True,
    back_option="back",
    session=None,
    headers=None,
):
    expected_product_id = str(expected_product_id or "").strip()
    if not expected_product_id:
        raise ValueError("expected_product_id is required")

    own_session = session is None
    if own_session:
        session = handset_session()

    headers = headers or build_headers(client)
    prompt = prompt or f"Scan Product ({expected_product_id})"

    try:
        while True:
            options = [back_option] if allow_back else None
            response = await client.handset_input(prompt, type="input", options=options)
            if allow_back and str(response).strip().lower() == str(back_option).lower():
                return {"status": "cancel", "outputs": {}}

            code = str(response or "").strip()
            if not code:
                await client.alert("Product code cannot be blank.")
                continue

            product, error = await lookup_product(session, headers, code, client=client)
            if product is None:
                await client.alert(error or "Product not found")
                continue

            product_id = str(product.get("id") or "").strip()
            if _normalize(product_id) != _normalize(expected_product_id):
                await client.alert(f"Incorrect product scanned. Expected {expected_product_id}.")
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
