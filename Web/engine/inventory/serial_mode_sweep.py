"""Clear serials left on stock after a product leaves FULL (background job).

Out of FULL, serials stay only on lines in packed cartons (the line's
container, or an ancestor, has ``packing_close``). Doing that inside the mode
change would rewrite every serial line of the product in one transaction while
holding the product row, so the scheduler runs this sweep instead
(``Scheduler.tasks.clear_serials_leaving_full_task``).

The stamp trigger sets ``products.serial_clear_requested_at`` when the mode
leaves FULL; the sweep serves that request and resets it. Until the sweep
reaches a line, the line simply behaves as a serial line (the line decides,
not the mode), so a delay is safe. Serial writers hold the product's mode
(``lock_product_serial_mode``, FOR SHARE) until they commit, so the switch
waits for in-flight FULL writers and the sweep, which runs after the switch,
sees what they stamped.

Each batch is one short transaction taking, in the writers' order, the
product's serial bucket locks, the product's mode (``FOR SHARE``) and then the
stock rows, so it never races serial writers of that product and blocks them
only for one batch. Batches walk the product's serials in the order of
``uq_inventory_product_serial`` (keyset on ``upper(serial_number)``), so
packed lines are read once per run. Cleared lines are then merged location
by location, one transaction each. Every step is idempotent: a run that
stops part-way leaves committed batches in place and the next run carries on.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy import text

from Web.audit import set_inventory_audit_action
from Web.database import db
from Web.engine.inventory import serials as serial_rules
from Web.models import Inventory

logger = logging.getLogger(__name__)

CHANGE_TYPE = "SERIAL_MODE_CLEAR"
CHANGE_SOURCE = "engine.inventory.serial_mode_sweep"
DEFAULT_BATCH_SIZE = 250

# Products that left FULL since their last sweep: the stamp trigger sets
# serial_clear_requested_at when the mode leaves FULL; a finished sweep resets it.
_CANDIDATES_SQL = text("""
SELECT p.id, p.serial_clear_requested_at FROM wms.products p
WHERE p.serial_clear_requested_at IS NOT NULL
  AND p.serial_capture <> 'FULL'
ORDER BY p.id
""")

# Reset only the request this sweep served; leaving FULL again sets a new one.
_FINISH_SQL = text("""
UPDATE wms.products SET serial_clear_requested_at = NULL
WHERE id = :product_id AND serial_clear_requested_at = :requested_at
""")

# The next serial lines of one product after ``after`` (index order), and
# whether each is in a packed carton (its container or an ancestor is closed).
_BATCH_SQL = text("""
WITH RECURSIVE lines AS (
  SELECT i.id, i.container_id, upper(i.serial_number) AS serial_key
    FROM wms.inventory i
   WHERE i.product_id = :product_id
     AND i.serial_number IS NOT NULL
     AND upper(i.serial_number) > :after
   ORDER BY upper(i.serial_number)
   LIMIT :batch_size
), chain(start_id, parent_id, packed, depth) AS (
  SELECT c.id, c.parent_container_id, c.packing_close IS NOT NULL, 1
    FROM wms.containers c
   WHERE c.id IN (SELECT DISTINCT container_id FROM lines WHERE container_id IS NOT NULL)
  UNION ALL
  SELECT chain.start_id, p.parent_container_id, p.packing_close IS NOT NULL, chain.depth + 1
    FROM wms.containers p JOIN chain ON p.id = chain.parent_id
   WHERE NOT chain.packed AND chain.depth < 64
)
SELECT l.id, l.serial_key,
       (l.container_id IS NOT NULL AND l.container_id IN (SELECT start_id FROM chain WHERE packed)) AS packed
  FROM lines l
 ORDER BY l.serial_key
