from Handset.Common.Flows.receipt_request import submit_receipt
import asyncio
import sys
import json
import aiohttp
from Handset_Server.diagnostic_http import handset_session
from configparser import ConfigParser
import SettingsManager
from typing import List
from Handset.Common.Flows.scan_container import call as scan_container
from Handset.Common.Flows.enter_product_qty import call as enter_product_qty
from Handset.Common.Flows.scan_product import call as scan_product
from Handset.Common.Flows.capture_receipt_attributes import call as capture_receipt_attributes
from Handset.Common.Flows import scan_serials
from Handset.Common.Flows.print_label import call as print_label
from Handset.Common.Flows.sequences import api_headers, get_next_sequence_value
from Handset.Common.Flows._api import build_headers, get_location, get_product
from Handset.Processes.Receive.close_purchase_order import offer_after_receipt

from runtime_config import API_BASE_URL, APP_BASE_URL

__version__ = "1.2.0"
__description__ = "Receive an inbound order"
__name__ = "Receive Purchase Order"
__default_handset_path__ = "1. Receive/1. Receive Purchase Order"

PRINT_NEW_CONTAINER_LABEL_OPTION = "Print New Container Label"


def _setting_text(value, default):
    text = str(value or "").strip()
    return text or default


def _normalise_inbound_order_type(value):
    return _setting_text(value, "PURCHASE_ORDER").upper()


TERMINAL_INBOUND_ORDER_STATUSES = {"CANCELLED", "CLOSED", "RECEIVED"}


def _exceeds_outstanding_quantity(quantity, outstanding_quantity):
    return outstanding_quantity is not None and quantity > outstanding_quantity


async def _config_get(config, key, default, setting_type, description):
    """Read a setting through the standard discoverable wrapper shape."""
    return await config.get(
        key,
        default=default,
        type=setting_type,
        description=description,
    )


