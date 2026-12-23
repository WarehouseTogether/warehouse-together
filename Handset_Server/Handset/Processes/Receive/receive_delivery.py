from Handset.Common.Flows.receipt_request import submit_receipt
import aiohttp
from Handset_Server.diagnostic_http import handset_session
from urllib.parse import quote
import SettingsManager
from Handset.Common.Flows.scan_container import call as scan_container
from Handset.Common.Flows.enter_product_qty import call as enter_product_qty
from Handset.Common.Flows.scan_product import call as scan_product
from Handset.Common.Flows.capture_receipt_attributes import call as capture_receipt_attributes
from Handset.Common.Flows import scan_serials
from Handset.Common.Flows._api import build_headers, extract_data, get_location

from runtime_config import API_BASE_URL, APP_BASE_URL

__version__ = "1.0.0"
__description__ = "Receive a delivery"
__name__ = "Receive Delivery"
__default_handset_path__ = "1. Receive/2. Receive Delivery"

async def start(client, user, config: SettingsManager):
    inline_inspection = await config.get("inline_inspection", default=False, type="Boolean", description="Continue into configured inspection after receipt is confirmed")

    await client.title("Receive Delivery")
    
    default_receiving_location = await config.get('default_receiving_location', default="INB", type="String", description="Default location where received items will be stored")
    capture_lpn = await config.get('capture_lpn', default=True, type="Boolean", description="Should users scan an LPN (License Plate Number) during receipt?")

    configured_location = str(default_receiving_location or "").strip()
    if not configured_location:
        await client.alert("A default receiving location must be configured before receiving a shipment.")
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
    stage = "input_shipment"
    shipment = None
    selected_lines = []
    shipment_line_id = None
    delivery_reference = None
    product_id = None
    product = None
    quantity = None
    container = None
    expiry_date = None
    lot = None
    serial_numbers = []

    while True:

        # User enters a shipment
        if stage == "input_shipment":
            container = None
            selected_lines = []
            shipment_line_id = None
            product_id = None
            product = None
            quantity = None
            expiry_date = None
            lot = None
            serial_numbers = []
            while True:
                delivery_reference = await client.handset_input("Enter or Scan Delivery Reference", type="input", options=['back'])
                if delivery_reference == 'back':
                    return
                # Validate Delivery Number
                base_url = APP_BASE_URL
                endpoint = '/api/inbound-shipments'
                url = f"{base_url}{endpoint}/{quote(delivery_reference.strip(), safe='')}"
                
                # Prepare headers with handset token for authentication
                headers = {}
                if hasattr(client, 'handset_token') and client.handset_token:
                    headers['X-Handset-Token'] = client.handset_token
                
                async with handset_session() as session:
                    async with session.get(url, headers=headers) as response:
                        if response.status != 200:
                            await client.alert("Error: Delivery Not Found")
                        else:
                            shipment = extract_data(await response.json())
                            stage = "scan_sku"
                            break

        # User scans a SKU and we validate it is on the shipment
        elif stage == "scan_sku":
            shipment_line_id = None
            product_id = None
            product = None
            quantity = None
            expiry_date = None
            lot = None
            serial_numbers = []
            while True:
                product_result = await scan_product(client, user, prompt="Enter SKU", back_option="back")
                if product_result["status"] == "cancel":
                    stage = "input_shipment"
                    break
                product_id = product_result["outputs"]["product_id"]

                matching_lines = [
                    line for line in shipment.get('lines', [])
                    if str(line.get('product_id') or "").strip().upper() == str(product_id).strip().upper()
                ]

                if not matching_lines:
                    await client.alert("SKU not on delivery")
                elif len(matching_lines) == 1:
                    shipment_line_id = matching_lines[0]['id']
                    product = product_result["outputs"].get("product")
                    stage = "capture_attributes"
                    break
                else:
                    selected_lines = matching_lines
                    stage = "select_line"
                    break

        elif stage == "select_line":
            line_options = []
            for idx, line in enumerate(selected_lines):
                expected_qty = line.get('expected_quantity', 0)
                linked_po_line_id = line.get('purchase_order_line_id') or line.get('inbound_order_line_id') or "No PO"
                display = f"Line {idx+1}: Exp {expected_qty}, PO {linked_po_line_id}"
                line_options.append(display)

            line_options.append('back')

            selection = await client.handset_input("Multiple lines found. Select:", type="select", options=line_options)

            if selection == 'back':
                stage = "scan_sku"
            else:
                selected_idx = line_options.index(selection)
                shipment_line_id = selected_lines[selected_idx]['id']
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
                qty_result = await enter_product_qty(
                    client,
                    user,
                    product_id=product_id,
                    prompt="Enter Quantity",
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
                container_result = await scan_container(
                    client,
                    user,
                    prompt="Scan Container",
                    required_location_id=default_receiving_location,
                    allow_create_if_missing=True,
                    back_option="back",
                )
                if container_result["status"] == "cancel":
                    stage = "capture_serials" if scan_serials.captures_on_receipt(product) else "enter_qty"
                    break

                container = container_result["outputs"]["container_id"]
                stage = "receipt"
                break

        elif stage == "receipt":
            try:
                # Complete Receipt
                receipt_message = await post_receipt(
                    product_id,
                    quantity,
                    shipment_line_id,
                    default_receiving_location,
                    container,
                    client.handset_token,
                    expiry_date=expiry_date,
                    lot=lot,
                    serial_numbers=serial_numbers,
                    user_id=user.get("id") if isinstance(user, dict) else getattr(user, "id", None),
                    **({"inspection_client": client} if inline_inspection else {}),
                )
                await client.refresh_desktop_ui()
                await client.alert(receipt_message, severity="info")
                stage = "scan_sku"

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
            await client.alert("Flow Error")
            break

async def validate_location(location_id, handset_token):
    headers = build_headers(handset_token=handset_token)
    async with handset_session() as session:
        location, error = await get_location(session, headers, location_id)
        if location is not None:
            return location, None
        print(f"Location validation failed for {location_id}: {error}")
        return None, error


async def post_receipt(
    product_id,
    quantity,
    shipment_line_id,
    location,
    container,
    handset_token,
    expiry_date=None,
    lot=None,
    user_id=None,
    inspection_client=None,
    serial_numbers=None,
):
    payload = {
        "product_id": product_id,
        "quantity": quantity,
        "location": location,
        "receipt_type": "SHIPMENT",
    }
    if serial_numbers:
        payload["serial_numbers"] = list(serial_numbers)
    payload["shipment_line_id"] = shipment_line_id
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
    return "Success: Receipt recorded"
