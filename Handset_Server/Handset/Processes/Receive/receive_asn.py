from __future__ import annotations

from Handset.Common.Flows.receipt_request import submit_receipt

import json

import aiohttp
from Handset_Server.diagnostic_http import handset_session
import SettingsManager

from Handset.Common.Flows._api import build_headers, extract_data, get_location, response_error
from Handset.Common.Flows.capture_receipt_attributes import call as capture_receipt_attributes
from Handset.Common.Flows import scan_serials
from runtime_config import API_BASE_URL


__version__ = "1.0.0"
__description__ = "Receive every open shipment line assigned to a pre-advised container"
__name__ = "Receive ASN"
__default_handset_path__ = "1. Receive/2. Receive ASN"

CONFIRM_OPTION = "Confirm"
ADJUST_OPTION = "Adjust"
BACK_OPTION = "Back"


def _normal(value):
    return str(value or "").strip().upper()


def _allowed_types(value):
    if isinstance(value, (list, tuple, set)):
        return {_normal(item) for item in value if _normal(item)}
    text = str(value or "").strip()
    if text.startswith("["):
        try:
            return {_normal(item) for item in json.loads(text) if _normal(item)}
        except (TypeError, ValueError, json.JSONDecodeError):
            pass
    return {_normal(item) for item in text.split(",") if _normal(item)}


def _receivable_lines(shipment, container_number):
    return [
        line
        for line in (shipment.get("lines") or [])
        if _normal(line.get("container_number")) == _normal(container_number)
        and _normal(line.get("status") or "OPEN") in {"OPEN", "PARTIALLY_RECEIVED"}
        and int(line.get("remaining_quantity") or 0) > 0
    ]


def _line_description(line):
    product = line.get("product") or {}
    description = str(product.get("description") or "").strip()
    return f"{line.get('product_id')} - {description}" if description else str(line.get("product_id") or "Unknown SKU")


def build_summary(shipment, container_number, lines):
    rows = [
        f"ASN {shipment.get('reference') or shipment.get('id')}",
        f"Client: {shipment.get('client_id') or 'Unknown'}",
        f"Container: {container_number}",
    ]
    for line in lines:
        expected = int(line.get("expected_quantity") or 0)
        received = int(line.get("received_quantity") or 0)
        proposed = int(line.get("proposed_quantity") or line.get("remaining_quantity") or 0)
        rows.append(f"{_line_description(line)} | Exp {expected} | Rcvd {received} | Now {proposed}")
        po_line = line.get("purchase_order_line_id") or line.get("inbound_order_line_id")
        if po_line:
            rows.append(f"PO line: {po_line}")
        expected_attributes = line.get("expected_attributes") or {}
        if expected_attributes.get("lot_code"):
            rows.append(f"Lot: {expected_attributes['lot_code']}")
        if expected_attributes.get("expiry_date"):
            rows.append(f"Expiry: {expected_attributes['expiry_date']}")
    return "\n".join(rows)


async def _lookup_container(session, headers, container_number):
    params = {"filter[container_number]": container_number, "page[size]": 10}
    async with session.get(f"{API_BASE_URL}/inbound-shipments", params=params, headers=headers) as response:
        if response.status != 200:
            return None, await response_error(response)
        payload = await response.json()
        shipments = extract_data(payload)
        if not isinstance(shipments, list) or not shipments:
            return None, "Container not found on an open ASN"
        if len(shipments) > 1:
            return None, "Container is assigned to more than one inbound shipment"
        return shipments[0], None


async def _adjust_quantities(client, lines, allow_partial_receipt):
    adjusted = []
    for line in lines:
        remaining = int(line.get("remaining_quantity") or 0)
        while True:
            response = await client.handset_input(
                f"Quantity for {_line_description(line)}\nSafe remaining: {remaining}",
                type="input",
                options=["back"],
            )
            if str(response or "").lower() == "back":
                return None
            try:
                quantity = int(response)
            except (TypeError, ValueError):
                await client.alert("Enter a whole-number quantity.")
                continue
            if quantity <= 0 or quantity > remaining:
                await client.alert(f"Quantity must be between 1 and {remaining}.")
                continue
            if not allow_partial_receipt and quantity != remaining:
                await client.alert(f"This process requires the full remaining quantity of {remaining}.")
                continue
            copy = dict(line)
            copy["proposed_quantity"] = quantity
            adjusted.append(copy)
            break
    return adjusted