""")


def products_to_sweep(session=None) -> List[Tuple[str, Any]]:
    session = session or db.session
    return [(row.id, row.serial_clear_requested_at) for row in session.execute(_CANDIDATES_SQL)]


def _clear_batch(session, product_id: str, after: str, batch_size: int) -> Optional[Dict]:
    """One transaction: clear up to ``batch_size`` loose serial lines after ``after``.

    Returns None when the product is (back) in FULL, else the batch outcome.
    """
    serial_rules.lock_all_serial_buckets(session, [product_id])
    if serial_rules.lock_product_serial_mode(session, product_id) == serial_rules.SERIAL_CAPTURE_FULL:
        session.rollback()
        return None
    rows = session.execute(
        _BATCH_SQL, {"product_id": product_id, "after": after, "batch_size": batch_size},
    ).all()
    loose_ids = [row.id for row in rows if not row.packed]
    locations: Set[str] = set()
    if loose_ids:
        set_inventory_audit_action(session, change_type=CHANGE_TYPE, change_source=CHANGE_SOURCE)
        stock = (
            session.query(Inventory)
            .filter(Inventory.id.in_(loose_ids), Inventory.serial_number.isnot(None))
            .order_by(Inventory.id)
            .with_for_update()
            .populate_existing()
            .all()
        )
        for line in stock:
            line.serial_number = None
            locations.add(line.location_id)
        session.flush()
    session.commit()
    return {
        "scanned": len(rows),
        "cleared": len(loose_ids),
        "locations": locations,
        "next": rows[-1].serial_key if rows else None,
        "done": len(rows) < batch_size,
    }


def _merge_locations(session, locations: Set[str]) -> int:
    from Web.engine.inventory import service as inventory

    merged = 0
    for location_id in sorted(location for location in locations if location):
        try:
            inventory.merge_inventory_records(location_id, change_source=CHANGE_SOURCE, auto_commit=True)
            merged += 1
        except Exception:  # A bad location must not stop the sweep; lines merge at the next merge.
            session.rollback()
            logger.exception("Serial sweep: merging location %s failed", location_id)
    return merged


def sweep_product(
    product_id: str, requested_at: Any = None, *, batch_size: int = DEFAULT_BATCH_SIZE, merge: bool = True,
    session=None,
) -> Dict:
    """Clear one product's serials outside packed cartons, then merge the lines' locations.

    ``requested_at`` is the product's ``serial_clear_requested_at`` as read; it
    is reset once every batch has run (not when the product went back to FULL).
    """
    session = session or db.session
    started = time.monotonic()
    after, cleared, batches, max_batch = "", 0, 0, 0.0
    locations: Set[str] = set()
    finished = False
    while True:
        batch_started = time.monotonic()
        try:
            outcome = _clear_batch(session, product_id, after, batch_size)
        except Exception:
            session.rollback()
            raise
        max_batch = max(max_batch, time.monotonic() - batch_started)
        if outcome is None:
            break
        batches += 1
        cleared += outcome["cleared"]
        locations |= outcome["locations"]
        if outcome["done"]:
            finished = True
            break
        after = outcome["next"]
    merge_started = time.monotonic()
    merged = _merge_locations(session, locations) if merge else 0
    if finished and requested_at is not None:
        session.execute(_FINISH_SQL, {"product_id": product_id, "requested_at": requested_at})
        session.commit()
    return {
        "product_id": product_id,
        "finished": finished,
        "cleared": cleared,
        "batches": batches,
        "locations_merged": merged,
        "max_batch_seconds": round(max_batch, 3),
        "merge_seconds": round(time.monotonic() - merge_started, 3),
        "seconds": round(time.monotonic() - started, 3),
    }


def clear_serials_left_full(*, batch_size: int = DEFAULT_BATCH_SIZE, merge: bool = True, session=None) -> Dict:
    """Sweep every product that left FULL since its last sweep.

    ``merge=False`` leaves the cleared lines to merge at their location's next
    merge (each location merge locks every row in the location).
    """
    session = session or db.session
    products = products_to_sweep(session)
    session.rollback()  # End the read transaction before taking locks.
    results = [
        sweep_product(product_id, requested_at, batch_size=batch_size, merge=merge, session=session)
        for product_id, requested_at in products
    ]
    return {
        "products": len(products),
        "cleared": sum(result["cleared"] for result in results),
        "results": results,
    }
