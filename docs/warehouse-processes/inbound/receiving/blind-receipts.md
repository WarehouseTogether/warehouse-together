# Blind Receipts

Use a blind receipt when there is no PO or inbound shipment to match. The handset process is **Blind Receive**, normally found at **Receive → Blind Receive**.

Blind receiving is deliberately less constrained than PO or shipment receiving: the operator supplies the receiving location, product, owner (when needed), quantity, and optional container. The resulting receipt has no PO line or shipment line.

## Handset steps

1. At **Scan Receiving Location**, scan the location, unless a valid default receiving location is configured. If the configured location cannot be found, the handset alerts the operator and falls back to scanning a location.
2. At **Enter SKU**, scan or enter the product.
3. Resolve the owner. Depending on configuration, the handset uses the configured owner, automatically uses the only active owner, or prompts the operator to choose an owner. When prompted, it confirms the selected owner on screen.
4. Capture traceability fields when required by the product.
5. At **Enter Quantity**, enter the quantity in the initially selected inbound UOM. Use **Change UOM** to cycle through configured UOMs.
6. If LPN capture is enabled, use **Scan Container**. The container must be in the receiving location or empty (when empty containers are allowed). A missing container may be created automatically if that setting is enabled.
7. Submit. The handset shows **Success: Receipt recorded** and returns to SKU scanning. Scan **back** from the first SKU step to return to a scanned location; scan **back** from a default-location session to leave the process.

## Blind process settings

| Setting                           | Default           | Effect                                                                                                |
| --------------------------------- | ----------------- | ----------------------------------------------------------------------------------------------------- |
| Default receiving location        | Blank             | Blank means the operator must scan a location. A value skips that step after validating the location. |
| Capture LPN                       | On                | Adds container capture.                                                                               |
| Allow create container if missing | On                | A new scanned container can be created automatically.                                                 |
| Allow empty container             | On                | An empty container without a fixed location can be used.                                              |
| Show Print New Container Label    | On                | Shows the print option during container capture.                                                      |
| New container label template      | `container_label` | Template used for a generated container label.                                                        |
| New container sequence code       | `ContainerLpn`    | Sequence used for the generated container number.                                                     |
| Default owner ID                  | Blank             | Optional owner used before prompting/auto-resolution.                                                 |
| Always prompt owner               | Off               | When on, asks for the owner every time instead of auto-using the configured or only active owner.     |

## When to use a blind receipt carefully

Blind receipts are useful for unplanned arrivals, but they do not contribute to PO or shipment received totals because there is no line to update. Use the platform receipt history, owner, product, location, container, and traceability details to reconcile the arrival afterwards.

