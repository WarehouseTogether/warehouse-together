from decimal import Decimal

from Handset.Common.Flows._api import build_headers, extract_data, response_failure
from Handset.Common.Flows.scan_location import call as scan_location
from Handset_Server.diagnostic_http import handset_session
from runtime_config import API_BASE_URL

__version__ = "1.0.0"
__description__ = "Pick whole pallets from reserve and take them straight to a marshalling lane"
__name__ = "Full Pallet Picking"
__default_handset_path__ = "3. Pick/3. Full Pallet Picking"

MAX_LOST_CLAIMS = 5


def _format_qty(value):
    quantity = Decimal(str(value or 0))
    return str(int(quantity)) if quantity == quantity.to_integral_value() else str(quantity)


def _normalize(value):
    return str(value or "").strip().upper()


async def _request(session, method, path, *, headers, **kwargs):
    async with session.request(method, f"{API_BASE_URL}{path}", headers=headers, **kwargs) as response:
        if 200 <= response.status < 300:
            return extract_data(await response.json())
        raise await response_failure(response)


async def _next_pick(session, headers, user_id, subtypes):
    """The user's unfinished pallet first, then the next released one. None when there is no work."""
    try:
        return await _request(
            session, "GET", "/tasks/next", headers=headers,
            params={
                "unit": "detail",
                "filter[user_id]": user_id,
                "filter[task_type]": "PICK",
                "filter[task_subtype]": subtypes,
                "prefer": "in_progress",
            },
        )  # fmt: skip
    except RuntimeError as exc:
        if getattr(exc, "status", None) == 404:
            return None
        raise


async def _release(client, session, headers, task_id):
    try:
        await _request(
            session, "POST", "/tasks/release", headers=headers,
            json={"task_ids": [task_id], "status": "RELEASED", "clear": ["user_id"]},
        )  # fmt: skip
    except Exception as exc:
        await client.alert(f"Task {task_id} is still assigned to you: {str(exc)[:120]}")


async def _scan_pallet(client, pallet, description, quantity):
    """True once the allocated pallet is scanned, False on back."""
    while True:
        answer = await client.handset_input(
            f"Scan Pallet {pallet}\n{description}\nQty {_format_qty(quantity)} (full pallet)",
            type="input",
            options=["back"],
        )
        if str(answer).strip().lower() == "back":
            return False
        if _normalize(answer) == _normalize(pallet):
            return True
        await client.alert(f"Wrong pallet. Expected {pallet}")


async def start(client, user, config, **kwargs):
    await client.title(__name__)
    headers = build_headers(client)
    user_id = user.get("id")
    subtypes = [
        subtype.strip().upper()
        for subtype in str(await config.get(
            "task_subtype_filter",
            default="FULL_PALLET",
            type="String",
            description="Comma-separated task subtypes eligible for full pallet picking.",
        ) or "").split(",")
        if subtype.strip()
    ]  # fmt: skip
    staging_location_id = str(await config.get(
        "staging_location_id",
        default="",
        type="String",
        description="Marshalling lane where pallets are dropped. If blank, the picker chooses by scanning a location.",
    ) or "").strip()  # fmt: skip
    if not subtypes:
        await client.alert("task_subtype_filter is required for Full Pallet Picking")
        return {"status": "error", "outputs": {}, "message": "Missing task_subtype_filter setting"}

    picked = 0
    lost_claims = 0
    async with handset_session() as session:
        while True:
            task_id = None
            try:
                work = await _next_pick(session, headers, user_id, subtypes)
                if not work:
                    await client.alert("No full pallets to pick", severity="info")
                    return {"status": "ok" if picked else "cancel", "outputs": {"pallets": picked}}
                task, detail = work["task_header"], work["task_detail"]

                if _normalize(task.get("status")).replace(" ", "_") != "IN_PROGRESS":
                    try:
                        await _request(
                            session, "POST", "/tasks/claim", headers=headers,
                            json={"task_ids": [task["id"]], "user_id": user_id, "set_status": "IN_PROGRESS"},
                        )  # fmt: skip
                    except RuntimeError as exc:
                        # Another picker took it first: offer the next pallet.
                        if getattr(exc, "status", None) == 409 and lost_claims < MAX_LOST_CLAIMS:
                            lost_claims += 1
                            continue
                        raise
                    await client.refresh_desktop_ui()
                task_id, lost_claims = task["id"], 0

                source = detail.get("effective_from_location_id") or detail.get("from_location_id")
                pallet = detail.get("effective_from_container_id") or detail.get("from_container_id")
                done = Decimal(str(detail.get("actual_quantity") or 0))
                quantity = Decimal(str(detail.get("planned_quantity") or 0)) - done
                if not pallet:
                    raise ValueError(f"Task {task_id} has no pallet to pick")
                try:
                    product = await _request(session, "GET", f"/products/{detail['product_id']}", headers=headers)
                    description = product.get("description") or detail["product_id"]
                except RuntimeError:
                    description = detail["product_id"]

                stage = "location"
                while stage != "done":
                    if stage == "location":
                        result = await scan_location(
                            client, user, prompt=f"Scan Location {source}\nPallet {pallet}\n{description}",
                            expected_location_id=source, session=session, headers=headers,
                        )  # fmt: skip
                        if result["status"] != "ok":
                            await _release(client, session, headers, task_id)
                            await client.refresh_desktop_ui()
                            return {"status": "cancel", "outputs": {"pallets": picked}}
                        stage = "pallet"
                    elif stage == "pallet":
                        stage = "lane" if await _scan_pallet(client, pallet, description, quantity) else "location"
                    else:
                        lane = f"Lane {staging_location_id}" if staging_location_id else "Marshalling Lane"
                        result = await scan_location(
                            client, user, prompt=f"Take {pallet} to marshalling\nScan {lane}",
                            expected_location_id=staging_location_id, session=session, headers=headers,
                        )  # fmt: skip
                        if result["status"] != "ok":
                            stage = "pallet"
                            continue
                        lane_id = result["outputs"]["location"].get("id") or staging_location_id
                        await _request(
                            session, "POST", f"/task-details/{detail['id']}/complete", headers=headers,
                            json={
                                "user_id": user_id,
                                "actual_qty": _format_qty(quantity),
                                "expected_actual_quantity": _format_qty(done),
                                "from_location_id": source,
                                "to_location_id": lane_id,
                                "to_container_id": pallet,
                            },
                        )  # fmt: skip
                        picked += 1
                        stage = "done"
                await client.refresh_desktop_ui()
                await client.alert(f"Pallet {pallet} is in {lane_id}", severity="info")
            except Exception as exc:
                await client.alert(f"Full pallet picking error: {str(exc)[:160]}")
                if task_id is not None:
                    await _release(client, session, headers, task_id)
                return {"status": "error", "outputs": {"pallets": picked}, "message": str(exc)}
