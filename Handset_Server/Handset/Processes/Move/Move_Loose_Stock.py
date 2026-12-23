import aiohttp
from Handset.Common.Flows._api import post_stock
from Handset_Server.diagnostic_http import handset_session
from Handset.Common.Flows.enter_product_qty import call as enter_product_qty
from Handset.Common.Flows.scan_product import call as scan_product
from runtime_config import API_BASE_URL

__version__ = "1.1.0"
__description__ = "Validate locations, product, quantity, and move loose stock"
__name__ = "Move Loose Stock"
__default_handset_path__ = "Move/Move Loose Stock"

DIRECTED_OVERRIDE_FORCE = "force_suggested_location"
DIRECTED_OVERRIDE_WARN = "allow_override_with_warning"
DIRECTED_OVERRIDE_ALLOW = "allow_override_without_warning"


def extract_items(payload):
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        data = payload.get("data") or {}
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            return data["items"]
        if isinstance(payload.get("items"), list):
            return payload["items"]
        if isinstance(payload.get("data"), list):
            return payload["data"]
    return []


def get_user_value(user, key, default=None):
    if isinstance(user, dict):
        return user.get(key, default)
    return getattr(user, key, default)


def _unwrap_data(payload):
    if isinstance(payload, dict):
        return payload.get("data", payload)
    return payload


def _build_headers(handset_token=None):
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if handset_token:
        headers["X-Handset-Token"] = handset_token
    return headers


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


def _format_candidate_locations(location_ids, max_items=4):
    if not location_ids:
        return "None"
    cleaned = [str(loc).strip() for loc in location_ids if str(loc).strip()]
    if not cleaned:
        return "None"
    return ", ".join(cleaned[:max_items])


def _layer_key(item):
    lot_id = item.get("lot_id")
    return (
        str(item.get("owner_id") or ""),
        int(lot_id) if lot_id not in (None, "") else None,
        str(item.get("expiry_date") or "") or None,
        str(item.get("condition_code") or "GOOD").strip().upper(),
    )


def _free_quantity(item):
    qty_value = item.get("unallocated_quantity")
    if qty_value is None:
        qty_value = item.get("quantity")
    return int(qty_value or 0)


def _layer_payload(layer):
    """Move exactly the chosen owner, lot, expiry and condition."""
    if not layer:
        return {}
    payload = {
        "match_layer": True,
        "lot_id": layer.get("lot_id"),
        "expiry_date": layer.get("expiry_date"),
        "condition_code": layer.get("condition_code") or "GOOD",
    }
    if layer.get("owner_id"):
        payload["owner_id"] = layer["owner_id"]
    return payload


def _group_loose_layers(items):
    """Free loose stock grouped by owner, lot, expiry and condition."""
    layers = {}
    for item in items:
        if not isinstance(item, dict) or item.get("container_id"):
            continue
        free = _free_quantity(item)
        if free <= 0:
            continue
        key = _layer_key(item)
        layer = layers.get(key)
        if layer is None:
            layer = layers[key] = {
                "owner_id": key[0] or None,
                "lot_id": key[1],
                "lot_code": item.get("lot_code"),
                "expiry_date": key[2],
                "condition_code": key[3],
                "free": 0,
                "inventory_id": None,
            }
        layer["free"] += free
        if layer["inventory_id"] is None:
            try:
                candidate_id = int(item.get("id"))
                if candidate_id > 0:
                    layer["inventory_id"] = candidate_id
            except (TypeError, ValueError):
                pass
    return list(layers.values())


def _layer_label(layer, show_owner=False):
    parts = []
    if show_owner and layer.get("owner_id"):
        parts.append(str(layer["owner_id"]))
    parts.append(f"Lot {layer['lot_code']}" if layer.get("lot_code") else "No lot")
    if layer.get("expiry_date"):
        parts.append(f"Exp {layer['expiry_date']}")
    if layer.get("condition_code") and layer["condition_code"] != "GOOD":
        parts.append(layer["condition_code"])
    parts.append(f"free {layer['free']}")
    return " / ".join(parts)


async def _load_loose_stock(session, headers, *, product_id, location_id):
    items = []
    page = 1
    while True:
        async with session.get(
            f"{API_BASE_URL}/inventory",
            params={
                "filter[product_id]": product_id,
                "filter[location_id]": location_id,
                # The move takes loose stock only.
                "filter[has_container]": "false",
                "include": "lot",
                "page[size]": 500,
                "page[number]": page,
            },
            headers=headers,
        ) as resp:
            if resp.status != 200:
                raise ValueError(f"Inventory lookup failed: {await _response_error(resp)}")
            payload = await resp.json()
        rows = extract_items(payload)
        items.extend(rows)
        meta = payload.get("meta") if isinstance(payload, dict) else {}
        total_pages = int((((meta or {}).get("page")) or {}).get("total_pages") or 1)
        if page >= total_pages or not rows:
            return items
        page += 1


