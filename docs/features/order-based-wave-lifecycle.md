# Wave lifecycle from assignment quantities

A wave follows its own order-line assignments. An order can appear in several waves, and its overall status does not decide whether any one of those waves is picked or finished.

Each `wave_orderlines.quantity` is the amount that assignment must supply. Deferrals and accepted shorts reduce it in the same transaction as their existing command/audit history. Only an accepted short reduces the order line's lifetime fulfilment target.

Progress comes from the underlying work:

- Active allocations cover reserved quantities. `picked_at` distinguishes picked stock, including packing splits.
- Confirmed shipment lines retain the assignment ID after shipping deletes allocations.
- Current allocations need their own non-cancelled pick-task coverage. Old completed tasks cannot cover replacement allocations.
- Task headers belong to one wave. Releasing or picking A never requires B to be released.
- Queues, task details and shipments are scoped by assignment, even when several assignments share an order line.

The shared calculations live in `Web/engine/waves/demand.py`. SQL pages use `wms.wave_assignment_demand` and `wms.unassigned_orderline_demand`; the existing lifetime `wms.orderline_demand` remains available for customer order totals.

`validate_line_commitments` rejects negative or overlapping commitments for the affected lines. Mutations lock their parent orders and order lines before changing quantities. Invalid historical rows are diagnosed rather than silently clamped or reset.

A wave finishes only when its assignments have no remaining supply, active reservations, unfinished picks or open shipment content. Zero responsibility can finish without being labelled shipped. A draft assignment removed before release retains its identity at quantity zero; an otherwise open draft can select it again. A closed wave cannot reopen.

Shortages remain in their assignment until retried or deliberately deferred. Supplemental allocation and clustering create only missing work and preserve the original release date. Deferring frees the balance for ordinary waving immediately; it does not automatically create another wave.

The existing configurable lifecycle rules remain, using assignment-based wave signals. The old whole-order wave aggregation and compatibility mode have been removed. Migration replaces that obsolete wave rule section while preserving order rules.

Run focused PostgreSQL regressions in disposable schemas:

```sh
LIFECYCLE_POSTGRES_TESTS=1 .venv/bin/python -m pytest tests/web/engine/lifecycle tests/web/engine/waves
```

The [migration design](quantity-scoped-wave-assignments.md) contains the approved schema diagram and detailed rules.
