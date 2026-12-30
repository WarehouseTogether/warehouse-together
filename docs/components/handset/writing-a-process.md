# Write a handset process

This tutorial builds a small handset process from start to finish. It is for developers who know basic Python. You need a development copy of the source and a test system. Never try a new process on live stock.

The example is called **Hold Delivery**. An operator scans an inbound delivery and puts it on hold. It changes one field and moves no stock, but it uses everything a larger process needs.

## Before you write anything

Check whether you need code:

| You want to | Do this instead |
| --- | --- |
| Change the wording of a screen | [Change the wording](../../user-guide/admin/handset-processes.md#view-the-screens-and-change-their-wording) |
| Change a rule that already has a setting | [Change the settings](../../user-guide/admin/handset-processes.md#change-settings) |
| Give an existing process another button | [Add an app](../../user-guide/admin/handset-processes.md#add-an-app) |

If you do need code, look for a supplied process like yours in `Handset_Server/Handset/Processes/`. This example follows `Receive/inbound_arrival.py`.

Write down the steps first: what the operator scans, what the screen shows, which API calls you need, and what happens if the network fails halfway.

## How a process works

- A process is one Python file with an `async def start(...)` function.
- The file runs on the handset server. The handset itself only shows prompts and sends back answers.
- The process reads and changes warehouse records through the [API](../api-conventions.md), as the operator who signed in. It never connects to the database.
- An **app** is a menu button that starts the process. One process can have several apps, each with its own settings.
- The server reads the file again each time an operator starts it.

## Step 1: write the script

Save this as `Handset_Server/Handset/Processes/Receive/hold_delivery.py`:

```python
"""Put an inbound delivery on hold after the operator confirms it."""

import asyncio

import aiohttp

from Handset.Common.Flows._api import build_headers, extract_data, response_error
from Handset.Common.Flows.operational_enquiries import path_id, read
from Handset_Server.diagnostic_http import handset_session
from runtime_config import API_BASE_URL

__name__ = "Hold Delivery"
__description__ = "Scan an inbound delivery and put it on hold."
__default_handset_path__ = "1. Inbound/1. Receive/9. Hold Delivery"
__category__ = "Receive"
__default_roles__ = ["admin", "superuser", "shift_manager", "stock_control"]

CAN_HOLD = {"OPEN", "DUE", "ARRIVED"}
REQUEST_ERRORS = (ValueError, aiohttp.ClientError, asyncio.TimeoutError)


async def load_delivery(session, headers, code):
    return extract_data(await read(session, headers, f"/inbound-shipments/{path_id(code)}"))


async def set_on_hold(session, headers, delivery_id):
    async with session.patch(
        f"{API_BASE_URL}/inbound-shipments/{path_id(delivery_id)}",
        headers=headers,
        json={"status": "ON_HOLD"},
    ) as response:
        if response.status != 200:
            raise ValueError(await response_error(response))


async def hold(client, session, headers, delivery, show_client):
    reference = delivery.get("reference") or delivery["id"]
    status = str(delivery.get("status") or "").upper()
    if status not in CAN_HOLD:
        await client.alert(f"Delivery {reference} is {status} and cannot be put on hold here.")
        return

    lines = [f"Delivery: {reference}", f"Status: {status}"]
    if show_client:
        lines.append(f"Client: {delivery.get('client_id') or 'Not set'}")
    answer = await client.handset_input(
        "\n".join(lines), type="buttons", options=["Put on hold", "Back"], prompt_label="Hold delivery"
    )
    if answer != "Put on hold":
        return

    problem = ""
    try:
        await set_on_hold(session, headers, delivery["id"])
    except REQUEST_ERRORS as exc:
        problem = str(exc) or "Connection timed out"

    # Read the delivery back. The change may have been saved even if the reply was lost.
    try:
        saved = await load_delivery(session, headers, delivery["id"])
    except REQUEST_ERRORS:
        await client.alert(f"The result for {reference} is not confirmed. Check its status before trying again.")
        return
    if saved.get("status") != "ON_HOLD":
        await client.alert(f"Delivery {reference} was not put on hold. {problem}".strip())
        return
    await client.alert(f"Delivery {reference} is on hold.", severity="info")


async def start(client, user, config, **kwargs):
    await client.title(__name__)
    show_client = await config.get(
        "show_client", default=True, type="Boolean", description="Show the client on the confirmation screen"
    )
    headers = build_headers(client)
    async with handset_session(timeout=aiohttp.ClientTimeout(total=30)) as session:
        while True:
            code = await client.handset_input(
                "Scan the delivery to put on hold",
                type="input",
                options=["Back"],
                input_label="Delivery reference or ID",
            )
            code = str(code or "").strip()
            if code.lower() == "back":
                return {"status": "cancel", "outputs": {}}
            if not code:
                continue
            try:
                delivery = await load_delivery(session, headers, code)
            except REQUEST_ERRORS as exc:
                await client.alert(f"Delivery could not be loaded: {str(exc) or 'Connection timed out'}.")
                continue
            await hold(client, session, headers, delivery, show_client)
```

### The details at the top

These values must be plain text, lists or `True`/`False`, because the file is read without being run.

| Name | Meaning |
| --- | --- |
| `__name__` | The name of the process, and of its button. |
| `__description__` | A short explanation for administrators. |
| `__default_handset_path__` | The place in the menu. Use `/` between folders. A number at the start of a part sets its order. |
| `__category__` | Groups the process in the administration list. The default is the folder name. |
| `__default_roles__` | The groups that see the button when the catalog installs it. Without this line, all five built-in groups get it. |
| `__process_key__` | A fixed identifier. The default comes from the file path, here `receive.hold_delivery`. |
| `__is_library__` | `True` for a file that other processes call. It gets no menu button. |
| `__active__` | `False` installs it switched off. |

The catalog ignores files whose names start with `test_`, and anything in the `Archive` and `Forks` folders.

### The start function

| Argument | What it gives you |
| --- | --- |
| `client` | The operator's handset. See [prompts and alerts](prompt-authoring.md). |
| `user` | The signed-in operator. |
| `config` | The settings of the app that was started. |
| `**kwargs` | Extra details, such as `install_id`. Always accept it. |

Return `{"status": "ok", "outputs": {}}` when the work is done, or `"cancel"` if the operator went back. The operator then returns to the menu. If the script raises an error that you do not catch, the handset shows "Error running install" with the message.

### Settings

Each `config.get` call declares a setting:

```python
show_client = await config.get(
    "show_client", default=True, type="Boolean", description="Show the client on the confirmation screen"
)
```

- Keep the variable name `config`. Write literal values, or constants set at the top of the same file. The list of settings is built by reading the source, and a setting whose default is only known when the script runs is not listed.
- Always give `default`, `type` and `description` by name. A setting without all three is not listed.
- The types are `Boolean`, `Integer`, `Float` and `String`. Add `options=[...]` for a fixed list.
- Use a setting for anything that differs between sites, such as a location or container type.

### Calls to the API

- `build_headers(client)` identifies the operator, so the audit trail shows who did the work.
- `handset_session(...)` records each request in the session trace. Give it a timeout.
- `read(...)` raises an error with the server's own message when a request is refused.
- `path_id(...)` makes a scanned code safe to use in an address.

## Step 2: make it safe to retry

Warehouse Wi-Fi drops. A request can succeed and its reply can still be lost. A process that sends it again could receive or move stock twice.

**When you set a value**, as here, read the record back. The example does this after every attempt. It shows success only when the delivery really is `ON_HOLD`. If it cannot read the record, it says that the result is not confirmed.

**When you create a stock movement**, use an idempotency key. The server then does the work once, however many times it receives the request. The shared helper `post_stock` creates a key and tries once more if the reply is lost:

```python
from Handset.Common.Flows._api import post_stock, response_failure

async with post_stock(session, url, json=payload, headers=headers) as response:
    if response.status >= 400:
        raise await response_failure(response)
    result = await response.json()
```

If both attempts are lost, the result is unknown. Read the stock before you offer the step again. Use the same key only for the same request. See [receipt retries](../receipt-retries.md) and [API conventions](../api-conventions.md) for the rules.

Also follow these:

- Ask for confirmation immediately before a change, and show what will change.
- Let the server decide what is allowed. A check in the script helps the operator, but another user may change the record a moment later.
- Never show success before the server confirms it.

## Step 3: check the script without running it

From the `Handset_Server` folder:

```bash
python -m process_catalog discover
python -m process_catalog flow Receive/hold_delivery.py
```

The first command lists every process it finds. Check that **Hold Delivery** is there with the right menu path and roles. The second shows the screens it found in your script. Neither changes anything.

## Step 4: write tests

Save this as `tests/handset/test_hold_delivery.py`. It replaces the handset and the network with stand-ins, so it needs no server.

```python
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from Handset.Processes.Receive import hold_delivery as script


def run_hold(answers, delivery, saved=None, write=None):
    client = SimpleNamespace(alert=AsyncMock(), handset_input=AsyncMock(side_effect=answers))
    write = write or AsyncMock()
    with (
        patch.object(script, "set_on_hold", write),
        patch.object(script, "load_delivery", AsyncMock(return_value=saved)),
    ):
        asyncio.run(script.hold(client, None, {}, delivery, True))
    return client, write


def test_back_changes_nothing():
    _, write = run_hold(["Back"], {"id": "IB1", "status": "OPEN"})
    write.assert_not_awaited()


def test_closed_delivery_is_refused_without_asking():
    client, write = run_hold([], {"id": "IB1", "status": "CLOSED"})
    client.handset_input.assert_not_awaited()
    write.assert_not_awaited()


def test_lost_reply_is_checked_and_not_sent_again():
    lost = AsyncMock(side_effect=asyncio.TimeoutError())
    client, write = run_hold(["Put on hold"], {"id": "IB1", "status": "OPEN"}, {"id": "IB1", "status": "ON_HOLD"}, lost)
    write.assert_awaited_once()
    assert client.alert.call_args.kwargs["severity"] == "info"
```

Run it from the root of the source:

```bash
python -m pytest tests/handset/test_hold_delivery.py
```

At a minimum, test that **Back** changes nothing, that a refused record is not changed, and that a lost reply does not repeat the work.

## Step 5: install it on a test system

Preview the change, then apply it. Run these from `Handset_Server`, in an environment that can reach the test database:

```bash
python -m process_catalog sync
python -m process_catalog sync --apply
```

The preview should list a new process and a new button for `Receive/hold_delivery.py`. Applying it adds both, with the roles from `__default_roles__`.

Then, as an administrator:

1. Open **Admin → Handset Apps** and select **Hold Delivery**.
2. Open **Settings** and press **Refresh From Script**. The `show_client` setting appears.
3. Open **Roles** and check who has it.

You can instead press **Discover** and then **Import and Install**. That way gives the app no roles until you choose them. Use it on a test system only: an app added on screen can be reported as a conflict when the catalog is next synchronised.

## Step 6: try it

Create a test delivery, for example `TEST-HOLD-1`, with the status `OPEN`. Sign in to the handset as someone in one of the groups, not as an administrator.

| Do this | Expect |
| --- | --- |
| Scan a code that does not exist | An error, then the scan screen again. |
| Scan `TEST-HOLD-1` and press **Back** | The delivery is still `OPEN`. |
| Scan it again and press **Put on hold** | "Delivery TEST-HOLD-1 is on hold." The Goods In Diary shows it as **On hold**. |
| Scan it a third time | A message that it is `ON_HOLD` and cannot be put on hold here. |
| Turn off Wi-Fi at the confirmation, then reconnect | The same screen returns. |

If something goes wrong, open **Admin → Handheld Sessions**, choose the session and read its trace. See [monitoring](../../user-guide/admin/monitoring.md#handheld-sessions).

This example only changes the status. It does not add any new rule that stops the delivery being received.

## Permissions

Two checks apply, and both must pass:

1. **The menu.** The operator sees the button only if one of their groups has the app.
2. **The API.** Each API route checks the operator's own permission.

Giving someone the app does not give them the API permission. The built-in groups already hold permission for normal warehouse work. For example, all of them can change an inbound delivery.

A **custom group** has no built-in permissions. It can use an API route only if that route lists the supplied script that the group has been given. Your new script is not on any list, so a custom group sees the button and then gets "You do not have permission for this operation". You can:

- add the operators to a built-in group as well, or
- have a developer add the script to `process_scripts` on the route.

## Release it

1. Keep the script and its test in your own source control. They must be in the source that builds the application image. A file copied into a running container is lost when the container is replaced.
2. Take a backup. See [backup and rollback](../../operations/backup-and-rollback.md).
3. Deploy with the normal upgrade. The upgrade synchronises the handset catalog and adds the new app. Do a dry run first, because it reports conflicts. See [deployment](../../operations/deployment.md).
4. Press **Refresh From Script** in the app's settings, then check its settings and roles.
5. Try it once with a real operator before the shift.

### Change it later

You can change the steps in the script freely. Take more care with the details at the top. If an administrator has changed the app on screen, and you also change its name, menu path, roles or description in the file, the catalog reports a conflict and does not overwrite either. Settings changed on screen count as a change too. Agree which version is right and make the two match, then synchronise again.

## Problems and what to do

| Problem | What to do |
| --- | --- |
| `discover` does not list the script | Check that it has a `start` function, and that it is not in `Archive` or `Forks`. |
| `sync` stops with a conflict | The app was changed or added on screen. Make the file and the app match. |
| The button is not on the menu | Check the app's **Status** and **Roles**. Return to the main menu, or sign in again. |
| "Script not found" | The handset server does not have the file. Rebuild and redeploy. |
| A setting is missing | Check that `default`, `type` and `description` are named and literal. Press **Refresh From Script**. |
| "You do not have permission for this operation" | See [permissions](#permissions). |
| "Only one handset prompt may wait for input at a time" | A prompt is missing its `await`. |

## Related guides

- [Handset prompts and alerts](prompt-authoring.md)
- [Handset processes](../../user-guide/admin/handset-processes.md), for administrators
- [API conventions](../api-conventions.md)
- [Integration API](../integration-api.md)
- [Goods In Diary](../../warehouse-processes/inbound/goods-in-diary.md)
