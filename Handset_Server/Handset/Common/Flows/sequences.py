import aiohttp
from urllib.parse import quote

from Handset.Common.Flows._api import build_headers, extract_data, response_error
from runtime_config import API_BASE_URL


def _normalize(value):
    return str(value or "").strip()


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