async def start(client, user, config: SettingsManager):
    inline_inspection = await config.get("inline_inspection", default=False, type="Boolean", description="Continue into configured inspection after receipt is confirmed")
    required_inbound_order_type = _normalise_inbound_order_type(
        await _config_get(
            config,
            "required_inbound_order_type",
            "PURCHASE_ORDER",
            "String",
            "Inbound order type accepted by this handset installation.",
        )
    )
    document_label = _setting_text(
        await _config_get(
            config,
            "document_label",
            "Purchase Order",
            "String",
            "Operator-facing name for the inbound document, such as Purchase Order or Return.",
        ),
        "Purchase Order",
    )
    document_short_label = _setting_text(
        await _config_get(
            config,
            "document_short_label",
            "PO",
            "String",
            "Short operator-facing name for the inbound document, such as PO or RMA.",
        ),
        "PO",
    )

    await client.title(f"Receive {document_label}")

    default_receiving_location = await _config_get(
        config,
        "default_receiving_location",
        "INB",
        "String",
        "Default location where received items will be stored",
    )
    capture_lpn = await _config_get(
        config,
        "capture_lpn",
        True,
        "Boolean",
        "Should users scan an LPN (License Plate Number) during receipt?",
    )
    show_print_new_container_label = await _config_get(
        config,
        "show_print_new_container_label",
        True,
        "Boolean",
        "Show the Print New Container Label option when scanning a receipt container.",
    )
    new_container_label_template = await _config_get(
        config,
        "new_container_label_template",
        "container_label",
        "String",
        "Label page/template to print for new receipt containers. It receives a container_id parameter.",
    )
    new_container_sequence_code = await _config_get(
        config,
        "new_container_sequence_code",
        "ContainerLpn",
        "String",
        "Sequence code used to generate new container numbers for printed labels.",
    )
    # The legacy key is retained so existing PO installations keep their setting.
    allow_select_order_lines = await _config_get(
        config,
        "allow_select_po_lines",
        False,
        "Boolean",
        "Allow operators to select from the inbound order contents instead of scanning a SKU.",
    )
    show_outstanding_quantity = await _config_get(
        config,
        "show_outstanding_quantity",
        False,
        "Boolean",
        "Show the outstanding inbound order line quantity when entering receipt quantity.",
    )
    configured_location = str(default_receiving_location or "").strip()
    if not configured_location:
        await client.alert(f"A default receiving location must be configured before receiving a {document_label}.")
        return
    location, location_error = await validate_location(configured_location, client.handset_token)
    if location is None:
        await client.alert(
            f"Configured default receiving location '{configured_location}' was not found. "
            "Update the handset process setting before receiving."
        )
        return
    default_receiving_location = configured_location

    print(default_receiving_location)
    print(capture_lpn)

    # Stage tracks users current position in task
    stage = "input_inbound_order"
    inbound_order = None
    selected_lines = []
    inbound_order_line_id = None
    product_id = None
    product = None
    quantity = None
    container = None
    expiry_date = None
    lot = None
    serial_numbers = []

    while True:

        # User enters an inbound order.
        if stage == "input_inbound_order":
            container = None
            selected_lines = []
            inbound_order_line_id = None
            product_id = None
            product = None
            quantity = None
            expiry_date = None
            lot = None
            serial_numbers = []
            while True:
                inbound_order_reference = await client.handset_input(
                    f"Enter or Scan {document_short_label} Reference",
                    type="input",
                    options=['back'],
                )
                if inbound_order_reference == 'back':
                    return
                inbound_order = await load_inbound_order(
                    inbound_order_reference,
                    getattr(client, "handset_token", None),
                )
                if inbound_order is None:
                    await client.alert(f"{document_label} Not Found")
                    continue

                actual_order_type = _normalise_inbound_order_type(inbound_order.get("type"))
                if actual_order_type != required_inbound_order_type:
                    await client.alert(f"This document is not a {document_label}.")
                    inbound_order = None
                    continue

                inbound_order_status = str(inbound_order.get("status") or "OPEN").strip().upper()
                if inbound_order_status in TERMINAL_INBOUND_ORDER_STATUSES:
                    await client.alert(
                        f"This {document_label.lower()} is {inbound_order_status.lower()} and cannot be received."
                    )
                    inbound_order = None
                    continue

                stage = "scan_sku"
                break

        # User scans a SKU and we validate it is on the inbound order.
        elif stage == "scan_sku":
            inbound_order_line_id = None
            product_id = None
            product = None
            quantity = None
            expiry_date = None
            lot = None
            serial_numbers = []
            while True:
                additional_options = []
                list_order_contents_option = f"List {document_short_label} contents"
                if allow_select_order_lines:
                    additional_options.append(list_order_contents_option)

                product_result = await scan_product(
                    client,
                    user,
                    prompt="Enter or Scan Product Code",
                    back_option="back",
                    additional_options=additional_options,
                )
                if product_result["status"] == "cancel":
                    stage = "input_inbound_order"
                    break
                if (
                    product_result["status"] == "option"
                    and product_result.get("option") == list_order_contents_option
                ):
                    stage = "list_order_contents"
                    break
                product_id = product_result["outputs"]["product_id"]
                
                # Find all lines with this product
                matching_lines = [
                    line for line in inbound_order.get('lines', [])
                    if str(line.get('product_id') or "").strip().upper() == str(product_id).strip().upper()
                ]
                
                if not matching_lines:
                    await client.alert(f"SKU not on {document_label.lower()}")
                elif len(matching_lines) == 1:
                    # Single line found - use it directly
                    inbound_order_line_id = matching_lines[0]['id']
                    product = product_result["outputs"].get("product")
                    stage = "capture_attributes"
                    print("Found single line!")
                    break
                else:
                    # Multiple lines with same product - let user choose
                    stage = "select_line"
                    selected_lines = matching_lines
                    break

        elif stage == "list_order_contents":
            selection_result = await select_inbound_order_line(
                client,
                inbound_order,
                document_short_label,
            )
            if selection_result["status"] == "cancel":
                stage = "scan_sku"
                continue
            if selection_result["status"] != "ok":
                await client.alert(selection_result.get("message", f"Unable to list {document_label.lower()} contents"))
                stage = "scan_sku"
                continue

            selected_line = selection_result["outputs"]["line"]
            inbound_order_line_id = selected_line["id"]
            product_id = str(selected_line.get("product_id") or "").strip()
            product = selection_result["outputs"].get("product")
            stage = "capture_attributes"

        # User selects from multiple inbound order lines with the same product.
        elif stage == "select_line":
            # Get receipt info for each line to show user
            line_options = []
            for idx, line in enumerate(selected_lines):
                # Fetch received quantity for this line
                received_qty = await get_received_quantity_for_line(line['id'], client.handset_token)
                expected_qty = line.get('expected_quantity', 0)
                remaining_qty = expected_qty - received_qty
                
                # Create display string
                display = f"Line {idx+1}: Exp {expected_qty}, Rcvd {received_qty}, Rem {remaining_qty}"
                line_options.append(display)
            
            # Add back option
            line_options.append('back')
            
            # Let user select which line
            selection = await client.handset_input("Multiple lines found. Select:", type="select", options=line_options)
            
            if selection == 'back':
                stage = "scan_sku"
            else:
                # Find the index of selected line
                selected_idx = line_options.index(selection)
                inbound_order_line_id = selected_lines[selected_idx]['id']
                stage = "capture_attributes"

        elif stage == "capture_attributes":
            attribute_result = await capture_receipt_attributes(
                client,
                user,
                product=product,
                product_id=product_id,
                back_option="back",
            )
            if attribute_result["status"] == "cancel":
                stage = "scan_sku"
                continue
            if attribute_result["status"] != "ok":
                await client.alert(attribute_result.get("message", "Unable to capture receipt attributes"))
                stage = "scan_sku"
                continue

            product = attribute_result["outputs"].get("product", product)
            expiry_date = attribute_result["outputs"].get("expiry_date")
            lot = attribute_result["outputs"].get("lot")
            stage = "enter_qty"

        elif stage == "enter_qty":
            print("Ready for enter quantity!")
            while True:
                qty_prompt = "Enter Quantity"
                outstanding_qty = None
                if inbound_order_line_id:
                    current_line = find_inbound_order_line(inbound_order, inbound_order_line_id)
                    outstanding_qty = await get_outstanding_quantity_for_line(
                        current_line,
                        client.handset_token,
                    )
                if show_outstanding_quantity and outstanding_qty is not None:
                    qty_prompt = f"Enter Quantity (Due {outstanding_qty})"

                qty_result = await enter_product_qty(
                    client,
                    user,
                    product_id=product_id,
                    prompt=qty_prompt,
                    back_option="back",
                    initial_uom_field="default_inbound_uom",
                )
                if qty_result["status"] == "cancel":
                    # If we came from capture_attributes and it was skipped, we should go back to scan_sku
                    # Check if capture_attributes would be skipped for this product
                    from Handset.Common.Flows.capture_receipt_attributes import _coerce_traceability, _iter_receipt_attributes
                    traceability = _coerce_traceability(product)
                    lot_tracked = bool(traceability.get("lot_tracked", False))
                    expiry_tracked = bool(traceability.get("expiry_tracked", False))
                    lot_attributes = list(_iter_receipt_attributes(traceability))
                    
                    if not lot_tracked and not expiry_tracked and not lot_attributes:
                        stage = "scan_sku"
                    else:
                        stage = "capture_attributes"
                    break
                quantity = qty_result["outputs"]["base_qty"]
                product = qty_result["outputs"].get("product")
                if _exceeds_outstanding_quantity(
                    quantity,
                    outstanding_qty,
                ):
                    await client.alert(
                        f"Quantity exceeds the outstanding quantity of {outstanding_qty}."
                    )
                    continue
                if scan_serials.captures_on_receipt(product):
                    stage = "capture_serials"
                elif capture_lpn:
                    stage = "assign_container"
                else:
                    stage = "receipt"
                break

        elif stage == "capture_serials":
            serial_result = await scan_serials.run(
                client,
                user,
                quantity=quantity,
                product_id=product_id,
                description=(product or {}).get("description"),
                action="received",
                initial=serial_numbers,
            )
            serial_numbers = serial_result["outputs"].get("serial_numbers", [])
            if serial_result["status"] != "ok":
                stage = "enter_qty"
            elif capture_lpn:
                stage = "assign_container"
            else:
                stage = "receipt"

        elif stage == "assign_container":
            while True:
                additional_options = []
                if show_print_new_container_label:
                    additional_options.append(PRINT_NEW_CONTAINER_LABEL_OPTION)

                container_result = await scan_container(
                    client,
                    user,
                    prompt="Scan Container",
                    required_location_id=default_receiving_location,
                    allow_create_if_missing=True,
                    back_option="back",
                    additional_options=additional_options,
                )
                if container_result["status"] == "cancel":
                    stage = "capture_serials" if scan_serials.captures_on_receipt(product) else "enter_qty"
                    break
                if (
                    container_result["status"] == "option"
                    and container_result.get("option") == PRINT_NEW_CONTAINER_LABEL_OPTION
                ):
                    printed_container_id = await print_new_container_label(
                        client,
                        user,
                        new_container_label_template,
                        new_container_sequence_code,
                    )
                    if printed_container_id:
                        container = printed_container_id
                        stage = "receipt"
                        break
                    continue

                container = container_result["outputs"]["container_id"]
                stage = "receipt"
                break

        elif stage == "receipt":
            try:
                # Complete Receipt
                receipt_message = await post_receipt(
                    product_id,
                    quantity,
                    inbound_order_line_id,
                    default_receiving_location,
                    container,
                    client.handset_token,
                    expiry_date=expiry_date,
                    lot=lot,
                    serial_numbers=serial_numbers,
                    user_id=user.get("id") if isinstance(user, dict) else getattr(user, "id", None),
                    **({"inspection_client": client} if inline_inspection else {}),
                    document_label=document_label,
                )
            except Exception as e:
                resolved = await scan_serials.resolve_serial_error(client, e, [{
                    "product_id": product_id,
                    "description": (product or {}).get("description"),
                    "serial_numbers": serial_numbers,
                }])
                if resolved["status"] == "ok":
                    # Resubmit with the rescanned serials; everything else is kept.
                    serial_numbers = resolved["serial_numbers"][0]
                    continue
                if resolved["status"] == "reenter":
                    # The serials as a whole were rejected: scan them all again.
                    serial_numbers = []
                    stage = "capture_serials"
                    continue
                if resolved["status"] == "cancel":
                    stage = "capture_serials"
                    continue
                print(e)
                print("CRITICAL ERROR")
                await client.alert(str(e))
                stage = "enter_qty"
            else:
                # Receipt is committed: follow-up failures must not resubmit it.
                stage = "scan_sku"
                await client.refresh_desktop_ui()
                await client.alert(receipt_message, severity="info")
                if required_inbound_order_type == "PURCHASE_ORDER":
                    if await offer_after_receipt(client, inbound_order["id"]):
                        stage = "input_inbound_order"

        else:
            await client.alert("Flow Error")
            break


