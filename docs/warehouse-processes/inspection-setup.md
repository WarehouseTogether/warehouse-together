# Set up inspections

This guide is for the person who decides what gets inspected and which questions are asked. You need Superuser or Admin access. For carrying out checks, see [Inspect stock](inspections.md).

Everything is in **Configuration → Inspections**:

| Page | Use it to |
| --- | --- |
| **Inspection profiles** | Create, edit and activate a list of checks |
| **Inspection questions and steps** | Add the questions, instructions and actions |
| **Inspection types and defaults** | Choose the profile used for each kind of inspection |
| **Product inspection overrides** | Choose a different profile for one product |

## How it fits together

- A **profile** is a named list of steps.
- A **step** is a question, some information, or an action.
- A **type** is the reason for the inspection. The base installation has four, and none has a default profile:

| Type | Used for |
| --- | --- |
| `INBOUND` | Handset and API receipts, except customer returns and finished goods from kitting |
| `RETURN` | Customer returns, when they are received |
| `QC` | Checks started by hand at the QC bench |
| `AD_HOC` | Any other check started by hand |

To choose the profile, the system looks for:

1. a product override for that product and type;
2. then the type's default profile;
3. then nothing, so no inspection is created.

**Take care with a default on `INBOUND`.** Every product you receive will be inspected and held until someone finishes the check. Start with overrides on a few products.

## Before you start

- Write the checks on paper first, including what happens for each answer.
- Create the locations the goods may be sent to.
- Make sure the stock conditions you need are active in **Configuration → Condition Codes**.
- Make sure there is an active reason in **Configuration → Reason Codes** for each condition change.

## Create a profile

1. Open **Inspection profiles** and choose **Add profile**.
2. Enter a **Profile code**. Use letters, numbers, `_` and `-`, for example `MUG_CHECK`.
3. Enter a **Name** and **Description**, then choose **Create draft**.
4. Select the profile and choose **Questions and steps**, then **Add step** for each step.
5. Return to the profile and choose **Validate and activate**.

Only an inactive profile's steps can be edited.

## Add steps

Every step has these fields:

| Field | What to enter |
| --- | --- |
| **Step code** | A short code used in conditions, such as `PACKAGING` |
| **Order** | A positive whole number. The form suggests 10 more than the last. |
| **Step type** | **Question**, **Information** or **Action** |
| **Question or instructions** | What the inspector reads |

### Questions

| Answer type | Extra fields |
| --- | --- |
| **Yes / No** | None |
| **Choice** | **Choices (one per line)** |
| **Number** | **Minimum** and **Maximum**, both optional |
| **Text** | None |

Turn on **Answer required** unless the inspector may skip the question. A skipped question never meets a condition, not even **Does not equal**.

### Information

Shows instructions, such as "Wear gloves". The inspector must confirm before going on.

### Actions

| Action | Fields | What happens |
| --- | --- | --- |
| **Set outcome** | **Outcome code** | Records the result, such as `PASS`. Every inspection needs one. |
| **Move stock** | **Destination location** | The inspector confirms the destination, and the whole quantity moves |
| **Set stock condition** | **Stock condition**, **Condition change reason** | Changes the condition of the whole quantity |

On goods held at receipt, the condition is applied when the inspection is finished. If two condition steps apply, the last one is used. When someone started the inspection by hand, it is applied straight away.

## Choose when a step runs

Leave **Earlier question code** blank for a step that always runs. Otherwise complete all three fields:

| Field | Example |
| --- | --- |
| **Earlier question code** | `PACKAGING` |
| **Comparison** | **Equals** |
| **Expected answer** | `true` |

For Yes / No questions, enter `true` or `false`. Greater than and less than only work with Number questions. The question must come earlier in the order.

### Combine conditions

Use **Advanced condition JSON** when one answer is not enough. It replaces the three simple fields.

- `all` means every condition must be met.
- `any` means at least one must be met.
- Comparisons are written `eq` for equals and `gt` for greater than.

```json
{"all": [
  {"step": "PACKAGING", "op": "eq", "value": true},
  {"step": "FAULTY", "op": "eq", "value": 0}
]}
```

Each group can hold 1 to 20 conditions, and groups can be placed inside each other up to five deep.

## Validate and activate

**Validate and activate** checks that:

