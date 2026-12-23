# Author handset prompts and alerts

This reference is for process authors. Operators should use [Handset operations](../../user-guide/handset-operations.md).

## Configure prompt and input labels

Process authors can set the small label above the handset input using the existing `handset_input` call:

```python
response = await client.handset_input(
    "Confirm the item you are receiving.",
    type="input",
    options=["back"],
    prompt_label="Receiving instructions",
    input_label="Scan the item barcode or enter its SKU",
)
```

The first argument remains the main prompt, shown in a simple card. `prompt_label` controls the small label above that card. `input_label` controls the smaller text beside the keyboard icon above the entry field. Labels appear only when the JSON payload supplies non-empty text; omitted, empty, or whitespace-only values are hidden. There are no automatic default labels. Each step can use different wording, such as **Scan the destination location** or **Enter the quantity received**. These display fields use the existing handset connection and are ignored by the classic layout.

## Errors and informational alerts

Use `alert()` for a message that requires acknowledgement. It sends `type="alert"` and an explicit severity through the existing connection:

```python
await client.alert("Purchase Order Not Found")  # Error is the default severity.
await client.alert("Label printed", severity="info", prompt_label="Printing")
```

The standard display gives error alerts a red card. Informational alerts use a neutral card. A label is shown above either card only when `prompt_label` is supplied; error labels include a warning icon. Classification uses the message type and severity, never an `Error:` prefix. Both variants wait for the same acknowledgement as before, and their severity, label, and diagnostic details are preserved after reconnection. Custom scripts that use `alert()` for successful outcomes should pass `severity="info"`.