async def print_new_container_label(
    client,
    user,
    label_template,
    sequence_code,
):
    headers = api_headers(client, include_content_type=True)
    async with handset_session() as session:
        container_id, sequence_error = await get_next_sequence_value(session, headers, sequence_code)
        if container_id is None:
            await client.alert(sequence_error or "Unable to generate container number")
            return None

        print_result = await print_label(
            client,
            user,
            template_name=label_template,
            params={"container_id": container_id},
            prompt=f"Scan printer for {container_id}",
            session=session,
            headers=headers,
        )
        if print_result["status"] == "cancel":
            return None
        if print_result["status"] != "ok":
            await client.alert(print_result.get("message", "Unable to print container label"))
            return None

        job_id = print_result["outputs"].get("job_id")
        suffix = f" (job {job_id})" if job_id else ""
        await client.alert(f"Printed label for {container_id}{suffix}", severity="info")
        return container_id


async def validate_location(location_id, handset_token):
    headers = build_headers(handset_token=handset_token)
    async with handset_session() as session:
        location, error = await get_location(session, headers, location_id)
        if location is not None:
            return location, None
        print(f"Location validation failed for {location_id}: {error}")
        return None, error


async def load_inbound_order(inbound_order_reference, handset_token):
    headers = build_headers(handset_token=handset_token)
    endpoint = f"{APP_BASE_URL}/api/inbound-orders/{inbound_order_reference}"
    try:
        async with handset_session() as session:
            async with session.get(endpoint, headers=headers) as response:
                if response.status == 200:
                    payload = await response.json()
                    return payload.get("data", payload) if isinstance(payload, dict) else payload
                return None
    except aiohttp.ClientError as exc:
        print(f"Error loading inbound order {inbound_order_reference}: {exc}")
        return None


