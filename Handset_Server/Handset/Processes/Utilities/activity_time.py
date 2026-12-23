"""Record what the operator is working on, so their output can be compared with their time."""

import asyncio
from datetime import datetime

import aiohttp
from Handset_Server.diagnostic_http import handset_session
from Handset.Common.Flows._api import build_headers, extract_data, post_stock, response_error
from Handset.Common.Flows.operational_enquiries import read
from runtime_config import API_BASE_URL

__name__ = "Start or Stop Activity"
__description__ = "Record the activity you are working on, change to another, or stop"
__default_handset_path__ = "6. Start or Stop Activity"
__category__ = "Utilities"
__default_roles__ = ['admin', 'operative', 'shift_manager', 'stock_control', 'superuser']
__version__ = "1.0.0"

PATH = "/labour/activity"
STOP = "Stop"
NO_REPLY = "No reply from the server. Check your activity before trying again."


def clock_time(value):
    """The time, with the day as well when it was not today."""
    moment = datetime.fromisoformat(value)
    today = datetime.now(moment.tzinfo).date()
    return moment.strftime("%H:%M" if moment.date() == today else "%a %d %b %H:%M")


def describe(state):
    current, rota, forgotten = state.get("current"), state.get("rota"), state.get("forgotten")
    lines = [f"You are on {current['name']} since {clock_time(current['since'])}" if current
             else "No activity recorded"]
    if forgotten:
        lines.append(f"Your {forgotten['name']} time was not stopped. It counts until {clock_time(forgotten['counted_to'])}")
    if rota:
        doing = "Break" if str(rota.get("kind")).endswith("BREAK") else rota.get("name") or "nothing assigned"
        lines.append(f"Your shift: {clock_time(rota['shift_starts_at'])} to {clock_time(rota['shift_ends_at'])}, {doing}")
    return "\n".join(lines)


def activity_options(state):
    """Numbered choices with the rostered activity first, leaving out the one already running."""
    current = (state.get("current") or {}).get("activity_code")
    rostered = (state.get("rota") or {}).get("activity_code")
    activities = [row for row in state.get("activities") or [] if row["activity_code"] != current]
    activities.sort(key=lambda row: row["activity_code"] != rostered)
    return {
        f"{number}. {row['name']}{' (your rota)' if row['activity_code'] == rostered else ''}": row
        for number, row in enumerate(activities, 1)
    }


async def record(client, session, headers, action, activity_code=None):
    """Post the change. Returns True once the server holds what was asked for."""
    try:
        async with post_stock(
            session, f"{API_BASE_URL}{PATH}", json={"action": action, "activity_code": activity_code}, headers=headers,
        ) as response:
            if response.status == 200:
                message, error = extract_data(await response.json())["message"], None
            else:
                error = await response_error(response)
    except (aiohttp.ClientError, asyncio.TimeoutError):
        error = NO_REPLY
    if error:
        # A repeat of a change whose reply was lost is refused, but the change itself was saved.
        current = extract_data(await read(session, headers, PATH)).get("current")
        if (current or {}).get("activity_code") != activity_code:
            await client.alert(error)
            return False
        message = f"You are on {current['name']}" if current else "Activity stopped"
    await client.refresh_desktop_ui()
    await client.alert(message, severity="info")
    return True


async def start(client, user, config):
    await client.title("Start or Stop Activity")
    headers = build_headers(client, include_content_type=True)
    async with handset_session() as session:
        while True:
            try:
                state = extract_data(await read(session, headers, PATH))
                choices = activity_options(state)
                prompt = describe(state)
                if not choices and not state.get("current"):
                    prompt += "\nThere is no activity you can start. Ask your supervisor."
                options = [*choices, *([STOP] if state.get("current") else []), "back"]
                answer = await client.handset_input(prompt, type="buttons", options=options)
                if str(answer or "").strip().lower() == "back":
                    return {"status": "ok", "outputs": {}}
                if answer in choices:
                    saved = await record(client, session, headers, "START", choices[answer]["activity_code"])
                elif answer == STOP and STOP in options:
                    saved = await record(client, session, headers, "STOP")
                else:
                    await client.alert("Choose an activity from the list.")
                    continue
            except (ValueError, aiohttp.ClientError, asyncio.TimeoutError) as error:
                await client.alert(str(error) if isinstance(error, ValueError) else NO_REPLY)
                return {"status": "error", "outputs": {}}
            if saved:
                return {"status": "ok", "outputs": {}}