- there are between 1 and 100 steps, with at least one outcome;
- no more than one outcome always runs;
- conditions refer to earlier questions;
- conditions, reasons and locations exist and can be used.

It then renumbers the steps 10, 20, 30 and so on.

**It does not check that every set of answers leads to exactly one outcome.** If answers lead to none, the inspector cannot finish. If they lead to two, the inspection shows an error. Work through every combination yourself.

## Assign the profile

For one product:

1. Open **Product inspection overrides** and choose **Add override**.
2. Select the product, type and profile, then choose **Save override**.

To remove it, choose **Edit / clear override** and leave the profile blank. The product then uses the type default.

For every product:

1. Open **Inspection types and defaults** and edit the type.
2. Select the **Default profile** and choose **Save type**.

Do not change the **Type code** to rename a type. That creates another type.

## Worked example

You want to check mugs on arrival. Good cartons go to storage. Damaged cartons, or any fault in a sample of 10, go to quarantine. The codes, the `QUARANTINE` location and the reasons are examples.

| Order | Step code | Step | Runs when |
| --- | --- | --- | --- |
| 10 | `PACKAGING` | Question, Yes / No: "Is the packaging undamaged?" Required. | Always |
| 20 | `FAULTY` | Question, Number, 0 to 10: "How many of a sample of 10 are faulty?" Required. | Always |
| 30 | `RELEASE` | Set stock condition `GOOD`, with a reason | Pass condition |
| 40 | `PASS` | Set outcome `PASS` | Pass condition |
| 50 | `TO_QUARANTINE` | Move stock to `QUARANTINE` | Fail condition |
| 60 | `MARK_DAMAGED` | Set stock condition `DAMAGED`, with a reason | Fail condition |
| 70 | `FAIL` | Set outcome `FAIL` | Fail condition |

The pass condition is the `all` example above. The fail condition is its exact opposite:

```json
{"any": [
  {"step": "PACKAGING", "op": "eq", "value": false},
  {"step": "FAULTY", "op": "gt", "value": 0}
]}
```

Check every combination before you activate:

| Packaging undamaged? | Faulty | Pass | Fail |
| --- | --- | --- | --- |
| Yes | 0 | Yes | No |
| Yes | 1 to 10 | No | Yes |
| No | 0 | No | Yes |
| No | 1 to 10 | No | Yes |

Each row has exactly one result, and both questions are required, so the inspector always reaches an outcome.

Activate `MUG_CHECK` and add an override for `MUG-WHITE` with type `INBOUND`. Then test it:

1. Receive a small quantity into two containers. Both show `INSPECTION_HOLD`.
2. Open **Inbound → QC → Inspections in progress**. There are two.
3. Answer Yes and 0 for the first. The stock becomes `GOOD`.
4. Answer No and 2 for the second. The stock moves to `QUARANTINE` and becomes `DAMAGED`.

The result applies to the full quantity. If 2 of 120 are faulty and you want to keep the other 118, separate the faulty units before the inspection.

## Change a profile that is in use

**Edit profile / make draft** and **Save as inactive draft** turn the profile off. Until you activate it again:

- **receipts of any product assigned to it fail**;
- new inspections cannot start.

So make changes when nobody is receiving, or build a new profile, activate it, then change the override or default to point to it. The second way avoids any gap.

Inspections already open keep the version they started with.

## Limits

- Choices, answers and conditions are the only logic. There are no scores or calculated samples.
- Photographs and files cannot be attached.
- A unit and help text for a question can only be set through the API. Saving that step again on the form removes them.

## Problems

| Problem | What to check |
| --- | --- |
| **Make this profile an inactive draft before editing its steps.** | The profile is active. See the section above. |
| No inspection is created on receipt | The override or default must be on `INBOUND`, not `QC` |
| Receiving stops with a missing or inactive profile | Activate the profile, or clear the override or default |
| Goods stay on hold after a pass | No **Set stock condition** step ran. Add one, and release the goods in **Stock Conditions**. |
| The inspector cannot finish | No outcome step matched the answers. Correct the conditions, then ask the inspector to cancel and start again. |

## Related guides

- [Inspect stock](inspections.md)
- [Receiving](inbound/receiving/README.md)
- [Stock conditions](inventory/stock-conditions.md)
