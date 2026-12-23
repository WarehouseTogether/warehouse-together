"""Receiving-slot validation shared by delivery schedule changes."""
from sqlalchemy import func

from Web.database import db
from Web.models import InboundShipments, ReceivingSlots


class ReceivingSlotConflict(ValueError):
    pass


def validate_booking(*, receiving_slot_id, planned_start_at, planned_end_at, status, shipment_id, session=None):
    """Validate the effective booking while serializing writers for its slot.

    The caller owns the shipment lock and transaction. The scheduling page SQL
    also locks this slot before checking overlap, including when it is empty.
    """
    session = session if session is not None else db.session
    if planned_start_at and planned_end_at and planned_end_at <= planned_start_at:
        raise ValueError('Planned end must be after planned start')
    if not receiving_slot_id:
        return
    slot = session.query(ReceivingSlots).filter_by(id=receiving_slot_id).with_for_update().first()
    if slot is None:
        raise ValueError('Receiving slot not found')
    if str(status or '').strip().upper() in {'CLOSED', 'CANCELLED'}:
        return
    if not (planned_start_at and planned_end_at):
        return
    conflict = (
        session.query(InboundShipments)
        .filter(InboundShipments.id != shipment_id,
                InboundShipments.receiving_slot_id == receiving_slot_id,
                InboundShipments.planned_start_at < planned_end_at,
                InboundShipments.planned_end_at > planned_start_at,
                ~func.upper(func.btrim(func.coalesce(InboundShipments.status, 'OPEN'))).in_(['CLOSED', 'CANCELLED']))
        .first()
    )
    if conflict is not None:
        raise ReceivingSlotConflict(f'Receiving slot is already booked by {conflict.reference or conflict.id}')