async def _prepare_line_payloads(
    client,
    user,
    lines,
    *,
    use_pre_advised_attributes,
    confirm_pre_advised_attributes,
    allow_attribute_override,
):
    payloads = []
    for line in lines:
        # Pre-advised serials are compared with the scans by the server.
        expected = dict(line.get("expected_attributes") or {})

        line_payload = {
            "shipment_line_id": line["id"],
            "quantity": int(line.get("proposed_quantity") or line.get("remaining_quantity") or 0),
        }
        has_pre_advice = bool(expected.get("lot_code") or expected.get("expiry_date") or expected.get("attributes"))
        use_expected = bool(use_pre_advised_attributes and has_pre_advice)
        if use_expected and confirm_pre_advised_attributes:
            options = ["Use Pre-Advice"]
            if allow_attribute_override:
                options.append("Correct Attributes")
            options.append("back")
            choice = await client.handset_input(
                f"Traceability for {_line_description(line)}",
                type="select",
                options=options,
            )
            if choice == "back":
                return None
            use_expected = choice == "Use Pre-Advice"

        if use_expected:
            if expected.get("expiry_date"):
                line_payload["expiry_date"] = expected["expiry_date"]
            if expected.get("lot_code"):
                line_payload["lot"] = {
                    "lot_code": expected["lot_code"],
                    "attributes": dict(expected.get("attributes") or {}),
                }
        else:
            captured = await capture_receipt_attributes(
                client,
                user,
                product=line.get("product"),
                product_id=line.get("product_id"),
                back_option="back",
            )
            if captured.get("status") == "cancel":
                return None
            if captured.get("status") != "ok":
                raise ValueError(captured.get("message") or "Unable to capture receipt attributes")
            outputs = captured.get("outputs") or {}
            if outputs.get("expiry_date"):
                line_payload["expiry_date"] = outputs["expiry_date"]
            if outputs.get("lot"):
                line_payload["lot"] = outputs["lot"]

        if scan_serials.captures_on_receipt(line.get("product")):
            serial_result = await scan_serials.run(
                client,
                user,
                quantity=line_payload["quantity"],
                product_id=line.get("product_id"),
                description=(line.get("product") or {}).get("description"),
                action="received",
            )
            if serial_result["status"] != "ok":
                return None
            line_payload["serial_numbers"] = serial_result["outputs"]["serial_numbers"]
        payloads.append(line_payload)
    return payloads


def _serial_groups(lines, receipt_lines):
    product_by_line = {line["id"]: line for line in lines}
    groups = []
    for receipt_line in receipt_lines:
        line = product_by_line.get(receipt_line["shipment_line_id"]) or {}
        groups.append({
            "product_id": line.get("product_id"),
            "description": (line.get("product") or {}).get("description"),
            "serial_numbers": receipt_line.get("serial_numbers") or [],
            # ASN entries name their line; their index is within that line's serials.
            "match": {"shipment_line_id": receipt_line["shipment_line_id"]},
        })
    return groups


async def _submit_with_serial_recovery(client, user, payload, lines):
    """Submit the receipt; when serials are rejected, rescan them and resubmit.

    Returns the receipt result, or ``None`` when the operator backs out of a rescan.
    """
    while True:
        try:
            return await submit_receipt(
                client.handset_token, payload,
                user_id=user.get("id") if isinstance(user, dict) else getattr(user, "id", None),
            )
        except ValueError as exc:
            groups = _serial_groups(lines, payload["lines"])
            resolved = await scan_serials.resolve_serial_error(client, exc, groups)
            if resolved["status"] == "unhandled":
                raise
            if resolved["status"] == "cancel":
                return None
            if resolved["status"] == "reenter":
                # Scan the rejected lines' serials again from the start.
                for index in resolved["groups"]:
                    receipt_line, group = payload["lines"][index], groups[index]
                    if not receipt_line.get("serial_numbers"):
                        continue
                    serial_result = await scan_serials.run(
                        client,
                        user,
                        quantity=receipt_line["quantity"],
                        product_id=group["product_id"],
                        description=group["description"],
                        action="received",
                    )
                    if serial_result["status"] != "ok":
                        return None
                    receipt_line["serial_numbers"] = serial_result["outputs"]["serial_numbers"]
                continue
            for receipt_line, serials in zip(payload["lines"], resolved["serial_numbers"]):
                if serials:
                    receipt_line["serial_numbers"] = serials


