import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import aiohttp

from Handset.Processes.Utilities import activity_time

NOW = datetime.now(timezone.utc)
PICK, PACK = {"activity_code": "PICK", "name": "Picking"}, {"activity_code": "PACK", "name": "Packing"}


def state(current=None, rota=None, activities=(PACK, PICK), since=NOW):
    return {
        "current": current and {**current, "since": since.isoformat()},
        "rota": rota and {"kind": "ACTIVITY", **rota, "shift_starts_at": NOW.isoformat(), "shift_ends_at": NOW.isoformat()},
        "activities": list(activities),
    }


class Post:
    """Stands in for post_stock: records the request and returns one response."""

    def __init__(self, status=200, error=None):
        self.calls, self.status, self.error = [], status, error

    def __call__(self, _session, url, *, json, headers):
        assert url.endswith("/labour/activity")
        self.calls.append((json["action"], json["activity_code"]))
        return self

    async def __aenter__(self):
        if self.error:
            raise self.error
        return SimpleNamespace(status=self.status, json=AsyncMock(return_value={"data": {"message": "Saved"}}))

    async def __aexit__(self, *_):
        return False


def run(answers, states, post=None):
    client = SimpleNamespace(title=AsyncMock(), alert=AsyncMock(), refresh_desktop_ui=AsyncMock(),
                             handset_input=AsyncMock(side_effect=answers), handset_token="T")
    post = post or Post()
    replies = [item if isinstance(item, Exception) else {"data": item} for item in states]
    with (
        patch.object(activity_time, "read", AsyncMock(side_effect=replies)),
        patch.object(activity_time, "response_error", AsyncMock(return_value="Refused")),
        patch.object(activity_time, "post_stock", post),
    ):
        result = asyncio.run(activity_time.start(client, None, None))
    screens = [(call.args[0], call.kwargs["options"]) for call in client.handset_input.call_args_list]
    alerts = [(call.args[0], call.kwargs.get("severity", "error")) for call in client.alert.call_args_list]
    return SimpleNamespace(screens=screens, alerts=alerts, posts=post.calls, status=result["status"])


def test_rostered_activity_comes_first_and_one_tap_starts_it():
    result = run(["1. Picking (your rota)"], [state(rota=PICK)])
    prompt, options = result.screens[0]
    assert prompt.startswith("No activity recorded\nYour shift: ") and prompt.endswith(", Picking")
    assert options == ["1. Picking (your rota)", "2. Packing", "back"]
    assert result.posts == [("START", "PICK")]
    assert result.alerts == [("Saved", "info")] and result.status == "ok"


def test_switching_leaves_out_the_current_activity_and_offers_stop():
    result = run(["1. Packing"], [state(PICK, rota=PICK)])
    prompt, options = result.screens[0]
    assert prompt.startswith(f"You are on Picking since {NOW:%H:%M}\n")
    assert options == ["1. Packing", "Stop", "back"]
    assert result.posts == [("START", "PACK")]


def test_stop_and_back():
    assert run(["Stop"], [state(PICK)]).posts == [("STOP", None)]
    result = run(["back"], [state(PICK)])
    assert result.posts == [] and result.alerts == [] and result.status == "ok"


def test_an_activity_left_running_shows_its_day_and_a_break_is_named():
    since = NOW - timedelta(days=2)
    prompt, _ = run(["back"], [state(PICK, rota={"kind": "UNPAID_BREAK"}, since=since)]).screens[0]
    assert f"since {since:%a %d %b %H:%M}" in prompt and prompt.endswith(", Break")


def test_a_change_whose_reply_was_lost_counts_as_saved():
    refused = Post(status=422)
    result = run(["2. Picking"], [state(), state(PICK)], refused)
    assert result.alerts == [("You are on Picking", "info")] and refused.calls == [("START", "PICK")]
    result = run(["Stop"], [state(PICK), state()], Post(error=asyncio.TimeoutError()))
    assert result.alerts == [("Activity stopped", "info")]


def test_a_refused_change_is_explained_and_the_choices_are_reloaded():
    result = run(["2. Picking", "back"], [state(), state(), state(activities=[PACK])], Post(status=422))
    assert result.alerts == [("Refused", "error")]
    assert result.screens[1][1] == ["1. Packing", "back"]
    result = run(["2. Picking", "back"], [state(), state(), state()], Post(error=aiohttp.ClientError()))
    assert result.alerts == [(activity_time.NO_REPLY, "error")]


def test_nothing_to_choose_an_unlisted_answer_and_no_connection():
    prompt, options = run(["back"], [state(activities=[])]).screens[0]
    assert "Ask your supervisor" in prompt and options == ["back"]
    result = run(["Stop", "back"], [state(), state()])
    assert result.posts == [] and result.alerts == [("Choose an activity from the list.", "error")]
    result = run([], [aiohttp.ClientError()])
    assert result.status == "error" and result.alerts == [(activity_time.NO_REPLY, "error")]


def test_forgotten_time_is_explained():
    until = NOW - timedelta(days=1)
    current = {**state(), "forgotten": {**PICK, "counted_to": until.isoformat()}}
    prompt, options = run(["back"], [current]).screens[0]
    assert f"Your Picking time was not stopped. It counts until {until:%a %d %b %H:%M}" in prompt
    assert "Stop" not in options