async def select_inbound_order_line(client, inbound_order, document_short_label="PO"):
    lines = inbound_order.get("lines") or []
    if not lines:
        return {
            "status": "error",
            "message": f"{document_short_label} has no lines",
            "outputs": {},
        }

    headers = api_headers(client)
    options = []
    option_map = {}

    async with handset_session() as session:
        for idx, line in enumerate(lines):
            product_id = str(line.get("product_id") or "").strip()
            product = None
            if product_id:
                product, _error = await get_product(session, headers, product_id)

            received_qty = await get_received_quantity_for_line(line.get("id"), client.handset_token)
            expected_qty = line.get("expected_quantity", 0) or 0
            remaining_qty = expected_qty - received_qty
            description = str((product or {}).get("description") or "").strip()

            if description:
                label = f"Line {idx + 1}: {product_id} - {description} (Rem {remaining_qty})"
            else:
                label = f"Line {idx + 1}: {product_id} (Rem {remaining_qty})"

            options.append(label)
            option_map[label] = {"line": line, "product": product}

    options.append("back")
    selection = await client.handset_input(
        f"Select {document_short_label} line",
        type="select",
        options=options,
    )

    if selection == "back":
        return {"status": "cancel", "outputs": {}}

    selected = option_map.get(selection)
    if not selected:
        return {
            "status": "error",
            "message": f"Selected {document_short_label} line was not found",
            "outputs": {},
        }

    return {
        "status": "ok",
        "outputs": selected,
    }