async def start(client, user, config: SettingsManager):
    inline_inspection = await config.get("inline_inspection", default=False, type="Boolean", description="Continue into configured inspection after receipt is confirmed")
    await client.title("Receive ASN")
    default_location = await config.get("default_receiving_location", default="INB", type="String", description="Location used for ASN receipts")
    await config.get("capture_lpn", default=True, type="Boolean", description="ASN receipt always starts with a container scan")
    allowed_types = await config.get("allowed_types", default="ASN", type="String", description="Comma-separated receipt types allowed by this process")
    show_summary = await config.get("show_confirmation_summary", default=True, type="Boolean", description="Show the ASN contents before receipt")
    quantity_mode = await config.get("expected_quantity_mode", default="CONFIRM_EXPECTED", type="String", description="CONFIRM_EXPECTED or ENTER_QUANTITY")
    allow_partial = await config.get("allow_partial_receipt", default=True, type="Boolean", description="Allow quantities below the safe remaining quantity")
    use_pre_advice = await config.get("use_pre_advised_attributes", default=True, type="Boolean", description="Use expected lot, expiry, and custom attributes")
    confirm_pre_advice = await config.get("confirm_pre_advised_attributes", default=False, type="Boolean", description="Ask the operator to confirm pre-advised values")
    allow_override = await config.get("allow_attribute_override", default=False, type="Boolean", description="Allow correction of supplier pre-advice")
    await config.get("close_line_on_complete", default=True, type="Boolean", description="Close a shipment line when expected quantity is fully received")
    await config.get("close_line_on_short_receipt", default=False, type="Boolean", description="Reserved for an explicit short-receipt exception workflow")

    if "ASN" not in _allowed_types(allowed_types):
        await client.alert("This process is not configured to receive ASN containers.")
        return

    headers = build_headers(client, include_content_type=True)
    async with handset_session() as session:
        location, location_error = await get_location(session, headers, str(default_location or "").strip())
        if location is None:
            await client.alert(location_error or "Configured receiving location was not found")
            return

        while True:
            container_number = await client.handset_input("Scan ASN Container", type="input", options=["back"])
            if str(container_number or "").lower() == "back":
                return
            shipment, lookup_error = await _lookup_container(session, headers, container_number)
            if shipment is None:
                await client.alert(lookup_error or "Container not found on an open ASN")
                continue
            lines = _receivable_lines(shipment, container_number)
            if not lines:
                await client.alert("Container already received")
                continue

            if _normal(quantity_mode) == "ENTER_QUANTITY":
                lines = await _adjust_quantities(client, lines, allow_partial)
                if lines is None:
                    continue

            if show_summary:
                while True:
                    choice = await client.handset_input(
                        build_summary(shipment, container_number, lines),
                        type="select",
                        options=[CONFIRM_OPTION, ADJUST_OPTION, BACK_OPTION],
                    )
                    if choice == BACK_OPTION:
                        lines = None
                        break
                    if choice == ADJUST_OPTION:
                        adjusted = await _adjust_quantities(client, lines, allow_partial)
                        if adjusted is not None:
                            lines = adjusted
                        continue
                    if choice == CONFIRM_OPTION:
                        break
                if lines is None:
                    continue

            try:
                receipt_lines = await _prepare_line_payloads(
                    client,
                    user,
                    lines,
                    use_pre_advised_attributes=use_pre_advice,
                    confirm_pre_advised_attributes=confirm_pre_advice,
                    allow_attribute_override=allow_override,
                )
                if receipt_lines is None:
                    continue
                payload = {
                    "receipt_type": "ASN",
                    "container": str(container_number).strip(),
                    "location": str(default_location).strip(),
                    "lines": receipt_lines,
                    "use_pre_advised_attributes": bool(use_pre_advice),
                    "allow_attribute_override": bool(allow_override),
                    "allow_partial_receipt": bool(allow_partial),
                }
                result = await _submit_with_serial_recovery(client, user, payload, lines)
                if result is None:
                    continue
                if inline_inspection:
                    from Handset.Common.Flows.inspection import after_receipt
                    await after_receipt(client, result)
                product_by_line = {line["id"]: line["product_id"] for line in lines}
                received_summary = ", ".join(
                    f"{product_by_line[line['shipment_line_id']]} x {line['quantity']}"
                    for line in receipt_lines
                )
                await client.refresh_desktop_ui()
                await client.alert(f"ASN container received: {received_summary}", severity="info")
            except (ValueError, aiohttp.ClientError) as exc:
                await client.alert(str(exc))
