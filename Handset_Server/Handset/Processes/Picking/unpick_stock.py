"""Put picked or packed stock back in a location and free it from its order."""

import asyncio

import aiohttp
import SettingsManager
from Handset_Server.diagnostic_http import handset_session
from Handset.Common.Flows._api import build_headers, extract_data, post_stock, response_error
from Handset.Common.Flows.enter_product_qty import call as enter_product_qty
from Handset.Common.Flows.operational_enquiries import choose
from Handset.Common.Flows.scan_container import call as scan_container
from Handset.Common.Flows.scan_location import call as scan_location
from Handset.Common.Flows.scan_product import call as scan_product
from runtime_config import API_BASE_URL

__name__ = "Unpick Stock"
__description__ = "Return picked or packed stock to a location and free it from its order"
__default_handset_path__ = "3. Pick/Unpick Stock"
__category__ = "Picking"
# Taking stock off an order is a stock-control decision, like deallocating it.
__default_roles__ = ['admin', 'shift_manager', 'stock_control', 'superuser']
__version__ = "1.0.0"

ASK = "ASK"
LOOSE_STOCK = "Loose stock"
DEMAND_LABELS = {
    "HOLD": "Hold order line",
    "REALLOCATE": "Pick again",
    "CANCEL": "Cancel quantity",
}


def order_line_result(result):
    """What the server did with the order line, which can differ from what was asked."""
    if result.get("held_orderline_ids"):
        return "The order line is on hold."
    if result.get("requeued_orderline_ids"):
        return "The order line will be picked again when stock is available."
    if result.get("accepted_shortages"):
        return "The order quantity was reduced."
    return "Nothing more will be picked for this order line."


async def load_picked_stock(session, headers, scope):
    async with session.get(f"{API_BASE_URL}/allocations/committed", params=scope, headers=headers) as response:
        if response.status != 200:
            raise ValueError(await response_error(response))
        return extract_data(await response.json()) or []


def line_label(line):
    parts = [f"Order {line.get('order_id') or 'none'}", f"Qty {line['quantity']}"]
    if line.get("serial_number"):
        parts.append(f"Serial {line['serial_number']}")
    if line.get("lot_code"):
        parts.append(f"Lot {line['lot_code']}")
    if line.get("expiry_date"):
        parts.append(f"Exp {line['expiry_date']}")
    if line.get("container_id"):
        parts.append(line["container_id"])
    return " | ".join(parts)


async def choose_line(client, product_id, lines):
    """The pick line to put back: the only one, the scanned serial's, or the operator's choice."""
    if len(lines) == 1:
        return lines[0]
    if all(line.get("serial_number") for line in lines):
        by_serial = {line["serial_number"].strip().upper(): line for line in lines}
        while True:
            answer = str(await client.handset_input(
                f"Scan the serial to unpick\n{product_id}", type="input", options=["back"],
            ) or "").strip()
            if answer.lower() == "back":
                return None
            if answer.upper() in by_serial:
                return by_serial[answer.upper()]
            await client.alert(f"Serial {answer or '(blank)'} is not picked here.")
    return await choose(client, f"Which order is this stock coming off?\n{product_id}", lines, line_label)


async def choose_quantity(client, user, line, session, headers):
    if int(line["quantity"]) == 1:
        return 1
    while True:
        result = await enter_product_qty(
            client, user, product_id=line["product_id"],
            prompt=f"Quantity to unpick (max {line['quantity']})", session=session, headers=headers,
        )
        if result["status"] == "error":
            await client.alert(result["message"])
            return None
        if result["status"] != "ok":
            return None
        quantity = result["outputs"]["base_qty"]
        if quantity <= int(line["quantity"]):
            return quantity
        await client.alert(f"Only {line['quantity']} picked for this order.")


async def choose_demand_action(client, configured, line):
    if configured != ASK:
        return configured
    by_label = {label: action for action, label in DEMAND_LABELS.items()}
    while True:
        answer = await client.handset_input(
            f"What should happen to order {line.get('order_id') or '(none)'}?",
            type="buttons", options=[*by_label, "back"],
        )
        if answer is None or str(answer).strip().lower() == "back":
            return None
        if answer in by_label:
            return by_label[answer]


