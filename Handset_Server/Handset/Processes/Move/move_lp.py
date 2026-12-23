import asyncio
import aiohttp
from Handset_Server.diagnostic_http import handset_session
import SettingsManager
from urllib.parse import quote

from runtime_config import API_BASE_URL
from Handset.Common.Flows._api import post_stock

__version__ = "1.2.0"
__description__ = "Move a license plate (LP)"
__name__ = "Move LP"
__default_handset_path__ = "Move/Move LP"

DIRECTED_OVERRIDE_FORCE = "force_suggested_location"
DIRECTED_OVERRIDE_WARN = "allow_override_with_warning"
DIRECTED_OVERRIDE_ALLOW = "allow_override_without_warning"


def _normalize_csv_upper(value):
    if not value:
        return []
    return [item.strip().upper() for item in str(value).split(",") if item.strip()]


def _format_values(values):
    return ", ".join(values) if values else "None"


def _build_headers(handset_token=None):
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if handset_token:
        headers["X-Handset-Token"] = handset_token
    return headers


def _unwrap_data(payload):
    if isinstance(payload, dict):
        return payload.get("data", payload)
    return payload


async def _response_error(response):
    try:
        payload = await response.json()
        if isinstance(payload, dict):
            if payload.get("message"):
                return str(payload["message"])
            if payload.get("error"):
                return str(payload["error"])
    except Exception:
        pass
    text = await response.text()
    return text[:200] if text else f"HTTP {response.status}"


async def _get_container(session, container_id, handset_token=None):
    safe_container_id = quote(str(container_id).strip(), safe="")
    url = f"{API_BASE_URL}/containers/{safe_container_id}"
    async with session.get(url, headers=_build_headers(handset_token)) as response:
        if response.status == 200:
            payload = await response.json()
            return _unwrap_data(payload)
        if response.status == 404:
            raise ValueError(f"Container {container_id} not found")
        raise ValueError(await _response_error(response))


async def _get_location_context(session, location_id, handset_token=None):
    safe_location_id = quote(str(location_id).strip(), safe="")
    url = f"{API_BASE_URL}/locations/{safe_location_id}"
    async with session.get(url, params={"include": "areas"}, headers=_build_headers(handset_token)) as response:
        if response.status == 200:
            return _unwrap_data(await response.json())
        if response.status == 404:
            raise ValueError(f"Location {location_id} not found")
        raise ValueError(await _response_error(response))


async def _list_child_containers(session, parent_container_id, handset_token=None, page_size=200):
    url = f"{API_BASE_URL}/containers"
    headers = _build_headers(handset_token)
    page_number = 1
    all_rows = []

    while True:
        params = {
            "filter[parent_container_id]": str(parent_container_id),
            "page[number]": str(page_number),
            "page[size]": str(page_size),
        }
        async with session.get(url, headers=headers, params=params) as response:
            if response.status != 200:
                raise ValueError(await _response_error(response))
            payload = await response.json()
            rows = payload.get("data", []) if isinstance(payload, dict) else []
            meta = payload.get("meta", {}) if isinstance(payload, dict) else {}
            page = meta.get("page", {}) if isinstance(meta, dict) else {}
            total_pages = int(page.get("total_pages", 1) or 1)
            all_rows.extend(rows if isinstance(rows, list) else [])
            if page_number >= total_pages:
                break
            page_number += 1

    return all_rows


async def _resolve_container_hierarchy_context(session, container_id, handset_token=None):
    """
    Resolve location/area context using existing containers endpoints only.

    Current warehouse rule: one-level nesting only (parent -> direct children).
    TODO: When deep nesting is enabled, expand this back to recursive traversal.

    Uses:
    - GET /api/containers/<id>
    - GET /api/containers/?filter[parent_container_id]=...
    - GET /api/locations/<id>?include=areas
    """
    locations = set()

    root = await _get_container(session, container_id, handset_token)
    root_location_id = root.get("location_id") if isinstance(root, dict) else None
    if root_location_id:
        locations.add(str(root_location_id))

    # One-level nesting: include only direct children.
    children = await _list_child_containers(session, str(container_id), handset_token=handset_token)
    for child in children:
        if not isinstance(child, dict):
            continue
        child_location_id = child.get("location_id")
        if child_location_id:
            locations.add(str(child_location_id))

    area_ids = set()
    for location_id in sorted(locations):
        location_context = await _get_location_context(session, location_id, handset_token=handset_token)
        for area_id in (location_context.get("area_ids", []) or []):
            if area_id:
                area_ids.add(str(area_id))

    return {
        "location_ids": sorted(locations),
        "area_ids": sorted(area_ids),
    }


