"""Retire consumed stock without losing historical allocation references."""

from Web.models import Allocations


def retire_inventory_row(session, row, *, referenced=None):
    """Caller holds the inventory lock and has transferred/consumed its stock.

    Unreferenced rows can be deleted. Referenced rows remain as zero-quantity
    history, outside physical locations/containers, so they neither block new
    stock ownership nor appear as unregistered carton contents at dispatch.
    ``referenced`` is whether any allocation references the row, when the
    caller already read it (merge reads it for every candidate in one query).
    """
    if referenced is None:
        referenced = session.query(Allocations.id).filter(Allocations.inventory_id == row.id).first() is not None
    if not referenced:
        session.delete(row)
    else:
        row.quantity = 0
        row.location = None
        row.location_id = None
        row.container = None
        row.container_id = None
        # A zero-quantity history row must not hold its serial on hand; the
        # audit log keeps the serial in the line's history.
        row.serial_number = None


def retire_inventory_rows(session, rows, referenced_ids):
    """Retire many rows at once; ``referenced_ids`` are those any allocation references.

    Referenced rows become zero-quantity history as in ``retire_inventory_row``.
    The rest are deleted in one statement after the pending changes flush, so
    the ORM does not load each row's (empty) allocations to unlink them. The
    audit trigger still records each deleted row, under the session's audit
    context, which is pushed first.
    """
    from sqlalchemy import delete

    from Web.audit import push_audit_context
    from Web.models import Inventory

    doomed = []
    for row in rows:
        if int(row.id) in referenced_ids:
            retire_inventory_row(session, row, referenced=True)
        else:
            doomed.append(row)
    if not doomed:
        return
    session.flush()
    push_audit_context(session)
    session.execute(
        delete(Inventory).where(Inventory.id.in_(sorted(int(row.id) for row in doomed))),
        execution_options={"synchronize_session": False},
    )
    for row in doomed:
        session.expunge(row)
