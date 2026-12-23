"""Seed deterministic historical order volume for local performance tests."""

from __future__ import annotations

import argparse
import json
import os
import re
import time
from pathlib import Path

import psycopg2
from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parents[2]
PREFIX_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{1,30}$")


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--orders", type=int, default=100_000)
    parser.add_argument("--lines-per-order", type=int, default=3)
    parser.add_argument("--products", type=int, default=1_000)
    parser.add_argument("--prefix", default="VP100K")
    return parser.parse_args()


def validate_args(args):
    if not 1 <= args.orders <= 5_000_000:
        raise SystemExit("--orders must be between 1 and 5,000,000")
    if not 1 <= args.lines_per_order <= 100:
        raise SystemExit("--lines-per-order must be between 1 and 100")
    if not 10 <= args.products <= 100_000:
        raise SystemExit("--products must be between 10 and 100,000")
    if not PREFIX_PATTERN.fullmatch(args.prefix):
        raise SystemExit("--prefix must be 2-31 letters, numbers, underscores, or hyphens")


def connect():
    load_dotenv(ROOT / ".env")
    required = ("DATABASE_HOST", "DATABASE_PORT", "DATABASE_NAME", "DATABASE_USER")
    missing = [name for name in required if not os.environ.get(name)]
    if missing:
        raise SystemExit(f"Missing database settings: {', '.join(missing)}")
    return psycopg2.connect(
        host=os.environ["DATABASE_HOST"],
        port=os.environ["DATABASE_PORT"],
        dbname=os.environ["DATABASE_NAME"],
        user=os.environ["DATABASE_USER"],
        password=os.environ.get("DATABASE_PASSWORD", ""),
        application_name="warehouse_together_vp_seed",
    )


def seed(args):
    started = time.monotonic()
    hot_products = max(1, args.products // 5)

    with connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("warehouse-together-vp-seed",))
            cursor.execute("SET CONSTRAINTS ALL DEFERRED")
            cursor.execute(
                """
                INSERT INTO wms.uoms (code, name, active)
                VALUES ('EA', 'Each', TRUE)
                ON CONFLICT (code) DO NOTHING
                """
            )
            cursor.execute(
                """
                INSERT INTO wms.clients (id, name, active)
                VALUES ('VP-CLIENT', 'Volume and Performance Test Client', TRUE)
                ON CONFLICT (id) DO NOTHING
                """
            )
            cursor.execute(
                """
                INSERT INTO wms.owners (id, client_id, name, active)
                VALUES ('VP-OWNER', 'VP-CLIENT', 'Volume and Performance Test Owner', TRUE)
                ON CONFLICT (id) DO NOTHING
                """
            )
            cursor.execute(
                """
                INSERT INTO wms.products (
                    id, client_id, description, lot_tracked, expiry_tracked,
                    receipt_tracked, active, base_uom_code, default_uom,
                    default_inbound_uom, default_pick_uom
                )
                SELECT
                    'VP-SKU-' || lpad(n::text, 6, '0'),
                    'VP-CLIENT',
                    'Volume test product ' || n,
                    FALSE, FALSE, FALSE, TRUE, 'EA', 'EA', 'EA', 'EA'
                FROM generate_series(1, %s) AS n
                ON CONFLICT (id) DO NOTHING
                """,
                (args.products,),
            )
            cursor.execute(
                """
                INSERT INTO wms.product_uoms (product_id, uom_code, conversion_factor)
                SELECT 'VP-SKU-' || lpad(n::text, 6, '0'), 'EA', 1
                FROM generate_series(1, %s) AS n
                ON CONFLICT (product_id, uom_code) DO NOTHING
                """,
                (args.products,),
            )
            cursor.execute(
                """
                INSERT INTO wms.orders (
                    id, alias, client_id, customer, shipping_address, order_type,
                    creation_date, ship_by_date, status, cancelled_at
                )
                SELECT
                    %s || '-' || lpad(n::text, 7, '0'),
                    %s || '-' || lpad(n::text, 7, '0'),
                    'VP-CLIENT',
                    'VP Customer ' || (1 + n %% 10000),
                    (1 + n %% 500)::text || ' Performance Test Street',
                    'VP_VOLUME',
                    clock_timestamp() - ((n %% 730)::text || ' days')::interval,
                    clock_timestamp() - ((n %% 730)::text || ' days')::interval
                        + ((1 + n %% 7)::text || ' days')::interval,
                    'CANCELLED',
                    clock_timestamp() - ((n %% 730)::text || ' days')::interval
                        + ((n %% 3)::text || ' days')::interval
                FROM generate_series(1, %s) AS n
                ON CONFLICT (id) DO NOTHING
                """,
                (args.prefix, args.prefix, args.orders),
            )
            cursor.execute(
                """
                INSERT INTO wms.orderlines (
                    id, alias, order_id, product_id, owner_id,
                    ordered_quantity, fulfilment_quantity, is_shipped
                )
                SELECT
                    %s || '-L-' || lpad(order_no::text, 7, '0') || '-' || line_no,
                    %s || '-L-' || lpad(order_no::text, 7, '0') || '-' || line_no,
                    %s || '-' || lpad(order_no::text, 7, '0'),
                    'VP-SKU-' || lpad((
                        CASE
                            WHEN ((order_no * 31 + line_no * 17) %% 100) < 80
                                THEN 1 + ((order_no * 13 + line_no * 7) %% %s)
                            ELSE %s + 1 + ((order_no * 19 + line_no * 11) %% %s)
                        END
                    )::text, 6, '0'),
                    'VP-OWNER',
                    1 + ((order_no + line_no) %% 8),
                    1 + ((order_no + line_no) %% 8),
                    FALSE
                FROM generate_series(1, %s) AS order_no
                CROSS JOIN generate_series(1, %s) AS line_no
                ON CONFLICT (id) DO NOTHING
                """,
                (
                    args.prefix,
                    args.prefix,
                    args.prefix,
                    hot_products,
                    hot_products,
                    args.products - hot_products,
                    args.orders,
                    args.lines_per_order,
                ),
            )

    with connect() as connection:
        with connection.cursor() as cursor:
            cursor.execute("ANALYZE wms.orders")
            cursor.execute("ANALYZE wms.orderlines")
            cursor.execute(
                """
                SELECT
                    (SELECT count(*) FROM wms.orders
                     WHERE left(id, length(%s) + 1) = %s || '-'),
                    (SELECT count(*) FROM wms.orderlines
                     WHERE left(id, length(%s) + 3) = %s || '-L-'),
                    (SELECT count(*) FROM wms.orders),
                    (SELECT count(*) FROM wms.orderlines)
                """,
                (args.prefix, args.prefix, args.prefix, args.prefix),
            )
            seeded_orders, seeded_lines, total_orders, total_lines = cursor.fetchone()

    return {
        "prefix": args.prefix,
        "seeded_orders": seeded_orders,
        "seeded_orderlines": seeded_lines,
        "database_orders": total_orders,
        "database_orderlines": total_lines,
        "elapsed_seconds": round(time.monotonic() - started, 3),
    }


def main():
    args = parse_args()
    validate_args(args)
    print(json.dumps(seed(args), indent=2))


if __name__ == "__main__":
    main()