def _has_allowed_value(actual_value, allowed_values):
    if not allowed_values:
        return True
    normalized = str(actual_value or "").strip().upper()
    return bool(normalized and normalized in allowed_values)


def _has_allowed_area(actual_area_ids, allowed_area_ids):
    if not allowed_area_ids:
        return True
    actual = {str(area).strip().upper() for area in (actual_area_ids or []) if str(area).strip()}
    return bool(actual.intersection(set(allowed_area_ids)))


def _normalize_prevent_move_mode(value):
    # Backward-compatible bool support
    if isinstance(value, bool):
        return (
            "disallow_if_container_contains_allocated_stock"
            if value
            else "allow_all_stock_moves"
        )
    if value is None:
        return "disallow_if_container_contains_allocated_stock"

    normalized = str(value).strip().lower()
    direct_map = {
        "allow_all_stock_moves": "allow_all_stock_moves",
        "disallow_if_container_contains_allocated_stock": "disallow_if_container_contains_allocated_stock",
    }
    if normalized in direct_map:
        return direct_map[normalized]

    # Label-style and shorthand aliases
    if normalized in {
        "allow all stock moves",
        "allow_all",
        "allow",
        "none",
        "off",
    }:
        return "allow_all_stock_moves"
    if normalized in {
        "disallow if container contains allocated stock",
        "allocated_only",
        "allocated",
        "disallow_allocated",
    }:
        return "disallow_if_container_contains_allocated_stock"
    if normalized == "strict":
        return "disallow_if_container_contains_allocated_stock"

    # Safe default
    return "disallow_if_container_contains_allocated_stock"


async def _get_container_allocation_summary(session, container_id, handset_token=None):
    safe_container_id = quote(str(container_id).strip(), safe="")
    url = f"{API_BASE_URL}/containers/{safe_container_id}"
    async with session.get(url, params={"include": "allocation-summary"}, headers=_build_headers(handset_token)) as response:
        if response.status == 200:
            payload = _unwrap_data(await response.json())
            return payload.get("allocation_summary", {})
        if response.status == 404:
            raise ValueError(f"Container {container_id} not found")
        raise ValueError(await _response_error(response))


async def _config_get(
    config,
    key,
    default,
    setting_type,
    description,
    options=None,
    category=None,
    sort_order=None,
    order=None,
):
    kwargs = {
        "default": default,
        "type": setting_type,
        "description": description,
    }
    if category is not None:
        kwargs["category"] = category
    effective_sort_order = sort_order if sort_order is not None else order
    if effective_sort_order is not None:
        kwargs["sort_order"] = effective_sort_order
    if options is None:
        return await config.get(key, **kwargs)

    try:
        return await config.get(key, options=options, **kwargs)
    except TypeError as e:
        # Backward compatibility for older handset server processes that still
        # use SettingsManager.get(...) without the options parameter.
        if "unexpected keyword argument 'options'" not in str(e):
            raise
        return await config.get(key, **kwargs)


def _normalize_directed_override_mode(value):
    if value is None:
        return DIRECTED_OVERRIDE_WARN

    normalized = str(value).strip().lower()
    direct_map = {
        DIRECTED_OVERRIDE_FORCE: DIRECTED_OVERRIDE_FORCE,
        DIRECTED_OVERRIDE_WARN: DIRECTED_OVERRIDE_WARN,
        DIRECTED_OVERRIDE_ALLOW: DIRECTED_OVERRIDE_ALLOW,
    }
    if normalized in direct_map:
        return direct_map[normalized]

    if normalized in {"force", "enforce", "required", "locked"}:
        return DIRECTED_OVERRIDE_FORCE
    if normalized in {"warn", "warning", "allow_with_warning"}:
        return DIRECTED_OVERRIDE_WARN
    if normalized in {"allow", "none", "silent", "allow_without_warning"}:
        return DIRECTED_OVERRIDE_ALLOW

    return DIRECTED_OVERRIDE_WARN


