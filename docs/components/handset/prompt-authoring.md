# Handset prompts and alerts

This reference is for people who write handset processes. It describes every kind of screen a script can show. To build a whole process, follow [write a handset process](writing-a-process.md). Operators should use [handset operations](../../user-guide/handset-operations.md).

To change only the words on an existing screen, you may not need to edit the script by hand. See [handset processes](../../user-guide/admin/handset-processes.md#view-the-screens-and-change-their-wording).

## Set the title

```python
await client.title("Receive Purchase Order")
```

The title stays at the top of the handset until the script changes it. Set it once at the start.

## Ask a question

`handset_input` shows one screen and waits for the answer:

```python
answer = await client.handset_input(
    "Confirm the item you are receiving.",
    type="input",
    options=["Back"],
    prompt_label="Receiving instructions",
    input_label="Scan the item barcode or enter its SKU",
)
```

| Argument | Meaning |
| --- | --- |
| First argument | The main message, shown in a card. It can hold several lines, and basic Markdown such as `**bold**`. |
| `type` | The kind of screen. The default is `input`. |
| `options` | A list of text buttons. |
| `prompt_label` | Small text above the card. |
| `input_label` | Small text above the entry box. Used on `input` screens. |
| `input_type` | The kind of entry box, such as `number`. The default is `text`. |
| `input_mode` | The on-screen keyboard to suggest, such as `numeric`. The default is `text`. |
| `input_suffix` | A unit shown after the entry box, such as `EA`. |

A label appears only when you supply text for it. There are no default labels. Operators can switch to the classic layout from the handset menu. That layout does not show `prompt_label` or `input_label`, so put anything essential in the main message.

Only one prompt can wait at a time. A second call before the first is answered raises an error, so always `await` each one.

### Prompt types

| Type | What the operator sees | What you get back |
| --- | --- | --- |
| `input` | An entry box and **Continue**. Any `options` appear as buttons as well. | The scanned or typed text, or the text of the button pressed. |
| `buttons` | One large button for each option. | The text of the button. |
| `select` | A list of options, one button each. | The text of the option. |
| `alert` | A message and **Continue**. Use `alert()` for this. | Nothing you need. |

An option that starts with a number and a full stop, such as `1. Picking`, shows the number in a small box. The script still receives the whole text.

### Offer a way back

An option called `Back`, in any mixture of capitals, moves to the bottom of the screen as a **Back** button. The script receives the option's text. Compare without regard to case:

```python
if str(answer or "").strip().lower() == "back":
    return {"status": "cancel", "outputs": {}}
```

Offer **Back** on every screen until the work is saved. After that, take the operator forward or start again. Do not suggest that going back will undo saved work.

### Check what was entered

An answer is always text. It may be empty, have spaces around it, or be a barcode from the wrong label. Before you use it:

- strip the spaces, and ask again if nothing is left
- convert numbers and refuse a zero or negative quantity where it makes no sense
- look up codes through the API instead of guessing from their shape.

The shared flows in `Handset_Server/Handset/Common/Flows/` do this for common scans. `scan_location`, `scan_product` and `scan_container` ask, check and repeat for you.

### Long lists

Operators cannot search a long list. Use the shared `choose` helper, which shows eight rows at a time with **Next** and **Previous**:

```python
from Handset.Common.Flows.operational_enquiries import choose

line = await choose(client, "Choose the line to receive", lines, lambda row: f"{row['product_id']} × {row['quantity']}")
if line is None:
    return {"status": "cancel", "outputs": {}}
```

The field names in this example depend on the records you loaded.

## Show a message

Use `alert()` for a message that the operator must acknowledge:

```python
await client.alert("Purchase order PO-1001 was not found.")
await client.alert("Label sent to the printer.", severity="info", prompt_label="Printing")
```

| Severity | Use it for | Looks like |
| --- | --- | --- |
| `error` | Something failed or was refused. This is the default. | A red card. If you supply a label, it has a warning icon. |
| `info` | Success, or something worth knowing. | A neutral card. |

Pass `severity="info"` for every success message. The colour comes from the severity, never from words such as "Error:" in the text. Any other severity raises an error.

A long error is split into a short message and details that the operator can open. If the handset loses its connection, the same message returns when it reconnects.

## Write clear wording

- Say what to scan and where it is. "Scan the location label" is better than "Location".
- Use one instruction on each screen.
- Show what the operator needs to check, such as the item, quantity and unit.
- Name buttons after the action. "Confirm arrival" is better than "Yes".
- When something is refused, say what happened and what to do next.
- When a result is unknown, say so. Tell the operator to check the record before trying again.
- Keep the warehouse's own words. See [warehouse terms](../../user-guide/warehouse-terms.md).

## Other calls

| Call | What it does |
| --- | --- |
| `await client.refresh_desktop_ui()` | Refreshes tables on the user's desktop screen, if the handset is open there. |
| `client.debug("Loaded lines", count=3)` | Adds a line to the session trace. Do not include passwords or tokens. |

## Problems and what to do

| Problem | Likely cause |
| --- | --- |
| "Only one handset prompt may wait for input at a time" | A prompt was called without `await`, or from two tasks at once. |
| **Back** repeats the screen | The script compares the answer with different capitals. |
| A success message is red | `severity="info"` is missing. |
| A label does not show | Its text is empty, or the operator is using the classic layout. |

## Related guides

- [Write a handset process](writing-a-process.md)
- [Handset processes](../../user-guide/admin/handset-processes.md), for administrators
