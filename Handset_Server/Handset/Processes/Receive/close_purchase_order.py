"""Standalone PO closure and the shared continuation from receiving."""

from datetime import datetime, timezone
from urllib.parse import quote

import asyncio
import aiohttp
from Handset_Server.diagnostic_http import handset_session

from Handset.Common.Flows._api import build_headers, extract_data, response_error
from runtime_config import API_BASE_URL

__version__ = "1.0.0"
__description__ = "Confirm and close a purchase order"
__name__ = "Close Purchase Order"
__default_handset_path__ = "1. Receive/5. Close Purchase Order"


def fully_received(order):
    """Use server totals for every line; missing totals must never imply completion."""
    lines = order.get("lines") or []
    try:
        return bool(lines) and all(
            line.get("expected_quantity") is not None
            and line.get("received_quantity") is not None
            and int(line["received_quantity"]) >= int(line["expected_quantity"])
            for line in lines
        )
    except (TypeError, ValueError):
        return False


async def load_purchase_order(reference, token):
    async with handset_session() as session:
        async with session.get(
            f"{API_BASE_URL}/inbound-orders/{quote(str(reference).strip(), safe='')}",
            headers=build_headers(handset_token=token),
        ) as response:
            if response.status != 200:
                raise ValueError(await response_error(response))
            order = extract_data(await response.json())
            if str(order.get("type") or "").upper() != "PURCHASE_ORDER":
                raise ValueError(f"PO {reference} was not found.")
            return order


async def close_order(reference, token):
    async with handset_session() as session:
        async with session.patch(
            f"{API_BASE_URL}/inbound-orders/{quote(str(reference).strip(), safe='')}",
            json={"status": "CLOSED", "closure_date": datetime.now(timezone.utc).isoformat()},
            headers=build_headers(handset_token=token, include_content_type=True),
        ) as response:
            if response.status != 200:
                raise ValueError(await response_error(response))
            order = extract_data(await response.json())
            if str(order.get("status") or "").upper() != "CLOSED":
                raise ValueError("PO closure was not confirmed. Check the PO before trying again.")


async def confirm_close(client, order, *, require_fully_received=False):
    reference = order["id"]
    if str(order.get("status") or "").upper() in {"CLOSED", "CANCELLED"}:
        await client.alert(f"PO {reference} is already {order['status'].lower()}.")
        return False
    warning = "" if fully_received(order) else "This PO still has outstanding or unconfirmed quantities.\n"
    answer = await client.handset_input(
        f"{warning}Would you like to close PO {reference}?",
        type="buttons",
        options=["Yes", "No"],
    )
    if str(answer).strip().lower() not in {"yes", "y"}:
        return False

    # Re-read after the operator's decision in case another receiver changed it.
    current = await load_purchase_order(reference, client.handset_token)
    status = str(current.get("status") or "").upper()
    if status in {"CLOSED", "CANCELLED"}:
        await client.alert(f"PO {reference} is already {status.lower()}.")
        return status == "CLOSED"
    if require_fully_received and not fully_received(current):
        await client.alert(f"PO {reference} now has outstanding or unconfirmed quantities. It has been left open.")
        return False
    await close_order(reference, client.handset_token)
    await client.refresh_desktop_ui()
    await client.alert(f"PO {reference} closed.", severity="info")
    return True


async def offer_after_receipt(client, reference):
    """Failure here must never send the operator back to submit a confirmed receipt."""
    try:
        order = await load_purchase_order(reference, client.handset_token)
        if str(order.get("status") or "").upper() in {"CLOSED", "CANCELLED"}:
            return True
        if not fully_received(order):
            return False
        await confirm_close(client, order, require_fully_received=True)
        return True
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
        await client.alert(f"Receipt recorded, but PO closure could not be checked or confirmed: {exc}. Use Close Purchase Order to check it.")
        return True


async def start(client, user, config):
    await client.title(__name__)
    while True:
        reference = await client.handset_input("Enter or Scan PO Reference", type="input", options=["back"])
        if str(reference).strip().lower() == "back":
            return
        if not str(reference or "").strip():
            continue
        try:
            order = await load_purchase_order(reference, client.handset_token)
            await confirm_close(client, order)
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
            await client.alert(f"PO closure could not be confirmed: {exc}. Check the PO before trying again.")
