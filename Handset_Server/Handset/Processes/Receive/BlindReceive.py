from Handset.Common.Flows.receipt_request import submit_receipt
import aiohttp
from Handset_Server.diagnostic_http import handset_session
import SettingsManager
from Handset.Common.Flows._api import build_headers, get_location, response_error
from Handset.Common.Flows.scan_container import call as scan_container
from Handset.Common.Flows.scan_location import call as scan_location
from Handset.Common.Flows.enter_product_qty import call as enter_product_qty
from Handset.Common.Flows.scan_product import call as scan_product
from Handset.Common.Flows.capture_receipt_attributes import call as capture_receipt_attributes
from Handset.Common.Flows import scan_serials
from Handset.Common.Flows.print_label import call as print_label
from Handset.Common.Flows.resolve_owner import call as resolve_owner
from Handset.Common.Flows.sequences import api_headers, get_next_sequence_value

from runtime_config import API_BASE_URL

__version__ = "2.2.0"
__description__ = "Perform a blind receive operation"
__name__ = "Blind Receive"
__default_handset_path__ = "1. Receive/3. Blind Receive"

PRINT_NEW_CONTAINER_LABEL_OPTION = "Print New Container Label"


def _normalize_text(value):
    text = str(value or "").strip()
    return text or None


async def start(client, user, config: SettingsManager):
    inline_inspection = await config.get("inline_inspection", default=False, type="Boolean", description="Continue into configured inspection after receipt is confirmed")
    await client.title("Blind Receive")

    default_receiving_location = await config.get(
        'default_receiving_location',
        default="",
        type="String",
        description="Default location where received items will be stored. Leave blank to require a scan.",
    )
    capture_lpn = await config.get(
        'capture_lpn',
        default=True,
        type="Boolean",
        description="Should users scan an LPN (License Plate Number) during receipt?",
    )
    allow_create_container_if_missing = await config.get(
        'allow_create_container_if_missing',
        default=True,
        type="Boolean",
        description="Should a scanned container be created automatically if it does not already exist?",
    )
    allow_empty_container = await config.get(
        'allow_empty_container',
        default=True,
        type="Boolean",
        description="Should an empty container with no fixed location be allowed during receipt?",
    )
    show_print_new_container_label = await config.get(
        "show_print_new_container_label",
        default=True,
        type="Boolean",
        description="Show the Print New Container Label option when scanning a receipt container.",
    )
    new_container_label_template = await config.get(
        "new_container_label_template",
        default="container_label",
        type="String",
        description="Label page/template to print for new receipt containers. It receives a container_id parameter.",
    )
    new_container_sequence_code = await config.get(
        "new_container_sequence_code",
        default="ContainerLpn",
        type="String",
        description="Sequence code used to generate new container numbers for printed labels.",
    )
    default_owner_id = _normalize_text(
        await config.get(
            "default_owner_id",
            default="",
            type="String",
            description="Optional owner id to use when blind receiving. Leave blank to auto-use the only active owner or prompt.",
        )
    )
    always_prompt_owner = bool(
        await config.get(
            "always_prompt_owner",
            default=False,
            type="Boolean",
            description="Prompt for owner every time instead of auto-using the configured or only active owner.",
        )
    )

    configured_default_receiving_location = str(default_receiving_location or "").strip()
    use_configured_receiving_location = bool(configured_default_receiving_location)

    stage = "input_location"
    location_id = None
    product_id = None
    product = None
    owner_id = None
    owner_prompted = False
    quantity = None
    container = None
    expiry_date = None
    lot = None
    serial_numbers = []
    using_default_receiving_location = False

    while True:
        if stage == "input_location":
            container = None
            product_id = None
            product = None
            owner_id = None
            owner_prompted = False
            quantity = None
            expiry_date = None
            lot = None
            serial_numbers = []
            while True:
                if use_configured_receiving_location:
                    location = await validate_location(
                        configured_default_receiving_location,
                        client.handset_token,
                    )
                    if location is not None:
                        location_id = configured_default_receiving_location
                        using_default_receiving_location = True
                        stage = "scan_sku"
                        break

                    await client.alert(
                        f"Configured default receiving location "
                        f"'{configured_default_receiving_location}' was not found. "
                        "Scan a receiving location instead."
                    )
                    use_configured_receiving_location = False

                location_result = await scan_location(
                    client,
                    user,
                    prompt="Scan Receiving Location",
                    back_option="back",
                )
                if location_result["status"] == "cancel":
                    return

                location_id = location_result["outputs"]["location_id"]
                using_default_receiving_location = False
                stage = "scan_sku"
                break

        elif stage == "scan_sku":
            container = None
            product_id = None
            product = None
            owner_id = None
            owner_prompted = False
            quantity = None
            expiry_date = None
            lot = None
            serial_numbers = []
            while True:
                product_result = await scan_product(client, user, prompt="Enter SKU", back_option="back")
                if product_result["status"] == "cancel":
                    if using_default_receiving_location:
                        return
                    stage = "input_location"
                    break

                product_id = product_result["outputs"]["product_id"]
                product = product_result["outputs"].get("product")
                stage = "resolve_owner"
                break

        elif stage == "resolve_owner":
            try:
                owner_result = await resolve_owner(
                    client,
                    user,
                    product=product,
                    default_owner_id=default_owner_id,
                    always_prompt_owner=always_prompt_owner,
                    back_option="back",
                )
            except ValueError as exc:
                await client.alert(str(exc))
                stage = "scan_sku"
                continue

            if owner_result["status"] == "cancel":
                stage = "scan_sku"
                continue
            if owner_result["status"] != "ok":
                await client.alert(owner_result.get("message", "Unable to resolve owner"))
                stage = "scan_sku"
                continue

            owner_id = owner_result["outputs"]["owner_id"]
            owner_prompted = bool(owner_result["outputs"].get("prompted"))
            if owner_prompted:
                await client.alert(f"Owner: {owner_id}", severity="info")
                stage = "capture_attributes"
            else:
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
                stage = "resolve_owner" if owner_prompted else "scan_sku"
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
                        stage = "resolve_owner" if owner_prompted else "scan_sku"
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
                additional_options = []
                if show_print_new_container_label:
                    additional_options.append(PRINT_NEW_CONTAINER_LABEL_OPTION)

                container_result = await scan_container(
                    client,
                    user,
                    prompt="Scan Container",
                    required_location_id=location_id,
                    allow_create_if_missing=allow_create_container_if_missing,
                    allow_if_empty=allow_empty_container,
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
                receipt_message = await post_receipt(
                    product_id,
                    quantity,
                    location_id,
                    container,
                    client.handset_token,
                    owner_id=owner_id,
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
            return location

        print(f"Location validation failed for {location_id}: {error}")
        return None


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


async def post_receipt(
    product_id,
    quantity,
    location,
    container,
    handset_token,
    owner_id=None,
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
        "receipt_type": "BLIND",
    }
    if serial_numbers:
        payload["serial_numbers"] = list(serial_numbers)
    if owner_id:
        payload["owner_id"] = owner_id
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
