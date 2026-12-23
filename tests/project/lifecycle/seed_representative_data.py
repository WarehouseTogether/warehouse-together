"""Seed and verify the representative data used by lifecycle CI.

This fixture intentionally includes locally customised catalog-managed content so
the repeated-upgrade test proves those changes are preserved.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sqlalchemy import text


ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "Web"))

SEED_SQL = """
SET CONSTRAINTS ALL DEFERRED;

INSERT INTO wms.clients (id, name, active)
VALUES ('LIFECYCLE', 'Lifecycle Test Client', TRUE)
ON CONFLICT (id) DO NOTHING;

INSERT INTO wms.owners (id, client_id, name, active)
VALUES ('LIFECYCLE', 'LIFECYCLE', 'Lifecycle Test Owner', TRUE)
ON CONFLICT (id) DO NOTHING;

INSERT INTO wms.uoms (code, name, active)
VALUES ('EA', 'Each', TRUE), ('CASE', 'Case', TRUE)
ON CONFLICT (code) DO NOTHING;

INSERT INTO wms.products
    (id, client_id, description, lot_tracked, expiry_tracked, receipt_tracked,
     active, base_uom_code, default_uom, default_inbound_uom, default_pick_uom)
VALUES
    ('LIFECYCLE-SKU', 'LIFECYCLE', 'Representative lifecycle product', FALSE,
     FALSE, TRUE, TRUE, 'EA', 'EA', 'CASE', 'EA')
ON CONFLICT (id) DO NOTHING;

INSERT INTO wms.product_uoms (product_id, uom_code, conversion_factor)
VALUES ('LIFECYCLE-SKU', 'EA', 1), ('LIFECYCLE-SKU', 'CASE', 12)
ON CONFLICT (product_id, uom_code) DO NOTHING;

INSERT INTO wms.location_types
    (id, name, explode_container, pick_from, replenish_from, ship_from,
     merge_inventory_entries, allow_negative_inventory)
VALUES ('LIFECYCLE-PICK', 'Lifecycle Pick', FALSE, TRUE, TRUE, FALSE, TRUE, FALSE)
ON CONFLICT (id) DO NOTHING;

INSERT INTO wms.zones (id, description)
VALUES ('LIFECYCLE', 'Lifecycle Zone')
ON CONFLICT (id) DO NOTHING;

INSERT INTO wms.locations
    (id, zone_id, location_type_id, sort_sequence)
VALUES ('LIFECYCLE-01', 'LIFECYCLE', 'LIFECYCLE-PICK', 1)
ON CONFLICT (id) DO NOTHING;

INSERT INTO wms.container_types (id, name)
VALUES ('LIFECYCLE-TOTE', 'Lifecycle Tote')
ON CONFLICT (id) DO NOTHING;

INSERT INTO wms.containers (id, type_id, version)
VALUES ('LIFECYCLE-LPN', 'LIFECYCLE-TOTE', 1)
ON CONFLICT (id) DO NOTHING;

INSERT INTO wms.inbound_orders (id, owner_id, type, status, supplier)
VALUES ('LIFECYCLE-PO', 'LIFECYCLE', 'PURCHASE_ORDER', 'OPEN', 'Lifecycle Supplier')
ON CONFLICT (id) DO NOTHING;

INSERT INTO wms.inbound_orderlines
    (id, inbound_order_id, product_id, expected_quantity, status)
VALUES ('LIFECYCLE-POL-1', 'LIFECYCLE-PO', 'LIFECYCLE-SKU', 24, 'OPEN')
ON CONFLICT (id) DO NOTHING;

INSERT INTO wms.inbound_receipts
    (id, status, received_date, product_id, owner_id, quantity, receipt_type,
     received_attributes, inbound_order_line_id)
VALUES ('LIFECYCLE-RECEIPT', 'CLOSED', NOW(), 'LIFECYCLE-SKU', 'LIFECYCLE', 24,
        'PO', '{}'::jsonb, 'LIFECYCLE-POL-1')
