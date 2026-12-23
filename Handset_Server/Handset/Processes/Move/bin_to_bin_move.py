import asyncio
import sys
import requests
import json
import aiohttp
from Handset.Common.Flows._api import post_stock
from Handset_Server.diagnostic_http import handset_session
from Handset.Common.Flows._api import get_location, extract_data, response_error
from configparser import ConfigParser
import SettingsManager

from runtime_config import API_BASE_URL

__version__  = "1.1.0"
__description__  = "Move all contents from one bin to another"
__name__ = "Bin to Bin Move"
__default_handset_path__ = "Move/Bin to Bin Move"


ALLOCATED_POLICY_BLOCK = "BLOCK"
ALLOCATED_POLICY_MOVE = "MOVE"
ALLOCATED_POLICY_DEALLOCATE = "DEALLOCATE"
ALLOCATED_POLICY_LEAVE = "UNALLOCATED_ONLY"
ALLOCATED_POLICIES = [
    ALLOCATED_POLICY_BLOCK,
    ALLOCATED_POLICY_MOVE,
    ALLOCATED_POLICY_DEALLOCATE,
    ALLOCATED_POLICY_LEAVE,
]
COMMITTED_POLICIES = [ALLOCATED_POLICY_BLOCK, ALLOCATED_POLICY_MOVE]


async def start(client, user, config: SettingsManager):

    await client.title("Bin to Bin Move")

    allocated_policy = str(
        await config.get(
            "allocated_stock_policy",
            default=ALLOCATED_POLICY_BLOCK,
            type="String",
            description=(
                "Allocated stock in the FROM bin: BLOCK refuses the move, MOVE takes allocations "
                "(and their pick work) with the stock, DEALLOCATE releases allocations and moves "
                "everything, UNALLOCATED_ONLY moves only free stock and leaves allocated stock behind."
            ),
            category="General",
            order=10,
            options=ALLOCATED_POLICIES,
        )
        or ALLOCATED_POLICY_BLOCK
    ).strip().upper()
    if allocated_policy not in ALLOCATED_POLICIES:
        await client.alert(f"allocated_stock_policy must be one of {', '.join(ALLOCATED_POLICIES)}.")
        return
    committed_policy = str(
        await config.get(
            "committed_stock_policy",
            default=ALLOCATED_POLICY_BLOCK,
            type="String",
            description=(
                "With DEALLOCATE: picked or packed stock cannot be deallocated, so either BLOCK the "
                "whole move or MOVE that stock with its allocation."
            ),
            category="General",
            order=20,
            options=COMMITTED_POLICIES,
        )
        or ALLOCATED_POLICY_BLOCK
    ).strip().upper()
    if committed_policy not in COMMITTED_POLICIES:
        await client.alert(f"committed_stock_policy must be one of {', '.join(COMMITTED_POLICIES)}.")
        return

    # Stage tracks users current position in task
    stage = "input_from_location"
    from_location_id = None
    to_location_id = None

    while True:

        # User enters a from location
        if stage == "input_from_location":
            while True:
                from_location_id = await client.handset_input("Scan FROM Location", type="input", options=['back'])
                if from_location_id == 'back':
                    return
                
                # Validate from location
                validation = await validate_bin(from_location_id, client.handset_token)
                if not validation.get('exists'):
                    await client.alert("Location not found")
                    continue
                if not validation.get('has_stock'):
                    await client.alert("Location has no stock")
                    continue
                
                stage = "input_to_location"
                break

        # User enters a to location
        elif stage == "input_to_location":
            while True:
                to_location_id = await client.handset_input("Scan TO Location", type="input", options=['back'])
                if to_location_id == 'back':
                    stage = "input_from_location"
                    break
                
                # Validate to location
                validation = await validate_bin(to_location_id, client.handset_token)
                if not validation.get('exists'):
                    await client.alert("Location not found")
                    continue
                
                stage = "confirm_move"
                break
        
        # User confirms the move
        elif stage == "confirm_move":
            try:
                allocated_qty = await bin_allocated_quantity(from_location_id, client.handset_token)
            except Exception as e:
                await client.alert(f"Could not check allocated stock: {e}")
                stage = "input_to_location"
                continue
            prompt = _confirm_prompt(from_location_id, to_location_id, allocated_qty, allocated_policy)
            if prompt is None:
                await client.alert(
                    f"{allocated_qty} unit(s) in {from_location_id} are allocated. "
                    "Bin move is not allowed while it holds allocated stock."
                )
                stage = "input_to_location"
                continue
            action = await client.handset_input(
                prompt,
                type="buttons",
                options=["Confirm", "Back"]
            )
            if action == "Back":
                stage = "input_to_location"
            else:
                stage = "perform_move"

        # Perform the move operation
        elif stage == "perform_move":
            try:
                # Complete Move
                move_message = await post_move_bin(
                    from_location_id,
                    to_location_id,
                    client.handset_token,
                    allocated_policy=allocated_policy,
                    committed_policy=committed_policy,
                )
                await client.refresh_desktop_ui()
                await client.alert(move_message, severity="info")
                stage = "input_from_location"

            except Exception as e:
                print(e)
                print("CRITICAL ERROR")
                await client.alert(f"Error: {str(e)}")
                stage = "input_to_location"

        else:
            await client.alert("Flow Error")
            break

