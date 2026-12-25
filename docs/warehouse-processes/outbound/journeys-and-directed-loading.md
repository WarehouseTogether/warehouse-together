# Journeys and directed loading

A journey is one departing vehicle. It holds one or more shipments, and each shipment is a drop. Directed Loading is the handset process that loads the planned containers by scan. Dispatch then ships every drop together.

Shift managers plan and dispatch journeys. Loaders use the handset.

## How it fits together

| Term | Meaning |
| --- | --- |
| Journey | The vehicle, its planned departure and its dock. |
| Shipment | One drop: one consignee and address. |
| Delivery sequence | The order of the drops. 1 is delivered first. |
| Root container | The outermost container: a loose carton, or a cage with cartons on it. |
| Load plan | The list of containers that should be on the vehicle. |
| Left-off | A planned container that stays behind. |

Use a journey when loading order matters, or when you need to know that every planned container was scanned on. For a simple collection, use a [standalone shipment](loading-and-dispatch.md).

## Before you start

- The orders are packed and the cartons are closed.
- The dock is a location whose type allows shipping.
- You know the vehicle, the drops and their order.
- **Directed Loading** is on the handset menu. It is not one of the numbered items under **Ship**, and may appear under **Shipping**. If you cannot find it, ask an administrator to check **Admin → Handset Apps**.

## Plan the journey

1. Open **Load & Ship → Journeys** and select **Create Journey**.
2. Enter the details and save. The journey starts as `PLANNED`.

| Field | Notes |
| --- | --- |
| **Journey Reference** | Required. The loader scans or enters this. |
| **Planned Departure** | Shown in the journey list. |
| **Carrier** | If set, it must match the carrier on the shipments. |
| **Vehicle Reference**, **Trailer Reference** | The loader checks these at the dock. |
| **Dock Location** | Must allow shipping. |
| **Dock Assignment** | **Unassigned**, **Provisional** or **Confirmed**. Loading needs **Confirmed**. |

3. Open **Load & Ship → Shipping → Shipments** and create one shipment for each drop. Choose the **Journey** and enter a **Delivery Sequence** of 1 or more.

A shipment that already has contents cannot move to another journey.

## Assign work to a shipment

Assign the containers that will really leave.

1. Open the journey's **View Load Plan**, or open **Shipments**.
2. Select the shipment, then **Assign Work**.
3. Leave the action as **Assign**.
4. Enter **Root Container IDs**, one on each line or separated by commas.
5. Select **Apply Assignment**.
6. Check the load plan. Each container should appear once under the right drop.

You can enter order IDs instead, but wait until packing is finished and use container IDs where you can. Packing makes a new carton with a new ID, and that carton does not take on the plan of the order or the tote. If you assign an order after picking, its used totes can also be added to the plan. They will then show as missing at the dock.

If that happens, open **Assign Work**, change the action to **Unassign**, and enter the old tote IDs.

| Rule | Detail |
| --- | --- |
| One client and one delivery address for each shipment | Make another shipment for a second address. |
| Compatible carrier service | The orders and the shipment must agree. |
| Root containers only | If a carton is on a cage, assign the cage. The message names the container to use. |
| "already planned to another shipment" | Tick **Allow reassignment from another open shipment** only if you mean to move it. |
| Not while loading | You cannot change assignments while the journey is `LOADING`, `LOADED` or `DISPATCHED`. |

**Load & Ship → Unplanned Outbound Work** lists orders and picking containers with no shipment. It does not list closed cartons. Check **Pack → Pack Out Containers** for those.

## Release the journey

1. Check every drop on the load plan.
2. In **Edit**, set **Dock Assignment** to **Confirmed**.
3. Select **Change Status**, choose **Release**, and select **Apply Action**.
4. Print the **Loading Worksheet** if you use one.

Release needs at least one shipment. Every shipment must be open and have a delivery sequence. The worksheet shows a plan version. If the plan changes, print it again. The handset always uses the current plan.

## Load on the handset

1. Open **Directed Loading**.
2. Scan or enter the journey.
3. Compare the dock and vehicle on the screen with the ones in front of you. Confirm **Start loading?**.
4. Read the next delivery sequence and the expected containers. The screen lists up to four and shows how many are loaded.
5. Put a container on the vehicle and scan it. The scan records the load straight away. There is no second question.
6. Wait for the message that it is loaded, then take the next one.
7. Select **done** when everything is on. The handset closes loading.

