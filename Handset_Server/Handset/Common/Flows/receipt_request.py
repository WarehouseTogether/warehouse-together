"""Retry one receipt briefly with one key, without persisting pending work."""

import asyncio
import json
from uuid import uuid4

import aiohttp
from Handset_Server.diagnostic_http import handset_session

from runtime_config import API_BASE_URL
from Handset.Common.Flows._api import build_headers, response_error, response_failure


async def submit_receipt(handset_token, payload, *, user_id):
    if not handset_token or user_id is None:
        raise ValueError("Sign in before receiving stock.")
    headers = build_headers(handset_token=handset_token, include_content_type=True)
    headers["Idempotency-Key"] = str(uuid4())
    confirmation_error = "Receipt confirmation was not received."
    last_error = confirmation_error
    async with handset_session(timeout=aiohttp.ClientTimeout(total=10)) as session:
        for attempt in range(3):
            try:
                async with session.post(f"{API_BASE_URL}/receipts", json=payload, headers=headers) as response:
                    if response.status == 201:
                        result = await response.json()
                        if isinstance(result, dict) and isinstance(result.get("data"), list):
                            return result
                        last_error = confirmation_error
                    else:
                        if response.status < 500:
                            # Keeps the body, so serial rejections can name the scan.
                            raise await response_failure(response)
                        last_error = await response_error(response)
            except (aiohttp.ClientError, asyncio.TimeoutError, json.JSONDecodeError, UnicodeDecodeError):
                last_error = confirmation_error
            if attempt < 2:
                await asyncio.sleep(0.25 * (attempt + 1))
    raise ValueError(last_error)