def _location_matches(location_a, location_b):
    return str(location_a or "").strip().upper() == str(location_b or "").strip().upper()


async def _resolve_directed_destination(
    session,
    search_rule,
    handset_token=None,
    container_id=None,
    inventory_id=None,
    allow_multiple=False,
    max_results=5,
):
    url = f"{API_BASE_URL}/directed-move/resolve"
    payload = {
        "searchRule": str(search_rule).strip(),
        "container_id": str(container_id).strip() if container_id is not None else None,
        "inventory_id": int(inventory_id) if inventory_id is not None else None,
        "allowMultiple": bool(allow_multiple),
        "maxResults": int(max_results),
    }
    async with session.post(url, json=payload, headers=_build_headers(handset_token)) as response:
        if response.status != 200:
            raise ValueError(await _response_error(response))
        payload = await response.json()
        data = _unwrap_data(payload)
        if not isinstance(data, dict):
            raise ValueError("Directed move response is malformed")
        return data


async def start(client, user, config: SettingsManager):
    await client.title("Move License Plate")

    allowed_container_types = _normalize_csv_upper(
        await _config_get(
            config,
            "allowed_container_types",
            "",
            "String",
            (
                "Comma separated list of allowed container types to pick up. "
                "If blank, all container types are allowed."
            ),
        )
    )
    allowed_pickup_areas = _normalize_csv_upper(
        await _config_get(
            config,
            "allowed_pickup_areas",
            "",
            "String",
            (
                "Comma separated list of allowed FROM areas for pickup. "
                "If blank, all pickup areas are allowed."
            ),
        )
    )
    allowed_dropoff_areas = _normalize_csv_upper(
        await _config_get(
            config,
            "allowed_dropoff_areas",
            "",
            "String",
            (
                "Comma separated list of allowed TO areas for dropoff. "
                "If blank, all dropoff areas are allowed."
            ),
        )
    )
    prevent_move_if_allocated = _normalize_prevent_move_mode(
        await _config_get(
            config,
            "prevent_move_if_allocated",
            "disallow_if_container_contains_allocated_stock",
            "String",
            (
                "Move-block policy for allocated stock in the scanned container hierarchy. "
                "Allowed values: "
                "allow_all_stock_moves, "
                "disallow_if_container_contains_allocated_stock."
            ),
            options=[
                "allow_all_stock_moves",
                "disallow_if_container_contains_allocated_stock",
            ],
        )
    )
    directed_search_rule = str(
        await _config_get(
            config,
            "directed_search_rule",
            "",
            "String",
            (
                "Directed move search rule code. "
                "If blank, directed move suggestion is disabled."
            ),
        )
        or ""
    ).strip()
    directed_override_mode = _normalize_directed_override_mode(
        await _config_get(
            config,
            "directed_override_behavior",
            DIRECTED_OVERRIDE_WARN,
            "String",
            (
                "How to handle destination override when a directed location is suggested. "
                "force_suggested_location = require suggested location; "
                "allow_override_with_warning = allow override after warning; "
                "allow_override_without_warning = allow override silently."
            ),
            options=[
                DIRECTED_OVERRIDE_FORCE,
                DIRECTED_OVERRIDE_WARN,
                DIRECTED_OVERRIDE_ALLOW,
            ],
        )
    )

    # Stage tracks users current position in task
    stage = "input_container"
    container_id = None
    new_location_id = None
    selected_location_source = "manual"
    directed_suggested_location = None
    directed_candidate_locations = []

    async with handset_session() as session:
        while True:

            # User enters a container
            if stage == "input_container":
                while True:
                    container_id = await client.handset_input("Enter or Scan Container ID", type="input", options=['back'])
                    if container_id == 'back':
                        return

                    container_id = str(container_id).strip()
                    if not container_id:
                        await client.alert("Container ID cannot be blank")
                        continue

                    requires_container_lookup = bool(allowed_container_types or allowed_pickup_areas)
                    if requires_container_lookup:
                        try:
                            container_data = await _get_container(session, container_id, client.handset_token)
                        except Exception as e:
                            await client.alert(f"Error: {str(e)}")
                            continue

                        container_type = str(container_data.get("type_id") or "").strip().upper()
                        if not _has_allowed_value(container_type, allowed_container_types):
                            await client.alert(
                                "Container type is not allowed.\n"
                                f"Container type: {container_type or 'None'}\n"
                                f"Allowed types: {_format_values(allowed_container_types)}"
                            )
                            continue

                        if allowed_pickup_areas:
                            try:
                                container_context = await _resolve_container_hierarchy_context(
                                    session,
                                    container_id,
                                    client.handset_token,
                                )
                            except Exception as e:
                                await client.alert(f"Error: {str(e)}")
                                continue

                            from_location_ids = container_context.get("location_ids", []) or []
                            from_area_ids = container_context.get("area_ids", []) or []
                            if not from_location_ids:
                                await client.alert(
                                    "Could not determine current container location for pickup-area validation."
                                )
                                continue
                            if not _has_allowed_area(from_area_ids, allowed_pickup_areas):
                                await client.alert(
                                    "Container is not in an allowed pickup area.\n"
                                    f"Current area(s): {_format_values(from_area_ids)}\n"
                                    f"Allowed pickup areas: {_format_values(allowed_pickup_areas)}"
                                )
                                continue

                    if prevent_move_if_allocated != "allow_all_stock_moves":
                        try:
                            allocation_summary = await _get_container_allocation_summary(
                                session,
                                container_id,
                                client.handset_token,
                            )
                        except Exception as e:
                            await client.alert(f"Error: {str(e)}")
                            continue

                        active_counts = allocation_summary.get("active_allocation_counts", {}) or {}
                        allocated_count = sum(int(count or 0) for count in active_counts.values())

                        should_block = (
                            prevent_move_if_allocated
                            == "disallow_if_container_contains_allocated_stock"
                            and allocated_count > 0
                        )

                        if should_block:
                            await client.alert(
                                "Move blocked due to allocation policy.\n"
                                f"Allocated: {allocated_count}\n"
                                f"Policy: {prevent_move_if_allocated}"
                            )
                            continue

                    new_location_id = None
                    selected_location_source = "manual"
                    directed_suggested_location = None
                    directed_candidate_locations = []

                    if directed_search_rule:
                        stage = "resolve_directed_destination"
                    else:
                        stage = "input_location"
                    break

            elif stage == "resolve_directed_destination":
                try:
                    directed_result = await _resolve_directed_destination(
                        session,
                        directed_search_rule,
                        handset_token=client.handset_token,
                        container_id=container_id,
                        inventory_id=None,
                        allow_multiple=False,
                        max_results=1,
                    )
                except Exception as e:
                    await client.alert(
                        f"Directed move lookup failed: {str(e)}\n"
                        "Enter destination manually."
                    )
                    stage = "input_location"
                    continue

                result_status = str(directed_result.get("status") or "").strip().upper()
                result_location = str(directed_result.get("location_id") or "").strip()

                if result_status == "MATCHED" and result_location:
                    directed_suggested_location = result_location
                    stage = "input_location"
                else:
                    directed_suggested_location = None
                    directed_candidate_locations = []
                    await client.alert("No directed destination match. Enter destination manually.", severity="info")
                    stage = "input_location"

            # User enters a new location
            elif stage == "input_location":
                while True:
                    prompt = "Enter New Location ID"
                    if directed_suggested_location:
                        prompt = f"Enter New Location ID (Suggested: {directed_suggested_location})"

                    new_location_id = await client.handset_input(prompt, type="input", options=['back'])
                    if new_location_id == 'back':
                        stage = "input_container"
                        break

                    new_location_id = str(new_location_id).strip()
                    if not new_location_id:
                        await client.alert("Location ID cannot be blank")
                        continue

                    selected_location_source = "manual"
                    stage = "validate_location"
                    break

            elif stage == "validate_location":
                try:
                    to_context = await _get_location_context(session, new_location_id, client.handset_token)
                except Exception as e:
                    if selected_location_source == "directed":
                        await client.alert(
                            f"Directed destination is invalid: {str(e)}\n"
                            "Enter destination manually."
                        )
                        directed_suggested_location = None
                        directed_candidate_locations = []
                    else:
                        if directed_suggested_location and _location_matches(new_location_id, directed_suggested_location):
                            directed_suggested_location = None
                            directed_candidate_locations = []
                        await client.alert(f"Error: {str(e)}")
                    stage = "input_location"
                    continue

                if allowed_dropoff_areas:
                    to_area_ids = to_context.get("area_ids", [])
                    if not _has_allowed_area(to_area_ids, allowed_dropoff_areas):
                        if selected_location_source == "directed":
                            await client.alert(
                                "Directed suggestion is not in an allowed dropoff area.\n"
                                f"Location area(s): {_format_values(to_area_ids)}\n"
                                f"Allowed dropoff areas: {_format_values(allowed_dropoff_areas)}\n"
                                "Enter destination manually."
                            )
                            directed_suggested_location = None
                            directed_candidate_locations = []
                        else:
                            if directed_suggested_location and _location_matches(new_location_id, directed_suggested_location):
                                directed_suggested_location = None
                                directed_candidate_locations = []
                            await client.alert(
                                "Destination is not in an allowed dropoff area.\n"
                                f"Location area(s): {_format_values(to_area_ids)}\n"
                                f"Allowed dropoff areas: {_format_values(allowed_dropoff_areas)}"
                            )
                        stage = "input_location"
                        continue

                if directed_suggested_location and selected_location_source == "manual":
                    if (
                        directed_override_mode == DIRECTED_OVERRIDE_FORCE
                        and not _location_matches(new_location_id, directed_suggested_location)
                    ):
                        await client.alert(
                            "Directed destination is required for this move.\n"
                            f"Required location: {directed_suggested_location}"
                        )
                        stage = "input_location"
                        continue

                    if (
                        directed_override_mode == DIRECTED_OVERRIDE_WARN
                        and not _location_matches(new_location_id, directed_suggested_location)
                    ):
                        warning_response = await client.handset_input(
                            f"Suggested location is {directed_suggested_location}.\n"
                            f"Continue with {new_location_id}?",
                            type="buttons",
                            options=["Yes", "No", "back"],
                        )
                        if str(warning_response).strip().lower() != "yes":
                            stage = "input_location"
                            continue

                stage = "move_container"

            # Perform the move operation
            elif stage == "move_container":
                try:
                    # Complete Move
                    move_message = await post_move(
                        container_id,
                        new_location_id,
                        client.handset_token,
                        allocation_policy=prevent_move_if_allocated,
                    )
                    await client.refresh_desktop_ui()
                    await client.alert(move_message, severity="info")
                    stage = "input_container"

                except Exception as e:
                    print(e)
                    print("CRITICAL ERROR")
                    await client.alert(f"Error: {str(e)}")
                    stage = "input_location"

            else:
                await client.alert("Flow Error")
                break

async def post_move(container_id, new_location_id, handset_token=None, allocation_policy=None):
    print("posting...")
    # Prepare headers with handset token for authentication
    headers = {'Content-Type': 'application/json'}
    if handset_token:
        headers['X-Handset-Token'] = handset_token
    
    async with handset_session() as session:
        payload = {
            "container_ids": [container_id],
            "to_location_id": new_location_id,
            "mode": "atomic",
        }
        if allocation_policy is not None:
            payload['allocation_policy'] = allocation_policy
        try:
            print(payload)
            async with post_stock(session, f"{API_BASE_URL}/containers/movements", json=payload, headers=headers) as response:
                if response.status == 422 or response.status == 400:
                    # Handle unprocessable entity
                    content = await response.json()
                    message = content.get('message', 'No message provided')
                    raise ValueError(message)
                elif response.status == 200:
                    print("SUCCESS")
                    return "Success: Container moved"
                else:
                    content = await response.json()
                    message = content.get('message', 'No message provided')
                    raise ValueError(message)
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            # Never report success: the move may not have happened (or may
            # have, if the response was lost), so the operator must check.
            raise ValueError(
                f"Network Error: {e or type(e).__name__}. The move was not confirmed; "
                f"check where container {container_id} is before retrying."
            ) from e