async def _resolve_directed_destination(
    session,
    search_rule,
    inventory_id,
    handset_token=None,
    max_results=5,
):
    url = f"{API_BASE_URL}/directed-move/resolve"
    payload = {
        "searchRule": str(search_rule).strip(),
        "container_id": None,
        "inventory_id": int(inventory_id),
        "allowMultiple": True,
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


async def start(client, user, config, **kwargs):
    await client.title(__name__)
    headers = {"X-Handset-Token": client.handset_token} if hasattr(client, "handset_token") else {}
    _ = get_user_value(user, "id")

    from_location_setting = await _config_get(
        config,
        "From_Location",
        default=None,
        setting_type="String",
        description="If this is set, location will not need to be prompted and 'from' location will be defaulted.",
    )
    directed_search_rule = str(
        await _config_get(
            config,
            "directed_search_rule",
            default="",
            setting_type="String",
            description=(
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
            default=DIRECTED_OVERRIDE_WARN,
            setting_type="String",
            description=(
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

    state = "START"
    context = {
        "headers": headers,
        "from_location_setting": from_location_setting,
        "directed_search_rule": directed_search_rule,
        "directed_override_mode": directed_override_mode,
        "directed_inventory_id": None,
        "directed_suggested_location": None,
        "directed_candidate_locations": [],
        "to_location_source": "manual",
    }

    async with handset_session() as session:
        while state:
            if state == "START":
                context["directed_inventory_id"] = None
                context["directed_suggested_location"] = None
                context["directed_candidate_locations"] = []
                context["to_location_source"] = "manual"
                state = "IS_FROM_LOCATION_SET_2"

            elif state == "IS_FROM_LOCATION_SET_2":
                if context.get("from_location_setting"):
                    state = "SET_FROM_LOCATION"
                else:
                    state = "ENTER_LOCATION"

            elif state == "SET_FROM_LOCATION":
                context["from_location_id"] = context["from_location_setting"]
                state = "VALIDATE_LOCATION"

            elif state == "ENTER_LOCATION":
                response = await client.handset_input("Enter Location - Scan From Location", type="input", options=["back"])
                if response.lower() == "back":
                    state = "END_2"
                    continue
                context["from_location_id"] = response.strip()
                state = "VALIDATE_LOCATION"

            elif state == "VALIDATE_LOCATION":
                location_id = context.get("from_location_id")
                async with session.get(
                    f"{API_BASE_URL}/locations/{location_id}",
                    headers=headers
                ) as resp:
                    if resp.status == 200:
                        payload = await resp.json()
                        location = payload.get("data") if isinstance(payload, dict) else payload
                        if location:
                            context["from_location"] = location
                            state = "SCAN_SKU"
                        else:
                            await client.alert("Location not found")
                            if context.get("from_location_setting"):
                                state = "SET_FROM_LOCATION"
                            else:
                                state = "ENTER_LOCATION"
                    elif resp.status == 404:
                        await client.alert("Location not found")
                        if context.get("from_location_setting"):
                            state = "SET_FROM_LOCATION"
                        else:
                            state = "ENTER_LOCATION"
                    else:
                        await client.alert(f"Location lookup failed: {resp.status}")
                        if context.get("from_location_setting"):
                            state = "SET_FROM_LOCATION"
                        else:
                            state = "ENTER_LOCATION"

            elif state == "SCAN_SKU":
                product_result = await scan_product(
                    client,
                    user,
                    prompt="Scan SKU - Scan Product Code",
                    back_option="back",
                    session=session,
                    headers=headers,
                )
                if product_result["status"] == "cancel":
                    state = "IS_SETTING_FROM_LOCATION_SET"
                    continue
                context["product"] = product_result["outputs"]["product"]
                context["product_id"] = product_result["outputs"]["product_id"]
                context["sku_code"] = product_result["outputs"]["scanned_code"]
                context["directed_inventory_id"] = None
                context["directed_suggested_location"] = None
                context["directed_candidate_locations"] = []
                context["to_location_source"] = "manual"
                state = "ENTER_QUANTITY"

            elif state == "IS_SETTING_FROM_LOCATION_SET":
                if context.get("from_location_setting"):
                    state = "END_2"
                else:
                    state = "ENTER_LOCATION"

            elif state == "VALIDATE_PRODUCT":
                state = "SCAN_SKU"

            elif state == "ENTER_QUANTITY":
                qty_result = await enter_product_qty(
                    client,
                    user,
                    product_id=context.get("product_id"),
                    prompt="Enter Quantity",
                    back_option="back",
                    initial_uom_field="default_pick_uom",
                    session=session,
                    headers=headers,
                )
                if qty_result["status"] == "cancel":
                    state = "SCAN_SKU"
                    continue
                context["quantity"] = qty_result["outputs"]["base_qty"]
                context["directed_inventory_id"] = None
                context["directed_suggested_location"] = None
                context["directed_candidate_locations"] = []
                context["to_location_source"] = "manual"
                state = "CHECK_QTY"

            elif state == "CHECK_QTY":
                try:
                    items = await _load_loose_stock(
                        session,
                        headers,
                        product_id=context.get("product_id"),
                        location_id=context.get("from_location_id"),
                    )
                except Exception as e:
                    await client.alert(str(e))
                    state = "ENTER_QUANTITY"
                    continue

                layers = _group_loose_layers(items)
                context["layers"] = layers
                context["layer"] = None
                context["directed_inventory_id"] = None
                context["directed_suggested_location"] = None
                context["directed_candidate_locations"] = []
                context["to_location_source"] = "manual"

                if not layers:
                    await client.alert("No free loose stock of this product in the source location")
                    state = "ENTER_QUANTITY"
                elif len(layers) == 1:
                    context["layer"] = layers[0]
                    state = "CHECK_LAYER_QTY"
                else:
                    state = "SELECT_LAYER"

            elif state == "SELECT_LAYER":
                layers = context.get("layers") or []
                show_owner = len({layer.get("owner_id") for layer in layers}) > 1
                labels = [_layer_label(layer, show_owner) for layer in layers]
                response = await client.handset_input(
                    "Which stock was moved?",
                    type="select",
                    options=[*labels, "back"],
                )
                if str(response).strip().lower() == "back":
                    state = "ENTER_QUANTITY"
                    continue
                if response not in labels:
                    await client.alert("Choose one of the listed stock layers.")
                    continue
                context["layer"] = layers[labels.index(response)]
                state = "CHECK_LAYER_QTY"

            elif state == "CHECK_LAYER_QTY":
                layer = context["layer"]
                if layer["free"] < int(context.get("quantity") or 0):
                    await client.alert(
                        "Insufficient quantity in source location\n"
                        f"Free loose stock{' of this lot' if len(context.get('layers') or []) > 1 else ''}: {layer['free']}"
                    )
                    state = "ENTER_QUANTITY"
                    continue
                context["directed_inventory_id"] = layer.get("inventory_id")
                if context.get("directed_search_rule"):
                    state = "RESOLVE_DIRECTED_DESTINATION"
                else:
                    state = "SCAN_TO_LOCATION"

            elif state == "RESOLVE_DIRECTED_DESTINATION":
                directed_inventory_id = context.get("directed_inventory_id")
                if not directed_inventory_id:
                    await client.alert(
                        "No inventory record was found for directed lookup.\n"
                        "Enter destination manually.",
                        severity="info",
                    )
                    state = "SCAN_TO_LOCATION"
                    continue

                try:
                    directed_result = await _resolve_directed_destination(
                        session,
                        context["directed_search_rule"],
                        inventory_id=directed_inventory_id,
                        handset_token=client.handset_token if hasattr(client, "handset_token") else None,
                        max_results=5,
                    )
                except Exception as e:
                    if context.get("directed_override_mode") == DIRECTED_OVERRIDE_FORCE:
                        # The destination must be the directed one; never fall back to any location.
                        await client.alert(
                            f"Directed move lookup failed: {str(e)}\n"
                            "A directed destination is required. Try again."
                        )
                        state = "ENTER_QUANTITY"
                        continue
                    await client.alert(
                        f"Directed move lookup failed: {str(e)}\n"
                        "Enter destination manually."
                    )
                    state = "SCAN_TO_LOCATION"
                    continue

                result_status = str(directed_result.get("status") or "").strip().upper()
                result_location = str(directed_result.get("location_id") or "").strip()
                raw_candidates = directed_result.get("location_ids", [])
                if not isinstance(raw_candidates, list):
                    raw_candidates = []
                candidate_locations = [
                    str(candidate).strip()
                    for candidate in raw_candidates
                    if str(candidate).strip()
                ]
                if result_location and result_location not in candidate_locations:
                    candidate_locations.insert(0, result_location)
                context["directed_candidate_locations"] = candidate_locations

                if result_status == "MATCHED" and result_location:
                    context["directed_suggested_location"] = result_location
                    context["to_location_source"] = "manual"
                    state = "SCAN_TO_LOCATION"
                else:
                    context["directed_suggested_location"] = None
                    context["directed_candidate_locations"] = []
                    await client.alert("No directed destination match. Enter destination manually.", severity="info")
                    state = "SCAN_TO_LOCATION"

            elif state == "SCAN_TO_LOCATION":
                prompt = "Scan To Location"
                directed_suggested_location = context.get("directed_suggested_location")
                if directed_suggested_location:
                    prompt = f"Scan To Location (Suggested: {directed_suggested_location})"

                response = await client.handset_input(prompt, type="input", options=["back"])
                if response.lower() == "back":
                    state = "ENTER_QUANTITY"
                    continue
                context["to_location_id"] = response.strip()
                context["to_location_source"] = "manual"
                state = "VALIDATE_LOCATION2"

            elif state == "VALIDATE_LOCATION2":
                location_id = context.get("to_location_id")
                async with session.get(
                    f"{API_BASE_URL}/locations/{location_id}",
                    headers=headers
                ) as resp:
                    location = None
                    if resp.status == 200:
                        payload = await resp.json()
                        location = payload.get("data") if isinstance(payload, dict) else payload
                        lookup_error = None if location else "Destination location not found"
                    elif resp.status == 404:
                        lookup_error = "Destination location not found"
                    else:
                        lookup_error = f"Location lookup failed: {resp.status}"
                if lookup_error:
                    await client.alert(lookup_error)
                    if (
                        context.get("directed_suggested_location")
                        and _location_matches(location_id, context.get("directed_suggested_location"))
                        and context.get("directed_override_mode") != DIRECTED_OVERRIDE_FORCE
                    ):
                        # A forced suggestion is never dropped: a failed lookup
                        # must not let any destination through.
                        context["directed_suggested_location"] = None
                        context["directed_candidate_locations"] = []
                    state = "SCAN_TO_LOCATION"
                    continue
                context["to_location"] = location

                directed_suggested_location = context.get("directed_suggested_location")
                if directed_suggested_location and context.get("to_location_source") == "manual":
                    if (
                        context.get("directed_override_mode") == DIRECTED_OVERRIDE_FORCE
                        and not _location_matches(location_id, directed_suggested_location)
                    ):
                        await client.alert(
                            "Directed destination is required for this move.\n"
                            f"Required location: {directed_suggested_location}"
                        )
                        state = "SCAN_TO_LOCATION"
                        continue
                    if (
                        context.get("directed_override_mode") == DIRECTED_OVERRIDE_WARN
                        and not _location_matches(location_id, directed_suggested_location)
                    ):
                        warning_response = await client.handset_input(
                            f"Suggested location is {directed_suggested_location}.\n"
                            f"Continue with {location_id}?",
                            type="buttons",
                            options=["Yes", "No", "back"],
                        )
                        if str(warning_response).strip().lower() != "yes":
                            state = "SCAN_TO_LOCATION"
                            continue

                state = "MOVE_LOOSE_STOCK"

            elif state == "MOVE_LOOSE_STOCK":
                context["move_ok"] = False
                context["error_message"] = None
                async with post_stock(session,
                    f"{API_BASE_URL}/move/move-loose",
                    json={
                        "from_location_id": context.get("from_location_id"),
                        "item_code": context.get("product_id"),
                        "to_location_id": context.get("to_location_id"),
                        "quantity_to_move": context.get("quantity"),
                        "from_container": None,
                        "to_container": None,
                        **_layer_payload(context.get("layer")),
                    },
                    headers=headers
                ) as resp:
                    if resp.status == 200:
                        await client.refresh_desktop_ui()
                        context["move_ok"] = True
                    else:
                        try:
                            payload = await resp.json()
                        except Exception:
                            payload = None
                        if isinstance(payload, dict):
                            context["error_message"] = payload.get("message")
                        context["error_message"] = context.get("error_message") or "Move failed"
                state = "DECISION"

            elif state == "DECISION":
                if context.get("move_ok"):
                    state = "ALERT_SUCCESS"
                else:
                    state = "ALERT_FAIL"

            elif state == "ALERT_SUCCESS":
                await client.alert("Success!", severity="info")
                state = "IS_FROM_LOCATION_SET_2"

            elif state == "ALERT_FAIL":
                await client.alert(context.get("error_message") or "Fail (show error message)")
                state = "IS_FROM_LOCATION_SET_2"

            elif state == "END_2":
                return {"status": "ok", "outputs": {}}

            else:
                await client.alert("Unexpected state")
                return {"status": "error", "outputs": {}, "message": f"Unknown state: {state}"}
