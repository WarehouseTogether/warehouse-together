"""What Manage Wave shows: a wave's progress, and why each command is unavailable.

The reasons come from the rules the commands themselves apply, so the page and
the server cannot disagree. An empty reason means the command can be used.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from sqlalchemy import func, select

from Web.database import db
from Web.engine.lifecycle.signals import compute_wave_readiness
from Web.models import Orderlines, Waves

from .commands import CANCEL_BLOCKED, CLUSTER_BLOCKED, FINISH_BLOCKED, FINISHED, NOTHING_TO_ALLOCATE
from .demand import assignment_demand
from .service import open_shipment_lines, wave_has_pick_work, wave_membership_error, wave_release_error


def automatic_steps(wave: Waves) -> str:
    steps = [
        wave.auto_allocate and 'allocates when orders are added',
        wave.auto_cluster and 'clusters once allocated',
        wave.auto_release and 'releases once clustered',
    ]
    text = ', '.join(step for step in steps if step)
    return text[:1].upper() + text[1:] if text else 'None'


def is_moving(wave: Waves) -> bool:
    """True while the server is working on the wave, or will take its next step without being asked."""
    if wave.released_at or wave.closed_at or wave.cancelled_at:
        return False
    return {
        'ALLOCATING': True,
        'ALLOCATED': bool(wave.auto_cluster),
        'CLUSTERING': True,
        'CLUSTERED': bool(wave.auto_release),
        'READY': bool(wave.auto_release),
    }.get((wave.status or '').upper(), False)


def wave_overview(wave_id: int) -> Optional[Dict[str, Any]]:
    wave = db.session.get(Waves, wave_id)
    if wave is None:
        return None
    demand = assignment_demand(wave_ids=[wave.id]).subquery()
    row = (
        db.session.execute(
            select(
                func.count(func.distinct(Orderlines.order_id)).filter(demand.c.supply_quantity > 0).label('orders'),
                func.count().filter(demand.c.settled_at.is_(None)).label('outstanding'),
                *(
                    func.coalesce(func.sum(demand.c[f'{name}_quantity']), 0).label(name)
                    for name in ('supply', 'allocated', 'shipped', 'picked', 'remaining', 'unallocated')
                ),
            )
            .select_from(demand)
            .join(Orderlines, Orderlines.id == demand.c.orderline_id)
        )
        .mappings()
        .one()
    )
    units = {name: int(value) for name, value in row.items()}

    def percentage(quantity):
        return round(100 * quantity / units['supply'], 1) if units['supply'] else None

    readiness = compute_wave_readiness(wave)
    finished = FINISHED if wave.cancelled_at or wave.closed_at else ''
    if finished:
        cluster = finished
    elif wave.released_at:
        cluster = 'Wave has already been released'
    elif readiness['clustering_requested']:
        cluster = 'Clustering has already been requested'
    elif not readiness['has_orders']:
        cluster = 'Wave has no assigned quantities'
    elif not readiness['all_orderlines_allocated']:
        cluster = CLUSTER_BLOCKED
    elif readiness['all_orderlines_have_pick_task']:
        cluster = 'Wave already has its pick tasks'
    else:
        cluster = ''
    # Before release, reserved stock stays on the wave. After it, only picked stock does.
    kept = units['picked'] if wave.released_at else units['allocated']
    return {
        'id': wave.id,
        'name': wave.name,
        'status': wave.status,
        'priority': wave.priority,
        'wave_profile_name': wave.wave_profile.name if wave.wave_profile else None,
        'number_of_orders': units['orders'],
        'allocation_percentage': percentage(units['allocated'] + units['shipped']),
        'picked_percentage': percentage(units['picked'] + units['shipped']),
        'automatic_steps': automatic_steps(wave),
        'is_moving': is_moving(wave),
        'add_blocked': wave_membership_error(wave) or '',
        'remove_blocked': wave_membership_error(wave, remove=True) or ('' if units['orders'] else 'Wave has no orders'),
        'allocate_blocked': finished
        or ('' if units['outstanding'] else NOTHING_TO_ALLOCATE)
        or ('' if units['unallocated'] > 0 else 'Everything on this wave is allocated'),
        'cluster_blocked': cluster,
        'release_blocked': wave_release_error(wave) or '',
        'defer_blocked': finished or ('' if units['remaining'] > kept else 'There is nothing to defer'),
        'finish_blocked': finished
        or (FINISH_BLOCKED if units['picked'] > 0 or open_shipment_lines(wave.id).first() is not None else ''),
        'cancel_blocked': finished or (CANCEL_BLOCKED if wave_has_pick_work(wave.id) else ''),
    }
