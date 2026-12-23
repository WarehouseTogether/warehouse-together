import aiohttp
from Handset_Server.diagnostic_http import handset_session

from Handset.Common.Flows._api import build_headers, extract_data, response_error
from runtime_config import API_BASE_URL


def _normalize(value):
    return str(value or "").strip()


async def call(client, user=None, **kwargs):
    return await run(client, user=user, **kwargs)


async def run(
    client,
    user=None,
    *,
    template_name,
    params=None,
    prompt="Scan label printer",
    copies=1,
    priority=0,
    allow_back=True,
    back_option="back",
    blank_message="Printer code cannot be blank.",
    session=None,
    headers=None,
):
    template_name = _normalize(template_name)
    if not template_name:
        return {"status": "error", "message": "Label template is not configured.", "outputs": {}}

    own_session = session is None
    if own_session:
        session = handset_session()

    headers = headers or build_headers(client, include_content_type=True)

    try:
        while True:
            options = [back_option] if allow_back else None
            response = await client.handset_input(prompt, type="input", options=options)
            if allow_back and _normalize(response).lower() == _normalize(back_option).lower():
                return {"status": "cancel", "outputs": {}}

            printer_code = _normalize(response)
            if not printer_code:
                await client.alert(blank_message)
                continue

            payload = {
                "page_name": template_name,
                "printer_code": printer_code,
                "params": params or {},
                "copies": copies,
                "priority": priority,
            }
            async with session.post(
                f"{API_BASE_URL}/print-jobs",
                headers=headers,
                json=payload,
            ) as resp:
                if resp.status == 201:
                    response_payload = await resp.json()
                    data = extract_data(response_payload)
                    return {
                        "status": "ok",
                        "outputs": {
                            "printer_code": printer_code,
                            "job": data,
                            "job_id": data.get("id") if isinstance(data, dict) else None,
                        },
                    }

                await client.alert(await response_error(resp))
    finally:
        if own_session:
            await session.close()
