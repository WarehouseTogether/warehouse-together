import asyncio
from contextlib import asynccontextmanager
from uuid import uuid4

import aiohttp
import html
import re
from urllib.parse import quote
from runtime_config import API_BASE_URL


def build_headers(client=None, handset_token=None, include_content_type=False):
    headers = {"Accept": "application/json"}
    if include_content_type:
        headers["Content-Type"] = "application/json"

    token = handset_token
    if token is None and client is not None:
        token = getattr(client, "handset_token", None)

    if token:
        headers["X-Handset-Token"] = token
    return headers


@asynccontextmanager
async def post_stock(session, url, *, json, headers):
    """Retry a lost response once, keeping the same command key for both attempts."""
    headers = dict(headers)
    headers.setdefault("Idempotency-Key", uuid4().hex)
    for attempt in range(2):
        delivered = False
        try:
            async with session.post(url, json=json, headers=headers) as response:
                if isinstance(response, aiohttp.ClientResponse):
                    await response.read()
                delivered = True
                yield response
                return
        except (aiohttp.ClientError, asyncio.TimeoutError):
            if delivered or attempt:
                raise


def extract_data(payload):
    if isinstance(payload, dict):
        return payload.get("data", payload)
    return payload


def _friendly_api_error_message(message, status_code):
    normalized = re.sub(r"\s+", " ", str(message or "")).strip()
    if not normalized:
        return f"HTTP {status_code}"
    lowered = normalized.lower()
    if "requested url was not found" in lowered:
        return "Not found"
    if lowered in {"404 not found", "not found"}:
        return "Not found"
    return normalized[:200]


def _error_details(value):
    if isinstance(value, dict):
        # Structured entries (such as serial rejections) carry their own message.
        if isinstance(value.get("message"), str):
            return [value["message"]]
        return [message for item in value.values() for message in _error_details(item)]
    if isinstance(value, list):
        return [message for item in value for message in _error_details(item)]
    return [str(value)] if value else []


class ApiError(ValueError, RuntimeError):
    """A rejected API request: the operator-facing message plus the response body.

    It is a ValueError and a RuntimeError so existing ``except`` clauses for
    either keep working.
    """

    def __init__(self, message, *, status=None, payload=None):
        super().__init__(message)
        self.status = status
        self.payload = payload if isinstance(payload, dict) else {}

    @property
    def serial_errors(self):
        """``errors.serial_numbers`` entries, or ``None`` when the server sent none."""
        errors = self.payload.get("errors")
        entries = errors.get("serial_numbers") if isinstance(errors, dict) else None
        if isinstance(entries, list) and all(isinstance(entry, dict) for entry in entries):
            return entries
        return None


async def response_failure(resp):
    """An ``ApiError`` for a failed response, keeping the JSON body when there is one."""
    message = await response_error(resp)
    try:
        payload = await resp.json()
    except Exception:
        payload = None
    return ApiError(message, status=resp.status, payload=payload)


async def response_error(resp):
    try:
        payload = await resp.json()
        if isinstance(payload, dict):
            details = list(dict.fromkeys(_error_details(payload.get("errors"))))
            if details:
                return _friendly_api_error_message("; ".join(details), resp.status)
            if payload.get("message"):
                return _friendly_api_error_message(payload["message"], resp.status)
            if payload.get("error"):
                return _friendly_api_error_message(payload["error"], resp.status)
    except Exception:
        pass

    text = await resp.text()
    title_match = re.search(r"<title>\s*(.*?)\s*</title>", text or "", re.IGNORECASE | re.DOTALL)
    if title_match:
        title = re.sub(r"\s+", " ", html.unescape(title_match.group(1))).strip()
        if title:
            return _friendly_api_error_message(title, resp.status)
    return _friendly_api_error_message(text, resp.status) if text else f"HTTP {resp.status}"


async def lookup_product(session, headers, code, *, client=None):
    matches = {}
    page = 1
    while True:
        async with session.get(
            f"{API_BASE_URL}/products",
            params={"filter[code]": str(code).strip(), "include": "traceability", "page[number]": page},
            headers=headers,
        ) as resp:
            if resp.status == 404:
                return None, "Product not found"
            if resp.status != 200:
                return None, await response_error(resp)
            payload = await resp.json()
            rows = extract_data(payload)
            for product in rows if isinstance(rows, list) else []:
                if product.get("id"):
                    matches[str(product["id"])] = product
            total_pages = payload.get("meta", {}).get("page", {}).get("total_pages", 1)
            if page >= total_pages:
                break
            if not rows:
                return None, "Could not load all matching products. Scan again."
            page += 1
    if not matches:
        return None, "Product not found"
    if len(matches) == 1:
        return next(iter(matches.values())), None
    if client is None:
        return None, "Multiple products match this code. Select a product before continuing."

    # Use the standard handset choice dialog, including both SKU and description.
    choices = {
        f"{product_id} — {product.get('description') or product_id}": product
        for product_id, product in sorted(matches.items())
    }
    while True:
        response = await client.handset_input(
            "Multiple products match. Select the product scanned.",
            type="select",
            options=list(choices) + ["Scan again"],
        )
        choice = str(response or "").strip()
        if choice == "Scan again":
            return None, "Scan the product again."
        if choice in choices:
            return choices[choice], None
        await client.alert("Select one of the matching products.")


async def get_product(session, headers, product_id):
    async with session.get(
        f"{API_BASE_URL}/products/{product_id}",
        params={"include": "traceability"},
        headers=headers,
    ) as resp:
        if resp.status == 200:
            payload = await resp.json()
            return extract_data(payload), None
        if resp.status == 404:
            return None, "Product not found"
        return None, await response_error(resp)


async def list_product_uoms(session, headers, product_id):
    async with session.get(
        f"{API_BASE_URL}/products/{product_id}/uoms",
        headers=headers,
    ) as resp:
        if resp.status == 200:
            payload = await resp.json()
            rows = extract_data(payload)
            return rows if isinstance(rows, list) else [], None
        if resp.status == 404:
            return [], "Product not found"
        return [], await response_error(resp)


async def get_location(session, headers, location_id):
    async with session.get(
        f"{API_BASE_URL}/locations/{location_id}",
        headers=headers,
    ) as resp:
        if resp.status == 200:
            payload = await resp.json()
            return extract_data(payload), None
        if resp.status == 404:
            return None, "Location not found"
        return None, await response_error(resp)


async def get_container(session, headers, container_id):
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