ON CONFLICT (id) DO NOTHING;

INSERT INTO wms.inventory
    (id, product_id, owner_id, location_id, quantity, container_id, receipt_id,
     last_moved, creation_date)
VALUES (9100001, 'LIFECYCLE-SKU', 'LIFECYCLE', 'LIFECYCLE-01', 24,
        'LIFECYCLE-LPN', 'LIFECYCLE-RECEIPT', NOW(), NOW())
ON CONFLICT (id) DO NOTHING;

INSERT INTO wms.orders
    (id, alias, client_id, customer, shipping_address, order_type, status)
VALUES ('LIFECYCLE-ORDER', 'LIFECYCLE-ORDER', 'LIFECYCLE', 'Lifecycle Customer',
        '1 Test Street', 'ECOM', 'ALLOCATED')
ON CONFLICT (id) DO NOTHING;

INSERT INTO wms.orderlines
    (id, alias, order_id, product_id, owner_id,
     ordered_quantity, fulfilment_quantity, is_shipped)
VALUES ('LIFECYCLE-OL-1', 'LIFECYCLE-OL-1', 'LIFECYCLE-ORDER',
        'LIFECYCLE-SKU', 'LIFECYCLE', 2, 2, FALSE)
ON CONFLICT (id) DO NOTHING;

INSERT INTO wms.allocation_queue
    (id, product_id, owner_id, requested_quantity, allocation_type, priority,
     status, orderline_id)
VALUES (9100001, 'LIFECYCLE-SKU', 'LIFECYCLE', 2, 'ORDER', 30,
        'COMPLETED', 'LIFECYCLE-OL-1')
ON CONFLICT (id) DO NOTHING;

INSERT INTO wms.allocations
    (id, allocation_type, inventory_id, quantity, allocation_date, status,
     allocation_queue_id, orderline_id)
VALUES (9100001, 'ORDER', 9100001, 2, NOW(), 'ALLOCATED', 9100001,
        'LIFECYCLE-OL-1')
ON CONFLICT (id) DO NOTHING;

INSERT INTO wms.wave_strategies (id, description, active)
VALUES ('LIFECYCLE', 'Lifecycle representative strategy', TRUE)
ON CONFLICT (id) DO NOTHING;

INSERT INTO wms.waves (id, name, status, priority, auto_allocate, wave_strategy_id)
VALUES (9100001, 'Lifecycle Wave', 'RELEASED', 50, FALSE, 'LIFECYCLE')
ON CONFLICT (id) DO NOTHING;

INSERT INTO wms.wave_orderlines (id, wave_id, orderline_id, quantity, created_at)
VALUES (9100001, 9100001, 'LIFECYCLE-OL-1', 2, NOW())
ON CONFLICT (id) DO NOTHING;

INSERT INTO wms.task_header
    (id, task_type, reference, task_subtype, status, priority, creation_date)
VALUES (9100001, 'PICK', 'LIFECYCLE-ORDER', 'ORDER_PICK', 'PLANNED', 50, NOW())
ON CONFLICT (id) DO NOTHING;

INSERT INTO wms.task_detail
    (id, task_header_id, sequence, status, product_id, planned_quantity,
     allocation_id, from_location_id, from_container_id, orderline_id)
VALUES (9100001, 9100001, 1, 'PLANNED', 'LIFECYCLE-SKU', 2, 9100001,
        'LIFECYCLE-01', 'LIFECYCLE-LPN', 'LIFECYCLE-OL-1')
ON CONFLICT (id) DO NOTHING;

UPDATE wms.allocation_queue SET wave_assignment_id = 9100001 WHERE id = 9100001;
UPDATE wms.allocations SET wave_assignment_id = 9100001 WHERE id = 9100001;
UPDATE wms.task_header SET wave_id = 9100001 WHERE id = 9100001;
UPDATE wms.task_detail SET wave_assignment_id = 9100001 WHERE id = 9100001;

