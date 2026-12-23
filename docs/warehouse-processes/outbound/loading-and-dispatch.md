# Loading and dispatch

The shipper prepares actual departing containers and confirms their stock issue. Use **Shipping → Outbound Shipping Overview** for orientation and **Load & Ship** for shipment and journey pages.

Two flows are available in the current source: standalone shipments and journey-controlled directed loading. Journey functionality must be installed in the deployed release; the presence of this guide does not certify a site's configuration. The [directed loading plan](../../features/directed-loading-plan.md) contains technical design and scope details.

## Before shipping

Confirm picked/packed contents, product and owner, physical quantities, completed tasks, and container location. Review unresolved shorts. Agree carrier paperwork and booking separately: carrier/account/service records and a tracking field do not establish an integrated carrier booking service.

## Ship a standalone shipment

1. Create or select an open shipment in **Load & Ship → Shipments**, or use handset **Shipping → Create Shipment**.
2. Use handset **Add Containers To Shipment**. Select the shipment and scan the intended containers. Check the accepted contents against the physical load.
3. Review the shipment lines and open quantities on the platform. Resolve wrong containers, blocked work, or missing stock before confirmation.
4. When the shipment is physically ready to leave, open **Ship Shipment** and review its reference, open containers, lines, and quantity. Enter tracking information where available.
5. Select **Confirm Ship**, or use the handset **Ship Shipment** confirmation.
6. Verify shipment status, shipped line quantities, inventory transactions, and the linked order status.

Shipping decrements inventory and closes the open shipment lines. Merely creating a shipment or adding containers is not stock issue. A journey-controlled shipment must depart through journey dispatch; the ordinary single-shipment action cannot bypass that control.

## Plan a journey

The supervisor prepares the plan; the loading operator executes it.

1. In **Load & Ship → Journeys**, select **Create Journey** and record the reference, departure and vehicle/trailer details, and dock assignment.
2. Create or edit the journey's shipments, including their delivery sequence and destination information.
3. Use **Assign Work to Shipment** to assign whole order IDs before clustering where practical, or eligible root container IDs after work exists. A root container is the top-level container, including any nested containers.
4. Review **Unplanned Outbound Work** and **View Load Plan**. Confirm that actual final shipping containers have the intended shipment; planning is not proof of loading.
5. Confirm the dock in the journey configuration, then use **Change Status → Release** when ready. A provisional dock is insufficient for loading.
6. Print **Loading Worksheet** if used. Check its plan version; loading always uses the current live plan.

## Load on the handset

1. Open **Shipping → Directed Loading** and scan/select the journey.
2. Check and confirm the displayed dock and vehicle/trailer against the physical operation.
3. Follow the offered shipment group and container list. Loading normally proceeds in reverse delivery sequence; equal-sequence shipments share a group.
4. Place the planned root container at the confirmed dock as part of the physical loading operation, then scan it. The scan submits the load immediately; there is no separate placement-confirmation prompt. A successful load moves the recorded hierarchy to the dock and creates shipment content together. Check the success message before continuing.
5. Repeat for the remaining planned containers. Follow the configured strict-selection and sequence-override rules.
6. If a loaded container must be removed, use **unload**, scan the destination, and provide the requested reason. Confirm both the physical move and removal from open shipment content. Partial unloading leaves the journey in `LOADING`. Unloading the last loaded container returns it to `RELEASED` and the handset returns to journey selection; the supervisor can correct the dock before the operator starts loading again.
7. Use **done** to reconcile and close loading, then hand the journey to the authorised dispatcher.

## Reconcile and dispatch

Review expected, loaded, and missing containers in the load plan. With left-offs disabled, loading cannot close while planned containers remain missing. If the site's authorised left-off option is used, unloaded work is detached for deliberate replanning; its inventory stays behind. Review **Unplanned Outbound Work** and assign responsibility for that work.

The journey progresses through `PLANNED`, `RELEASED`, `LOADING`, `LOADED`, and `DISPATCHED`. From **Journeys → Change Status**, use **Dispatch** only after loading is closed and departure is authorised. Resolve empty shipments and blocking work when reported. Dispatch issues the loaded shipment content together; loaded stock remains warehouse inventory until that action succeeds.

Confirm the journey is dispatched, all departing shipment quantities agree with the physical load, and affected orders show the appropriate shipped or shipped-with-shorts outcome. Send or reconcile external confirmation using the [integration guide](../../user-guide/integrations.md).

## Exceptions

A wrong journey, stale plan, location lock, conflicting assignment, or active task must be corrected before loading. Refresh a changed plan before retrying. Use the explicit unload/reopen workflow for corrections before dispatch; do not edit status or inventory to simulate a reversal.

If dispatch's response is lost, read the journey, shipments, and transactions before taking another action. After dispatch, use the agreed returns or correction process; ordinary editing is not an unship procedure. Route optimisation, carrier booking/rating, proof of delivery, and offline loading are outside this guide's supported flow.