async def unpick_line(client, user, line, configured_action, session, headers):
    """Quantity, destination, confirm, post. Returns True when stock was put back."""
    if line.get("open_shipment_id"):
        await client.alert(f"This stock is on open shipment {line['open_shipment_id']}. Remove it from the shipment first.")
        return False
    quantity = await choose_quantity(client, user, line, session, headers)
    if quantity is None:
        return False
    destination = await scan_location(
        client, user, prompt=f"Put {quantity} x {line['product_id']} away\nScan the return location",
        session=session, headers=headers,
    )
    if destination["status"] != "ok":
        return False
    location_id = str(destination["outputs"]["location"].get("id") or destination["outputs"]["location_id"])
    action = await choose_demand_action(client, configured_action, line)
    if action is None:
        return False
    answer = await client.handset_input(
        f"Unpick {quantity} x {line['product_id']}\n"
        f"Order: {line.get('order_id') or 'none'}\n"
        f"From: {line.get('container_id') or line['location_id']}\n"
        f"To: {location_id}\n"
        f"Order line: {DEMAND_LABELS[action]}",
        type="buttons", options=["Confirm", "back"],
    )
    if answer != "Confirm":
        return False
    try:
        async with post_stock(
            session, f"{API_BASE_URL}/allocations/{line['allocation_id']}/unpick",
            json={"quantity": quantity, "to_location_id": location_id, "demand_action": action,
                  "reason": "Handset unpick"},
            headers=headers,
        ) as response:
            error = None if response.status == 200 else await response_error(response)
            result = {} if error else extract_data(await response.json()) or {}
    except (aiohttp.ClientError, asyncio.TimeoutError):
        # The caller reloads the picked stock, which shows whether it was saved.
        error = "No reply from the server. Check the remaining picked quantity before trying again."
    if error:
        await client.alert(error)
        return False
    await client.refresh_desktop_ui()
    await client.alert(f"{quantity} x {line['product_id']} returned to {location_id}.\n{order_line_result(result)}",
                       severity="info")
    return True


async def choose_source(client, user, session, headers):
    """The tote, carton or location holding the picked stock, as an API filter."""
    container = await scan_container(
        client, user, prompt="Scan the tote or carton to unpick",
        additional_options=[LOOSE_STOCK], session=session, headers=headers,
    )
    if container["status"] == "ok":
        record = container["outputs"]["container"]
        return {"container_id": str(record.get("id") or container["outputs"]["container_id"])}
    if container["status"] != "option":
        return None
    location = await scan_location(
        client, user, prompt="Scan the location of the loose picked stock", session=session, headers=headers,
    )
    if location["status"] != "ok":
        return {}
    record = location["outputs"]["location"]
    return {"location_id": str(record.get("id") or location["outputs"]["location_id"])}


async def start(client, user, config: SettingsManager):
    await client.title("Unpick Stock")
    configured_action = await config.get(
        "order_line_action",
        default="HOLD",
        type="String",
        options=["HOLD", "REALLOCATE", "CANCEL", ASK],
        description=(
            "What happens to the order line after an unpick: HOLD it for a supervisor, REALLOCATE it to be "
            "picked again, CANCEL the quantity, or ASK the operator each time."
        ),
    )
    configured_action = str(configured_action or "HOLD").strip().upper()
    if configured_action not in {*DEMAND_LABELS, ASK}:
        await client.alert(f"Unknown order_line_action setting: {configured_action}")
        return {"status": "error", "outputs": {}}

    headers = build_headers(client, include_content_type=True)
    unpicked = 0
    async with handset_session() as session:
        while True:
            source = await choose_source(client, user, session, headers)
            if source is None:
                return {"status": "ok", "outputs": {"unpicked_lines": unpicked}}
            if not source:
                continue
            source_id = next(iter(source.values()))
            while True:
                try:
                    lines = await load_picked_stock(session, headers, source)
                except ValueError as error:
                    await client.alert(str(error))
                    break
                if not lines:
                    await client.alert(f"No picked stock left in {source_id}.", severity="info")
                    break
                units = sum(int(line["quantity"]) for line in lines)
                product = await scan_product(
                    client, user, prompt=f"{source_id}: {units} picked unit(s)\nScan the product to unpick",
                    session=session, headers=headers,
                )
                if product["status"] != "ok":
                    break
                product_id = product["outputs"]["product_id"]
                matching = [line for line in lines if str(line["product_id"]) == product_id]
                if not matching:
                    await client.alert(f"{product_id} is not picked in {source_id}.")
                    continue
                line = await choose_line(client, product_id, matching)
                if line is not None and await unpick_line(client, user, line, configured_action, session, headers):
                    unpicked += 1
