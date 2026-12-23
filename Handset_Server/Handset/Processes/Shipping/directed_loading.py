from Handset_Server.diagnostic_http import handset_session

from Handset.Common.Flows.journeys import (
    api_headers,
    journey_label,
    move_journey_container,
    resolve_journey,
    transition_journey,
)


__version__ = "1.0.0"
__description__ = "Load planned containers onto an outbound journey in delivery sequence."
__name__ = "Directed Loading"
__default_handset_path__ = "2. Shipping/4. Directed Loading"


def _normalize(value):
    return str(value or "").strip()


def _status(journey):
    return _normalize(journey.get("status")).upper()


def _expected_containers(journey):
    """The unloaded containers of the next delivery group, as shown on the loading screen."""
    sequence = journey.get("next_delivery_sequence")
    expected = [
        str(container.get("id"))
        for shipment in journey.get("shipments") or []
        if shipment.get("delivery_sequence") == sequence
        for container in shipment.get("planned_containers") or []
        if not container.get("loaded")
    ]
    label = ", ".join(expected[:4]) or "none"
    if len(expected) > 4:
        label += f" (+{len(expected) - 4})"
    return label


async def start(client, user, config, **kwargs):
    await client.title(__name__)

    strict_container_selection = await config.get(
        "strict_container_selection",
        default=False,
        type="Boolean",
        description="Require the operator to scan the first suggested container in the current delivery group.",
    )
    allow_left_offs = await config.get(
        "allow_left_offs",
        default=False,
        type="Boolean",
        description="Allow loading to close while planned containers remain unloaded.",
    )
    allow_sequence_override = await config.get(
        "allow_sequence_override",
        default=False,
        type="Boolean",
        description="Allow this authorised process installation to load outside reverse delivery sequence.",
    )
    allow_reference_lookup = await config.get(
        "allow_reference_lookup",
        default=True,
        type="Boolean",
        description="Allow the operator to scan either the journey id or reference.",
    )

    headers = api_headers(client, include_content_type=True)
    stage = "scan_journey"
    async with handset_session() as session:
        while True:
            if stage == "scan_journey":
                journey_scan = await client.handset_input(
                    "Scan journey barcode or enter journey",
                    type="input",
                    options=["back"],
                )
                if str(journey_scan).strip().lower() == "back":
                    return {"status": "cancel", "outputs": {}}

                journey, error = await resolve_journey(
                    session,
                    headers,
                    journey_scan,
                    allow_reference_lookup=bool(allow_reference_lookup),
                )
                if journey is None:
                    await client.alert(error)
                elif _status(journey) == "LOADING":
                    stage = "scan_container"
                elif _status(journey) != "RELEASED":
                    await client.alert(f"Journey must be RELEASED or LOADING (status={_status(journey) or 'UNKNOWN'})")
                elif _normalize(journey.get("dock_assignment_status")).upper() != "CONFIRMED":
                    await client.alert("Journey requires a confirmed dock")
                else:
                    stage = "confirm_start"

            elif stage == "confirm_start":
                confirmation = await client.handset_input(
                    f"{journey_label(journey)}\n"
                    f"Dock: {journey.get('dock_location_id')}\n"
                    f"Vehicle: {journey.get('vehicle_reference') or 'not recorded'}\n"
                    "Start loading?",
                    type="buttons",
                    options=["back", "confirm"],
                )
                if str(confirmation).strip().lower() == "back":
                    stage = "scan_journey"
                    continue
                started, error = await transition_journey(
                    session,
                    headers,
                    journey.get("id"),
                    "START_LOADING",
                    expected_version=journey.get("version"),
                )
                if started is None:
                    # Kept from the original: a server error that reads "back" is not shown.
                    if error != "back":
                        await client.alert(error)
                    stage = "scan_journey"
                else:
                    journey = started
                    stage = "scan_container"

            elif stage == "scan_container":
                sequence = journey.get("next_delivery_sequence")
                container_scan = await client.handset_input(
                    f"{journey_label(journey)}\n"
                    f"Dock: {journey.get('dock_location_id') or 'unassigned'}\n"
                    f"Next delivery sequence: {sequence if sequence is not None else 'complete'}\n"
                    f"Expected: {_expected_containers(journey)}\n"
                    f"Loaded: {journey.get('loaded_container_count', 0)}/{journey.get('planned_container_count', 0)}\n"
                    "Scan root container",
                    type="input",
                    options=["unload", "change journey", "done"],
                )
                if str(container_scan).strip().lower() == "change journey":
                    stage = "scan_journey"
                elif str(container_scan).strip().lower() == "unload":
                    stage = "unload_container"
                elif str(container_scan).strip().lower() == "done":
                    closed, error = await transition_journey(
                        session,
                        headers,
                        journey.get("id"),
                        "CLOSE_LOADING",
                        allow_left_offs=bool(allow_left_offs),
                        expected_version=journey.get("version"),
                    )
                    if closed is None:
                        await client.alert(error)
                        continue
                    await client.refresh_desktop_ui()
                    await client.alert(
                        "Loading closed\n"
                        f"{journey_label(closed)}\n"
                        f"Left off: {len(closed.get('left_off_container_ids') or [])}",
                        severity="info",
                    )
                    return {
                        "status": "ok",
                        "outputs": {
                            "journey_id": closed.get("id"),
                            "reference": closed.get("reference"),
                            "loaded_container_count": closed.get("loaded_container_count"),
                            "left_off_container_ids": closed.get("left_off_container_ids") or [],
                        },
                    }
                elif not _normalize(container_scan):
                    await client.alert("Container id cannot be blank")
                else:
                    container_id = _normalize(container_scan)
                    loaded, error = await move_journey_container(
                        session,
                        headers,
                        journey.get("id"),
                        "LOAD",
                        container_id,
                        strict_selection=bool(strict_container_selection),
                        allow_sequence_override=bool(allow_sequence_override),
                        source="handset.directed_loading.load",
                    )
                    if loaded is None:
                        await client.alert(f"{container_id}: {error}")
                        continue
                    journey = loaded.get("snapshot") or journey
                    await client.refresh_desktop_ui()
                    if loaded.get("status") == "ALREADY_LOADED":
                        await client.alert(f"Container {container_id} is already loaded", severity="info")
                    else:
                        await client.alert(
                            f"Container {container_id} loaded\nDock: {journey.get('dock_location_id')}",
                            severity="info",
                        )

            # Every way out of unloading goes back to the journey scan once the journey is released again.
            elif stage == "unload_container":
                unload_scan = await client.handset_input("Scan loaded root container", type="input", options=["back"])
                if str(unload_scan).strip().lower() == "back":
                    stage = "scan_journey" if _status(journey) == "RELEASED" else "scan_container"
                else:
                    stage = "unload_destination"

            elif stage == "unload_destination":
                destination = await client.handset_input("Scan unload destination", type="input", options=["back"])
                if str(destination).strip().lower() == "back":
                    stage = "scan_journey" if _status(journey) == "RELEASED" else "scan_container"
                else:
                    stage = "unload_reason"

            elif stage == "unload_reason":
                reason = await client.handset_input(
                    "Enter unload reason code or skip",
                    type="input",
                    options=["skip", "back"],
                )
                if str(reason).strip().lower() == "back":
                    stage = "scan_journey" if _status(journey) == "RELEASED" else "scan_container"
                    continue
                unloaded, error = await move_journey_container(
                    session,
                    headers,
                    journey.get("id"),
                    "UNLOAD",
                    _normalize(unload_scan),
                    to_location_id=_normalize(destination),
                    reason_code=None if str(reason).strip().lower() == "skip" else _normalize(reason),
                    source="handset.directed_loading.unload",
                )
                if unloaded is None:
                    await client.alert(error)
                else:
                    await client.refresh_desktop_ui()
                    await client.alert(f"Container {_normalize(unload_scan)} unloaded", severity="info")
                    journey = unloaded.get("snapshot") or journey
                stage = "scan_journey" if _status(journey) == "RELEASED" else "scan_container"