The last drop goes on first, so the first delivery is nearest the doors. Drops with the same sequence can be loaded in any order.

A loaded container is recorded at the dock and added to its shipment. It is still warehouse stock until dispatch.

### Example

A vehicle has three drops. The figures are examples.

| Delivery sequence | Drop | Containers | Loaded |
| --- | --- | --- | --- |
| 1 | First delivery | 4 | Third |
| 2 | Second delivery | 3 | Second |
| 3 | Last delivery | 5 | First |

The screen starts with sequence 3. After 5 scans it moves to sequence 2, and after 8 to sequence 1. At 12 of 12 the loader selects **done**.

### Unload a container

1. Select **unload**.
2. Scan the loaded root container.
3. Scan where you are putting it.
4. Enter a reason code, or skip it.

The container comes off the shipment and moves to that location. The journey stays in `LOADING`. If you unload the last one, the journey goes back to `RELEASED` and must be started again.

## Leave a container behind

As installed, the loader cannot close while a planned container is missing. A supervisor has two choices:

- **Unload what is needed and change the plan.** Assignments can change only when nothing is loaded and the journey is back to `RELEASED`.
- **Close with left-offs.** In **Change Status**, choose **Close Loading** and tick **Allow planned containers to be left off when closing**.

At least one container must be loaded. A left-off container loses its plan and stays in the warehouse. Assign it to another shipment. If a whole drop has nothing loaded, you may be asked to remove or prepare that shipment first.

A site can let loaders do this by turning on `allow_left_offs`.

## Dispatch

1. Check **Loaded** and **Left to Load** on **Journeys**.
2. Check the vehicle against the load plan.
3. When it is leaving, open **Change Status**, choose **Dispatch**, and select **Apply Action**.

Everything loaded ships at once. Stock goes down and the orders become `SHIPPED`, `SHIPPED_WITH_SHORTS`, or stay open if a balance remains.

Dispatch is refused if there is other stock at the dock, or an open task on the load. Clear the dock first. This is why each vehicle should have its own dock location.

## Journey status

| Status | Meaning | What you can do next |
| --- | --- | --- |
| `PLANNED` | Being prepared | **Release**, **Cancel** |
| `RELEASED` | Ready for the dock | **Start Loading**, **Cancel** |
| `LOADING` | Being loaded | **Close Loading** |
| `LOADED` | Loading is closed | **Dispatch**, **Reopen Loading** |
| `DISPATCHED` | Gone | Nothing |
| `CANCELLED` | Will not run | Nothing |

You can edit the journey only while it is `PLANNED` or `RELEASED`. You can cancel it only before anything is loaded. **Release**, **Reopen Loading**, **Dispatch** and **Cancel** need shipping or supervisor access.

## Handset settings

| Setting | Installed | Effect when on |
| --- | --- | --- |
| `strict_container_selection` | Off | The loader must take the container the screen asks for. |
| `allow_sequence_override` | Off | Containers can be loaded outside the delivery order. |
| `allow_left_offs` | Off | The loader can close with containers missing. |
| `allow_reference_lookup` | On | The loader can use the journey reference as well as its ID. |

## Problems and what to do

| Message | What to do |
| --- | --- |
| "Journey must be RELEASED or LOADING" | Release the journey. |
| "Journey requires a confirmed dock" | Set **Dock Assignment** to **Confirmed**. |
| "Dock is already in use by journey …" | Finish that journey or use another dock. |
| "Load delivery sequence … before …" | Load the later drop first. |
| "Scan root container …" | Scan the cage, not a carton on it. |
| "Container has no planned outbound shipment" | Assign it, or leave it. |
| "Container is planned to a shipment on another journey" | Stop. It is at the wrong vehicle. |
| "Container has blocking active task …" | Finish that task first. |
| The dispatch answer was lost | Open the journey and check its status before you try again. |

## Limits

- No route planning. You set the delivery sequence.
- No position on the vehicle, weight or volume check.
- No carrier booking or proof of delivery.
- No offline loading.

## Related guides

- [Loading and dispatch](loading-and-dispatch.md)
- [Packing](packing.md)
- [Handset processes](../../user-guide/admin/handset-processes.md)
