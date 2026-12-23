"""Read-only profile of assignment wave signals and batched order signals.

PYTHONPATH=Web:. python3 tests/performance/profile_lifecycle.py --wave-ids 94 95 98
"""
import argparse
import json
import statistics
import time

from sqlalchemy import event, text
from app import app
from Web.database import db
from Web.models import Waves, Orders
from Web.engine.waves.service import wave_order_ids
from Web.engine.lifecycle.config import get_lifecycle_config
from Web.engine.lifecycle.signals import (
    compute_wave_signals, compute_order_signals_many,
    compute_signals_for_orderlines, _orderline_ids_for_orders,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wave-ids", nargs="+", type=int, required=True)
    args = parser.parse_args()
    with app.app_context():
        db.session.execute(text("SET TRANSACTION READ ONLY"))
        cfg = get_lifecycle_config()
        report = {"waves": []}
        for wave_id in args.wave_ids:
            wave = db.session.get(Waves, wave_id)
            if wave is None:
                raise ValueError(f"Wave {wave_id} does not exist")
            item = {"wave_id": wave_id}
            for name, operation in (
                ("current", lambda: compute_wave_signals(wave, wave_config=cfg["wave"])),
            ):
                operation()
                timings = []
                statements = []
                def record(*_args):
                    statements.append(1)
                event.listen(db.engine, "before_cursor_execute", record)
                try:
                    for _ in range(5):
                        started = time.perf_counter()
                        operation()
                        timings.append((time.perf_counter() - started) * 1000)
                finally:
                    event.remove(db.engine, "before_cursor_execute", record)
                item[name] = {"median_ms": round(statistics.median(timings), 2), "queries": len(statements) / 5}
            orders = db.session.query(Orders).filter(Orders.id.in_(
                wave_order_ids(wave_id),
            )).order_by(Orders.id).limit(50).all()
            new = compute_order_signals_many([o.id for o in orders])
            for order in orders:
                old = compute_signals_for_orderlines(
                    _orderline_ids_for_orders([order.id]), cancelled=order.cancelled_at is not None,
                    in_released_wave=new[order.id]["in_released_wave"],
                )
                if old != new[order.id]:
                    raise AssertionError(f"Signal parity failed for {order.id}: {old} != {new[order.id]}")
            item["order_parity_checked"] = len(orders)
            report["waves"].append(item)
        db.session.rollback()
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
