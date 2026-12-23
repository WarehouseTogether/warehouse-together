import aiohttp
from Handset_Server.diagnostic_http import handset_session

from Handset.Common.Flows.outbound_shipments import (
    add_containers_to_outbound_shipment,
    api_headers,
    resolve_outbound_shipment,
    shipment_label,
    shipment_summary,
)


__version__ = "1.0.0"
__description__ = "Scan containers into an outbound shipment."
__name__ = "Add Containers To Shipment"
__default_handset_path__ = "2. Shipping/2. Add Containers To Shipment"


def _normalize(value):
    return str(value or "").strip()


def _build_scan_prompt(shipment):
    summary = shipment_summary(shipment)
    return (
        f"{shipment_label(shipment)}\n"
        f"Containers registered: {summary['container_count']}\n"
        f"Open lines: {summary['open_line_count']}\n"
        "Scan container"
    )


async def start(client, user, config, **kwargs):
    await client.title(__name__)

    strict_container_validation = await config.get(
        "strict_container_validation",
        default=True,
        type="Boolean",
        description=(
            "If true, only allow container hierarchies whose stock is fully allocated. "
            "If false, the API will add any shippable allocations it finds."
        ),
    )
    allow_reference_lookup = await config.get(
        "allow_reference_lookup",
        default=True,
        type="Boolean",
        description="Allow the operator to scan either the shipment id or the shipment reference.",
    )

    headers = api_headers(client, include_content_type=True)
    current_shipment = None

    async with handset_session() as session:
        while True:
            if current_shipment is None:
                shipment_identifier = await client.handset_input(
                    "Scan or enter shipment id",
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

                current_shipment = shipment

            summary_before_scan = shipment_summary(current_shipment)
            container_scan = await client.handset_input(
                _build_scan_prompt(current_shipment),
                type="input",
                options=["change shipment", "done"],
            )
            normalized_scan = _normalize(container_scan)
            normalized_scan_lower = normalized_scan.lower()

            if normalized_scan_lower == "change shipment":
                current_shipment = None
                continue
            if normalized_scan_lower == "done":
                final_summary = shipment_summary(current_shipment)
                return {
                    "status": "ok",
                    "outputs": {
                        "shipment_id": current_shipment.get("id"),
                        "reference": current_shipment.get("reference"),
                        "container_count": final_summary["container_count"],
                        "open_line_count": final_summary["open_line_count"],
                    },
                }
            if not normalized_scan:
                await client.alert("Container id cannot be blank")
                continue

            container_was_already_registered = (
                normalized_scan.upper() in summary_before_scan["container_ids"]
            )

            updated_shipment, add_error = await add_containers_to_outbound_shipment(
                session,
                headers,
                current_shipment.get("id"),
                container_ids=[normalized_scan],
                strict=bool(strict_container_validation),
            )
            if updated_shipment is None:
                await client.alert(f"{normalized_scan}: {add_error}")
                continue

            current_shipment = updated_shipment
            summary_after_scan = shipment_summary(current_shipment)
            lines_added = (
                summary_after_scan["open_line_count"] - summary_before_scan["open_line_count"]
            )

            if lines_added > 0:
                await client.refresh_desktop_ui()
                await client.alert(
                    f"Container {normalized_scan} added\n"
                    f"Containers registered: {summary_after_scan['container_count']}\n"
                    f"Open lines: {summary_after_scan['open_line_count']}",
                    severity="info",
                )
                continue

            if container_was_already_registered:
                await client.alert(
                    f"Container {normalized_scan} is already registered on {current_shipment.get('reference')}",
                    severity="info",
                )
                continue

            await client.alert(
                f"No new shipment lines were added for {normalized_scan}. "
                "It may already be covered by the shipment hierarchy or have no shippable allocations.",
                severity="info",
            )
