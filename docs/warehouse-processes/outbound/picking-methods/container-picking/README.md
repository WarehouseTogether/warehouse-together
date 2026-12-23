# Container picking

Container Picking combines trolley setup and task execution.

### Set up the trolley

1. Open **Pick → Container Picking** on the handset.
2. Scan an unused trolley of an allowed equipment type.
3. Scan each tote that should be assigned to the trolley.
4. Complete setup when enough totes have been assigned or the configured trolley limit is reached.

For each tote, the process takes the highest-priority released pick task and assigns the task, tote, trolley, and operator. Depending on configuration, a scanned tote can be created automatically. Existing totes must be empty, of an allowed type, and not assigned to another active task.

If the trolley already has assigned work, the process resumes the setup. If it has in-progress work, the picker can resume the existing pick.

### Pick the work

For each task detail, the handset follows task sequence and asks the operator to:

1. Go to or scan the source location.
2. Scan the product when product confirmation is enabled.
3. Enter the picked quantity.
4. Select a reason when the quantity is short.
5. Scan the assigned tote when tote confirmation is enabled.

The process rejects the wrong location, product, or tote and prevents an overpick. On completion, it moves the confirmed quantity into the tote at the trolley's location and updates the task and allocation records.

When all work is complete, the process can require each picked tote to be dropped at a configured staging location. It then releases any remaining trolley assignments and logs the operator off the trolley.

## Next step

Hand staged tote IDs and any unresolved shortages to the packer. Continue to [Packing](../../packing.md).
