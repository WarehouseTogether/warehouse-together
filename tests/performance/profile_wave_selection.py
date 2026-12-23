"""Read-only V&P profile: PYTHONPATH=Web:. python3 tests/performance/profile_wave_selection.py --wave-id 98."""
import argparse
import json
import time
from sqlalchemy import event, text
from app import app
from Web.database import db
from Web.models import Orders
from Web.engine.waves.service import wave_order_ids
from Web.engine.waves.service import serialize_order_progress, serialize_orders_progress


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wave-id", type=int, required=True)
    args = parser.parse_args()
    with app.app_context():
        db.session.execute(text("SET TRANSACTION READ ONLY"))
        query = Orders.query.filter(Orders.id.in_(wave_order_ids(args.wave_id)))
        report = {}
        results = {}
        for name, operation in (
            ("previous", lambda: [serialize_order_progress(order) for order in query.order_by(Orders.id).all()]),
            ("batched", lambda: serialize_orders_progress(query)),
        ):
            count = []
            def record(*_args):
                count.append(1)
            event.listen(db.engine, "before_cursor_execute", record)
            started = time.perf_counter()
            try:
                results[name] = operation()
            finally:
                event.remove(db.engine, "before_cursor_execute", record)
            report[name] = {"ms": round((time.perf_counter() - started) * 1000, 2), "queries": len(count), "orders": len(results[name])}
        assert results["previous"] == results["batched"], "Order progress response changed"
        report["exact_response_parity"] = True
        print(json.dumps(report, indent=2))
        db.session.rollback()


if __name__ == "__main__":
    main()