INSERT INTO engine.printer
    (id, code, name, description, kind, connection_type, driver, dpi,
     is_active, settings)
VALUES (9100001, 'LIFECYCLE', 'Lifecycle Printer', 'CI-only printer', 'label',
        'network', 'raw', 203, TRUE, '{}'::json)
ON CONFLICT (id) DO NOTHING;

INSERT INTO engine.print_job
    (id, job_type, content_type, printer_id, raw_content, raw_content_size,
     copies, priority, status, requested_by, job_metadata)
VALUES (9100001, 'raw', 'application/zpl', 9100001,
        convert_to('^XA^FDLifecycle^FS^XZ', 'UTF8'), 23, 1, 0, 'queued',
        'lifecycle-ci', '{"fixture": true}'::json)
ON CONFLICT (id) DO NOTHING;

WITH managed_page AS (
    SELECT p.id
      FROM engine.page_catalog_state s
      JOIN engine.pages p ON p.name = s.page_name
     ORDER BY p.id
     LIMIT 1
), live_version AS (
    SELECT pv.id
      FROM engine.page_versions pv
      JOIN managed_page p ON p.id = pv.page_id
     WHERE pv.live_version IS TRUE
     LIMIT 1
)
UPDATE engine.page_versions pv
   SET data = (COALESCE(pv.data, '{}'::json)::jsonb || '{"lifecycle_ci_customisation": true}'::jsonb)::json
  FROM live_version chosen
 WHERE pv.id = chosen.id;

WITH managed_install AS (
    SELECT install_id
      FROM engine.handset_process_catalog_state
     WHERE install_id IS NOT NULL
     ORDER BY install_id
     LIMIT 1
)
UPDATE engine.handset_process_installs install
   SET display_name = CASE
       WHEN display_name LIKE '% [Lifecycle CI]' THEN display_name
       ELSE display_name || ' [Lifecycle CI]'
   END
  FROM managed_install chosen
 WHERE install.id = chosen.install_id;
"""


VERIFY_SQL = """
SELECT
    (SELECT count(*) FROM wms.products WHERE id = 'LIFECYCLE-SKU') = 1,
    (SELECT count(*) FROM wms.inventory WHERE id = 9100001 AND quantity = 24 AND product_id = 'LIFECYCLE-SKU') = 1,
    (SELECT count(*) FROM wms.orders WHERE id = 'LIFECYCLE-ORDER') = 1,
    (SELECT count(*) FROM wms.allocations WHERE id = 9100001) = 1,
    (SELECT count(*) FROM wms.waves WHERE id = 9100001) = 1,
    (SELECT count(*) FROM wms.task_header WHERE id = 9100001) = 1,
    (SELECT count(*) FROM wms.inbound_receipts WHERE id = 'LIFECYCLE-RECEIPT') = 1,
    (SELECT count(*) FROM engine.print_job WHERE id = 9100001) = 1,
    EXISTS (
        SELECT 1 FROM engine.page_versions
         WHERE live_version IS TRUE
           AND (data::jsonb ->> 'lifecycle_ci_customisation')::boolean IS TRUE
    ),
    EXISTS (
        SELECT 1 FROM engine.handset_process_installs
         WHERE display_name LIKE '% [Lifecycle CI]'
    );
"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()

    # --help should work before deployment settings or a database exist.
    from app import app
    from Web.database import db

    with app.app_context():
        if not args.verify:
            db.session.execute(text(SEED_SQL))
            db.session.commit()
        checks = db.session.execute(text(VERIFY_SQL)).one()
        if not all(checks):
            raise SystemExit(f"Representative lifecycle data verification failed: {tuple(checks)}")
        print("Representative lifecycle data and customisations verified")


if __name__ == "__main__":
    main()
