import aiohttp
from Handset_Server.diagnostic_http import handset_session

from Handset.Common.Flows.outbound_shipments import (
    api_headers,
    create_outbound_shipment,
    get_next_sequence_value,
    shipment_label,
)


__version__ = "1.0.0"
__description__ = "Create a new outbound shipment."
__name__ = "Create Shipment"
__default_handset_path__ = "2. Shipping/1. Create Shipment"


def _normalize(value):
    return str(value or "").strip()


async def _prompt_reference(client, session, headers, auto_generate_reference, sequence_code):
    if not auto_generate_reference:
        response = await client.handset_input(
            "Enter or scan shipment reference",
            type="input",
            options=["back"],
        )
        if _normalize(response).lower() == "back":
            return None, None
        reference = _normalize(response)
        if not reference:
            return None, "Shipment reference cannot be blank"
        return reference, None

    reference, error = await get_next_sequence_value(session, headers, sequence_code)
    if reference is None:
        return None, error

    confirmation = await client.handset_input(
        f"Create shipment {reference}?",
        type="buttons",
        options=["back", "confirm"],
    )
    if _normalize(confirmation).lower() == "back":
        return None, None
    return reference, None


async def _prompt_optional_field(client, prompt, *, enabled, default_value=None):
    normalized_default = _normalize(default_value)
    if not enabled:
        return normalized_default or None, None

    response = await client.handset_input(
        prompt,
        type="input",
        options=["back"],
    )
    if _normalize(response).lower() == "back":
        return None, "back"

    value = _normalize(response)
    return value or normalized_default or None, None


async def start(client, user, config, **kwargs):
    await client.title(__name__)

    auto_generate_reference = await config.get(
        "auto_generate_reference",
        default=False,
        type="Boolean",
        description="If true, generate the shipment reference from a sequence instead of asking the operator to type it.",
    )
    reference_sequence_code = await config.get(
        "reference_sequence_code",
        default="ShipmentNumbers",
        type="String",
        description="Sequence code used when auto_generate_reference is enabled.",
    )
    prompt_for_shipment_type = await config.get(
        "prompt_for_shipment_type",
        default=False,
        type="Boolean",
        description="If true, prompt the operator for a shipment type before creation.",
    )
    default_shipment_type = await config.get(
        "default_shipment_type",
        default="ORDER",
        type="String",
        description="Default shipment type to use when the operator is not prompted.",
    )

    headers = api_headers(client, include_content_type=True)

    async with handset_session() as session:
        while True:
            reference, reference_error = await _prompt_reference(
                client,
                session,
                headers,
                auto_generate_reference,
                reference_sequence_code,
            )
            if reference_error:
                await client.alert(reference_error)
                continue
            if reference is None:
                return {"status": "cancel", "outputs": {}}

            shipment_type, shipment_type_error = await _prompt_optional_field(
                client,
                "Enter shipment type",
                enabled=bool(prompt_for_shipment_type),
                default_value=default_shipment_type,
            )
            if shipment_type_error == "back":
                continue

            shipment, create_error = await create_outbound_shipment(
                session,
                headers,
                {
                    "reference": reference,
                    "type": shipment_type,
                },
            )
            if shipment is None:
                await client.alert(create_error)
                continue

            await client.refresh_desktop_ui()
            await client.alert(
                "Shipment created\n"
                f"{shipment_label(shipment)}",
                severity="info",
            )

            return {
                "status": "ok",
                "outputs": {
                    "shipment_id": shipment.get("id"),
                    "reference": shipment.get("reference"),
                },
            }