def find_inbound_order_line(inbound_order, inbound_order_line_id):
    for line in inbound_order.get("lines") or []:
        if str(line.get("id") or "") == str(inbound_order_line_id):
            return line
    return {}


async def get_outstanding_quantity_for_line(inbound_order_line, handset_token):
    inbound_order_line_id = inbound_order_line.get("id")
    if not inbound_order_line_id:
        return 0
    expected_qty = inbound_order_line.get("expected_quantity", 0) or 0
    received_qty = await get_received_quantity_for_line(inbound_order_line_id, handset_token)
    return max(0, expected_qty - received_qty)


async def get_received_quantity_for_line(inbound_order_line_id, handset_token):
    """Get the total quantity already received for an inbound order line."""
    headers = {}
    if handset_token:
        headers['X-Handset-Token'] = handset_token
    
    endpoint = f"{API_BASE_URL}/receipts"
    
    try:
        async with handset_session() as session:
            async with session.get(
                endpoint,
                params={"filter[inbound_order_line_id]": inbound_order_line_id, "page[size]": 500},
                headers=headers,
            ) as response:
                if response.status == 200:
                    data = await response.json()
                    return sum(int(row.get('quantity') or 0) for row in data.get('data', []))
                else:
                    # If API call fails, return 0 as fallback
                    print(f"Warning: Could not fetch received quantity for line {inbound_order_line_id}")
                    return 0
    except Exception as e:
        print(f"Error fetching received quantity: {e}")
        return 0

async def post_receipt(
    product_id,
    quantity,
    inbound_order_line_id,
    location,
    container,
    handset_token,
    expiry_date=None,
    lot=None,
    document_label="Purchase Order",
    user_id=None,
    inspection_client=None,
    serial_numbers=None,
):
    payload = {
        "product_id": product_id,
        "quantity": quantity,
        "location": location,
        "receipt_type": "PO",
    }
    if serial_numbers:
        payload["serial_numbers"] = list(serial_numbers)
    payload["inbound_order_line_id"] = inbound_order_line_id
    if container:
        payload["container"] = container
    if expiry_date:
        payload["expiry_date"] = expiry_date
    if lot:
        payload["lot"] = lot
    receipt_result = await submit_receipt(handset_token, payload, user_id=user_id)
    if inspection_client is not None:
        from Handset.Common.Flows.inspection import after_receipt
        await after_receipt(inspection_client, receipt_result)
    return f"Success: {document_label} receipt recorded"
