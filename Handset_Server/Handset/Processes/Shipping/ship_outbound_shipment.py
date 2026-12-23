import aiohttp
from Handset_Server.diagnostic_http import handset_session

from Handset.Common.Flows.outbound_shipments import (
    api_headers,
    resolve_outbound_shipment,
    ship_outbound_shipment,
    shipment_label,
    shipment_summary,
)


__version__ = "1.0.0"
__description__ = "Confirm and ship an outbound shipment."
__name__ = "Ship Shipment"
__default_handset_path__ = "2. Shipping/3. Ship Shipment"


def _normalize(value):
    return str(value or "").strip()


def _confirm_prompt(shipment):
    summary = shipment_summary(shipment)
    return (
        f"{shipment_label(shipment)}\n"
        f"Containers registered: {summary['container_count']}\n"
        f"Open lines: {summary['open_line_count']}\n"
        f"Open quantity: {summary['open_quantity']}\n"
        "Confirm shipment"
    )


async def _prompt_tracking_reference(client, enabled):
    if not enabled:
        return None, None

    response = await client.handset_input(
        "Enter tracking reference",
        type="input",
        options=["skip", "back"],
    )
    normalized_response = _normalize(response)
    normalized_lower = normalized_response.lower()

    if normalized_lower == "back":
        return None, "back"
    if normalized_lower == "skip":
        return None, None
    return normalized_response or None, None


async def start(client, user, config, **kwargs):
    await client.title(__name__)

    allow_reference_lookup = await config.get(
        "allow_reference_lookup",
        default=True,
        type="Boolean",
        description="Allow the operator to enter either the shipment id or the shipment reference.",
    )
    prompt_for_tracking_reference = await config.get(
        "prompt_for_tracking_reference",
        default=False,
        type="Boolean",
        description="If true, prompt for a tracking reference before shipping.",
    )

    headers = api_headers(client, include_content_type=True)

    async with handset_session() as session:
        while True:
            shipment_identifier = await client.handset_input(
                "Enter shipment id",
                type="input",
                options=["back"],
            )
            if _normalize(shipment_identifier).lower() == "back":
                return {"status": "cancel", "outputs": {}}

            shipment, shipment_error = await resolve_outbound_shipment(
                session,
                headers,
                shipment_identifier,
                require_open=True,
                allow_reference_lookup=bool(allow_reference_lookup),
            )
            if shipment is None:
                await client.alert(shipment_error)
                continue

            confirmation = await client.handset_input(
                _confirm_prompt(shipment),
                type="buttons",
                options=["back", "confirm"],
            )
            if _normalize(confirmation).lower() == "back":
                continue

            tracking_reference, tracking_error = await _prompt_tracking_reference(
                client,
                bool(prompt_for_tracking_reference),
            )
            if tracking_error == "back":
                continue

            shipped_shipment, ship_error = await ship_outbound_shipment(
                session,
                headers,
                shipment.get("id"),
                tracking_reference=tracking_reference,
            )
            if shipped_shipment is None:
                await client.alert(ship_error)
                continue

            await client.refresh_desktop_ui()
            await client.alert(
                "Shipment shipped\n"
                f"{shipment_label(shipped_shipment)}",
                severity="info",
            )
            return {
                "status": "ok",
                "outputs": {
                    "shipment_id": shipped_shipment.get("id"),
                    "reference": shipped_shipment.get("reference"),
                    "tracking_reference": shipped_shipment.get("tracking_reference"),
                },
            }