async def validate_bin(bin_id, handset_token=None):
    # Prepare headers with handset token for authentication
    headers = {'Content-Type': 'application/json'}
    if handset_token:
        headers['X-Handset-Token'] = handset_token
    
    async with handset_session() as session:
        try:
            location, error = await get_location(session, headers, bin_id)
            if location is None:
                return {"exists": False, "has_stock": False}
            async with session.get(
                f"{API_BASE_URL}/inventory",
                params={"filter[location_id]": bin_id, "filter[qty_min]": 1, "page[size]": 1},
                headers=headers,
            ) as response:
                if response.status != 200:
                    raise ValueError(await response_error(response))
                return {"exists": True, "has_stock": bool(extract_data(await response.json()))}
        except Exception as e:
            print(f"Validation error: {e}")
            return {"exists": False, "has_stock": False}

def _confirm_prompt(from_location_id, to_location_id, allocated_qty, allocated_policy):
    """The confirm text, or None when the policy refuses a bin with allocated stock."""
    if not allocated_qty:
        return f"Move all from {from_location_id} to {to_location_id}?"
    if allocated_policy == ALLOCATED_POLICY_BLOCK:
        return None
    if allocated_policy == ALLOCATED_POLICY_MOVE:
        return (
            f"Move all from {from_location_id} to {to_location_id}?\n"
            f"{allocated_qty} allocated unit(s) move with their allocations."
        )
    if allocated_policy == ALLOCATED_POLICY_DEALLOCATE:
        return (
            f"Move all from {from_location_id} to {to_location_id}?\n"
            f"{allocated_qty} allocated unit(s) will be deallocated."
        )
    return (
        f"Move FREE stock from {from_location_id} to {to_location_id}?\n"
        f"{allocated_qty} allocated unit(s) must stay in {from_location_id}."
    )


def _move_result_message(result):
    lines = [f"Success: {int(result.get('moved_quantity') or 0)} unit(s) moved"]
    if result.get("moved_allocated_quantity"):
        lines.append(f"Allocated moved: {int(result['moved_allocated_quantity'])}")
    if result.get("released_allocation_ids"):
        lines.append(f"Allocations released: {len(result['released_allocation_ids'])}")
    if result.get("left_allocated_quantity"):
        lines.append(f"Allocated left behind: {int(result['left_allocated_quantity'])}")
    return "\n".join(lines)


async def bin_allocated_quantity(bin_id, handset_token=None):
    """Units in the bin that are reserved (allocated, picked or packed)."""
    headers = {'Content-Type': 'application/json'}
    if handset_token:
        headers['X-Handset-Token'] = handset_token
    allocated = 0
    page = 1
    async with handset_session() as session:
        while True:
            async with session.get(
                f"{API_BASE_URL}/inventory",
                params={"filter[location_id]": bin_id, "page[size]": 500, "page[number]": page},
                headers=headers,
            ) as response:
                if response.status != 200:
                    raise ValueError(await response_error(response))
                payload = await response.json()
            rows = [row for row in extract_data(payload) or [] if isinstance(row, dict)]
            allocated += sum(int(row.get("allocated_quantity") or 0) for row in rows)
            meta = payload.get("meta") if isinstance(payload, dict) else {}
            total_pages = int(((meta or {}).get("page") or {}).get("total_pages") or 1)
            if page >= total_pages or not rows:
                return allocated
            page += 1


async def post_move_bin(from_bin_id, to_bin_id, handset_token=None, *, allocated_policy=None, committed_policy=None):
    print("posting...")
    # Prepare headers with handset token for authentication
    headers = {'Content-Type': 'application/json'}
    if handset_token:
        headers['X-Handset-Token'] = handset_token
    
    async with handset_session() as session:
        payload = {
            "from_bin_id": from_bin_id,
            "to_bin_id": to_bin_id
        }
        if allocated_policy:
            payload["allocated_policy"] = allocated_policy
        if committed_policy:
            payload["committed_policy"] = committed_policy
        try:
            print(payload)
            async with post_stock(session, f"{API_BASE_URL}/move/bin-to-bin", json=payload, headers=headers) as response:
                if response.status == 422 or response.status == 400:
                    # Handle unprocessable entity
                    content = await response.json()
                    message = content.get('message', 'No message provided')
                    raise ValueError(message)
                elif response.status == 200:
                    content = await response.json()
                    return _move_result_message(content.get("data") or {})
                else:
                    content = await response.json()
                    message = content.get('message', 'No message provided')
                    raise ValueError(message)
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            raise ValueError(
                f"Network Error: {e or type(e).__name__}. The move was not confirmed; "
                f"check {from_bin_id} and {to_bin_id} before retrying."
            ) from e
