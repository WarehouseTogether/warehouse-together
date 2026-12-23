"""Receive outstanding purchase-order quantities through the receipt engine."""
from sqlalchemy import func

from Web.database import db
from Web.models import InboundOrders, InboundOrderLines, Receipts
from Web.engine.receiving.service import receive, TERMINAL_INBOUND_ORDER_STATUSES


def receive_purchase_order(purchase_order_id, location_id, *, change_source=None, commit=True):
    """Receive remaining open demand atomically; repeating a completed request is a no-op.

    The parent lock serializes this operation with individual receipts and PO
    maintenance. Each line still passes normal owner, location and traceability
    validation. A failure on any line rolls back every receipt in this batch.
    """
    receipts = []
    with db.session.begin_nested():
        order = (
            db.session.query(InboundOrders)
            .filter(InboundOrders.id == purchase_order_id, InboundOrders.type == 'PURCHASE_ORDER')
            .with_for_update()
            .populate_existing()
            .first()
        )
        if order is None:
            raise ValueError('Purchase order not found')
        if str(order.status or '').strip().upper() in TERMINAL_INBOUND_ORDER_STATUSES or order.closure_date:
            raise ValueError('Closed or cancelled purchase orders cannot be received')
        lines = (
            db.session.query(InboundOrderLines)
            .filter(InboundOrderLines.inbound_order_id == order.id)
            .order_by(InboundOrderLines.id)
            .with_for_update()
            .populate_existing()
            .all()
        )
        for line in lines:
            if str(line.status or '').strip().upper() in TERMINAL_INBOUND_ORDER_STATUSES:
                continue
            expected = int(line.expected_quantity or 0)
            if expected <= 0:
                raise ValueError(f'PO line {line.id} must have a positive expected quantity')
            received = db.session.query(func.coalesce(func.sum(Receipts.quantity), 0)).filter(
                Receipts.inbound_order_line_id == line.id
            ).scalar()
            remaining = expected - int(received)
            if remaining <= 0:
                continue
            receipts.append(receive(
                product_id=line.product_id, quantity=remaining, location=location_id,
                purchase_order_line_id=line.id, receipt_type='PO',
                change_source=change_source or 'engine.receiving.receive_purchase_order',
                commit=False,
            ))
        result = {
            'purchase_order_id': order.id,
            'receipt_ids': [receipt.id for receipt in receipts],
            'received_quantity': sum(receipt.quantity for receipt in receipts),
            'received_line_count': len(receipts),
        }
    if commit:
        db.session.commit()
    return result
