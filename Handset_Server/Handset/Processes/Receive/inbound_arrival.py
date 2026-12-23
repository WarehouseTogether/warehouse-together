"""Record physical arrival against an existing inbound delivery."""

import asyncio

import aiohttp
from Handset_Server.diagnostic_http import handset_session

from Handset.Common.Flows._api import build_headers, extract_data, response_error
from Handset.Common.Flows.operational_enquiries import path_id, read
from runtime_config import API_BASE_URL

__name__ = "Inbound Arrival"
__description__ = "Scan an inbound delivery and confirm its status as Arrived."
__default_handset_path__ = "1. Inbound/1. Receive/0. Inbound Arrival"
__category__ = "Receive"
__default_roles__ = ['admin', 'operative', 'shift_manager', 'stock_control', 'superuser']
__version__ = "1.0.0"

ARRIVAL_FROM = {"OPEN", "DUE"}


async def load_delivery(session, headers, reference):
    return extract_data(await read(session, headers, f"/inbound-shipments/{path_id(reference)}"))


async def mark_arrived(session, headers, shipment_id):
    async with session.patch(
        f"{API_BASE_URL}/inbound-shipments/{path_id(shipment_id)}", headers=headers, json={"status": "ARRIVED"},
    ) as response:
        if response.status != 200:
            raise ValueError(await response_error(response))
        return extract_data(await response.json())


async def confirm_arrival(client, session, headers, delivery):
    reference = delivery.get("reference") or delivery["id"]
    status = str(delivery.get("status") or "").upper()
    if status == "ARRIVED":
        await client.alert(f"Delivery {reference} is already Arrived.", severity="info")
        return
    if status not in ARRIVAL_FROM:
        await client.alert(f"Delivery {reference} is {status or 'in an unknown status'} and cannot be marked Arrived here.")
        return
    slot = (delivery.get("receiving_slot") or {}).get("name") or delivery.get("receiving_slot_id") or "Not assigned"
    prompt = f"Delivery: {reference}\nStatus: {status}\nReceiving slot: {slot}\nMark this delivery Arrived?"
    answer = str(await client.handset_input(prompt, type="buttons", options=["Confirm arrival", "Back"]) or "")
    if answer != "Confirm arrival":
        return
    current = await load_delivery(session, headers, delivery["id"])
    if current.get("status") != delivery.get("status"):
        await client.alert("Delivery status changed. Scan it again to review its current status.")
        return
    try:
        updated = await mark_arrived(session, headers, delivery["id"])
    except (ValueError, aiohttp.ClientError, asyncio.TimeoutError) as exc:
        # Never replay a state change blindly after a lost response.
        try:
            updated = await load_delivery(session, headers, delivery["id"])
        except (ValueError, aiohttp.ClientError, asyncio.TimeoutError):
            await client.alert(f"Arrival result for {reference} is unconfirmed. Check the delivery status before trying again.")
            return
        if updated.get("status") != "ARRIVED":
            await client.alert(f"Arrival was not confirmed for {reference}. Current status: {updated.get('status')}. {str(exc) or 'Connection timed out'}. Check the delivery before trying again.")
            return
    if updated.get("status") != "ARRIVED":
        await client.alert(f"Arrival was not confirmed for {reference}. Check its current status.")
        return
    await client.alert(f"Delivery {reference} is Arrived.", severity="info")
    await client.refresh_desktop_ui()


async def start(client, user, config, **kwargs):
    await client.title(__name__)
    headers = build_headers(client)
    async with handset_session(timeout=aiohttp.ClientTimeout(total=30)) as session:
        while True:
            code = str(await client.handset_input("Scan inbound delivery reference or ID", type="input", options=["Back"]) or "").strip()
            if code.lower() == "back":
                return {"status": "cancel", "outputs": {}}
            if not code:
                continue
            try:
                delivery = await load_delivery(session, headers, code)
                await confirm_arrival(client, session, headers, delivery)
            except (ValueError, aiohttp.ClientError, asyncio.TimeoutError) as exc:
                await client.alert(f"Delivery could not be loaded: {str(exc) or 'Connection timed out'}.")
