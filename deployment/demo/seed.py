"""Sample warehouse for the public demo.

Stock, orders and picks go through the application's own receiving, allocation,
picking and shipping code, so every record a visitor opens adds up. Dates are
relative to today, which is why the nightly reset seeds again rather than
restoring an old copy.
"""

from __future__ import annotations

import json
import random
import secrets
import uuid
from datetime import date, datetime, time, timedelta, timezone

from flask_security import hash_password
from sqlalchemy import text

from Scheduler.models import ScheduledJob
from Web.database import db
from Web.engine.allocation.requests import WAVE_TEMPLATES_SETTING, execute_queue
from Web.engine.counts.requests import request_counts
from Web.engine.inspection import service as inspections
from Web.engine.inventory.movements import move_containers
from Web.engine.journeys.service import create_journey
from Web.engine.movement.cluster_wave_by_order_container import (
    _add_allocation_to_task,
    _create_task_header_for_container,
    cluster_wave_by_order_container,
)
from Web.engine.orders.documents import create_order
from Web.engine.receiving import service as receiving
from Web.engine.receiving.order_validation import create_order_with_lines
from Web.engine.receiving.shipment_documents import create_shipment
from Web.engine.shipping.service import (
    add_lines_from_containers,
    create_outbound_shipment,
    ship_outbound_shipment,
)
from Web.engine.tasks.service import assign_tasks_to_user, complete_pick_step
from Web.engine.waves.commands import change_membership, change_status, create_wave, queue_wave
from Web.models import (
    Allocations,
    AllocationSearchRules,
    AllocationTemplates,
    AllocationTemplateSequences,
    Clients,
    GlobalSettings,
    HandsetProcesses,
    HandsetProcessInstalls,
    InboundOrderLines,
    Locations,
    Owners,
    Role,
    TaskDetail,
    TaskHeader,
    User,
    WaveOrderlines,
    Waves,
)
from Web.printing.models import Printer

DEMO_MARKER = "demo_warehouse"
AISLES, BAYS, LEVELS, POSITIONS = "ABCD", 8, "ABCD", 2

# SKU, description, length/width/height in mm, weight in g, pick-face stock
HOMEWARE = [
    ("MUG-WHT-350", "White ceramic mug, 350 ml", 120, 90, 100, 340, 96),
    ("MUG-BLU-350", "Blue ceramic mug, 350 ml", 120, 90, 100, 340, 84),
    ("PLATE-WHT-27", "White dinner plate, 27 cm", 270, 270, 25, 620, 60),
    ("PLATE-WHT-20", "White side plate, 20 cm", 200, 200, 22, 380, 60),
    ("BOWL-WHT-16", "White cereal bowl, 16 cm", 160, 160, 70, 420, 72),
    ("BOWL-OAK-30", "Oak salad bowl, 30 cm", 300, 300, 120, 980, 18),
    ("GLASS-TUM-4", "Tumbler glasses, set of 4", 180, 180, 110, 1100, 40),
    ("GLASS-WIN-4", "Wine glasses, set of 4", 200, 200, 230, 960, 32),
    ("CUTLERY-16", "Stainless cutlery set, 16 piece", 260, 200, 60, 1400, 30),
    ("KNIFE-CHEF-20", "Chef's knife, 20 cm", 340, 70, 30, 260, 45),
    ("BOARD-BAM-L", "Bamboo chopping board, large", 400, 300, 20, 1200, 28),
    ("PAN-FRY-28", "Frying pan, 28 cm", 480, 290, 60, 1150, 24),
    ("PAN-SAUCE-18", "Saucepan with lid, 18 cm", 360, 200, 130, 1250, 24),
    ("KETTLE-SS-17", "Stovetop kettle, 1.7 l", 230, 210, 220, 980, 20),
    ("TOWEL-TEA-3", "Tea towels, pack of 3", 220, 160, 40, 240, 90),
    ("APRON-NVY", "Cotton apron, navy", 280, 220, 25, 290, 50),
    ("JAR-1L", "Glass storage jar, 1 l", 110, 110, 190, 610, 64),
    ("JAR-500ML", "Glass storage jar, 500 ml", 90, 90, 140, 390, 80),
    ("CANDLE-FIG", "Scented candle, fig", 90, 90, 100, 420, 70),
    ("CANDLE-CEDAR", "Scented candle, cedar", 90, 90, 100, 420, 8),
    ("CUSHION-GRY", "Cushion, grey, 45 cm", 400, 350, 120, 520, 20),
    ("THROW-CRM", "Knitted throw, cream", 380, 300, 100, 900, 18),
    ("FRAME-A4-BLK", "Picture frame, A4, black", 320, 230, 20, 480, 48),
    ("CLOCK-WALL-30", "Wall clock, 30 cm", 310, 310, 50, 760, 5),
    ("LAMP-DESK-BLK", "Desk lamp, black", 380, 180, 150, 1500, 16),
    ("BASKET-SEA-M", "Seagrass basket, medium", 330, 330, 280, 700, 12),
    ("VASE-STONE", "Stoneware vase", 160, 160, 260, 1250, 22),
    ("COASTER-CRK-6", "Cork coasters, set of 6", 105, 105, 40, 120, 85),
]
COFFEE = [
    ("COF-HOUSE-1KG", "House blend coffee beans, 1 kg", 240, 130, 80, 1030, 60),
    ("COF-HOUSE-250", "House blend coffee beans, 250 g", 170, 90, 55, 265, 96),
    ("COF-DECAF-250", "Decaf coffee beans, 250 g", 170, 90, 55, 265, 72),
    ("COF-ETHIO-250", "Ethiopia single origin, 250 g", 170, 90, 55, 265, 72),
    ("COF-COLOM-250", "Colombia single origin, 250 g", 170, 90, 55, 265, 10),
    ("TEA-EARL-50", "Earl Grey tea, 50 bags", 160, 80, 75, 150, 80),
    ("TEA-MINT-50", "Peppermint tea, 50 bags", 160, 80, 75, 130, 80),
    ("CHOC-HOT-300", "Hot chocolate flakes, 300 g", 110, 110, 150, 340, 54),
]
STAFF = [
    ("Priya Nair", "INBOUND", "operative", "RECEIVE"),
    ("Tom Whitlock", "INBOUND", "operative", "RECEIVE"),
    ("Grace Oduya", "OUTBOUND", "operative", "PICK"),
    ("Marek Zielinski", "OUTBOUND", "operative", "PICK"),
    ("Ellie Marsh", "OUTBOUND", "operative", "PICK"),
    ("Jamal Reid", "OUTBOUND", "operative", "PICK"),
    ("Sofia Costa", "OUTBOUND", "operative", "PACK"),
    ("Liam Doyle", "OUTBOUND", "operative", "PACK"),
    ("Hannah Fisk", "STOCK", "stock_control", "PICK"),
    ("Owen Pryce", "STOCK", "stock_control", "PICK"),
]
CUSTOMERS = [
    ("Amelia Hart", "14 Mill Lane", "York", "YO1 7AA"),
    ("Ben Carter", "3 Station Road", "Leeds", "LS1 4AB"),
    ("Chloe Dawson", "27 Orchard Close", "Bristol", "BS1 5TR"),
    ("Dev Mistry", "8 Harbour View", "Hull", "HU1 2DN"),
    ("Eve Lindqvist", "51 Park Street", "Norwich", "NR1 3QF"),
    ("Finn Gallagher", "19 Castle Hill", "Lincoln", "LN1 3AA"),
    ("Georgia Payne", "6 Chapel Row", "Bath", "BA1 1HX"),
    ("Hugo Bennett", "72 Queens Avenue", "Derby", "DE1 2BB"),
    ("Isla Morgan", "33 Quay Street", "Cardiff", "CF10 1EA"),
    ("The Corner Cafe", "1 Market Square", "Ripon", "HG4 1BN"),
    ("Fern & Field Interiors", "88 High Street", "Harrogate", "HG1 1BA"),
    ("Millstone Farm Shop", "Millstone Lane", "Skipton", "BD23 1PT"),
]
# Where store and transfer orders go: client, name, street, city, postcode
STORES = {
    "York": ("NORTHGATE", "Northgate Home York", "22 Coney Street", "York", "YO1 9NA"),
    "Leeds": ("NORTHGATE", "Northgate Home Leeds", "5 Briggate", "Leeds", "LS1 6HD"),
    "Bristol": ("NORTHGATE", "Northgate Home Bristol", "40 Park Street", "Bristol", "BS1 5JG"),
    "Norwich": ("NORTHGATE", "Northgate Home Norwich", "11 London Street", "Norwich", "NR2 1LD"),
    "Quayside": ("HARBOUR", "Harbour Coffee Quayside", "2 Quayside", "Newcastle upon Tyne", "NE1 3DX"),
    "Midlands": ("NORTHGATE", "Midlands warehouse", "Unit 4, Wharf Lane", "Derby", "DE21 6AA"),
    "South": ("HARBOUR", "South coast depot", "Unit 9, Dock Road", "Southampton", "SO14 3GG"),
}
# Whole pallets waiting in reserve that cover the order without going over it, oldest first.
FULL_PALLET_RULE = """
WITH RECURSIVE pallets AS (
  SELECT i.id, i.quantity, row_number() OVER (ORDER BY i.expiry_date NULLS LAST, i.creation_date, i.id) AS position
  FROM wms.allocation_queue q
  JOIN wms.inventory i ON i.product_id = q.product_id AND i.owner_id = q.owner_id
  JOIN wms.condition_codes c ON c.code = i.condition_code AND c.allocatable
  JOIN wms.locations l ON l.id = i.location_id
  JOIN wms.location_types lt ON lt.id = l.location_type_id AND lt.replenish_from
  LEFT JOIN wms.location_locks k ON k.id = l.location_lock_id AND k.status = 'ACTIVE' AND k.out_lock
  WHERE q.id = :allocation_queue_id
    AND i.quantity > 0
    AND i.container_id IS NOT NULL
    AND k.id IS NULL
    AND NOT EXISTS (SELECT 1 FROM wms.inventory other
                    WHERE other.container_id = i.container_id AND other.id <> i.id AND other.quantity <> 0)
    AND NOT EXISTS (SELECT 1 FROM wms.allocations a
                    WHERE a.inventory_id = i.id AND a.status IN ('ALLOCATED', 'COMMITTED'))
), chosen AS (
  SELECT 0::bigint AS position, NULL::bigint AS inventory_id, false AS taken, 0::bigint AS total
  UNION ALL
  SELECT p.position, p.id, c.total + p.quantity <= q.requested_quantity,
         CASE WHEN c.total + p.quantity <= q.requested_quantity THEN c.total + p.quantity ELSE c.total END
  FROM chosen c
  JOIN pallets p ON p.position = c.position + 1
  JOIN wms.allocation_queue q ON q.id = :allocation_queue_id
)
SELECT inventory_id FROM chosen WHERE taken ORDER BY position
""".strip()


def insert(table: str, rows: list[dict]) -> None:
    columns = list(rows[0])
    names, values = ", ".join(columns), ", ".join(f":{column}" for column in columns)
    db.session.execute(text(f"INSERT INTO wms.{table} ({names}) VALUES ({values})"), rows)


def check_database_is_empty() -> None:
    """Sample data belongs in a new database, never beside real records."""
    if db.session.query(Clients.id).first() or db.session.query(Locations.id).first():
        raise SystemExit("This database already has clients or locations. Sample data needs a new, empty database.")


def add_master_data() -> None:
    insert(
        "clients",
        [{"id": "NORTHGATE", "name": "Northgate Home", "active": True},
         {"id": "HARBOUR", "name": "Harbour Coffee Co", "active": True}],
    )  # fmt: skip
    insert(
        "owners",
        [{"id": "NORTHGATE", "client_id": "NORTHGATE", "name": "Northgate Home", "active": True},
         {"id": "HARBOUR", "client_id": "HARBOUR", "name": "Harbour Coffee Co", "active": True}],
    )  # fmt: skip
    insert(
        "suppliers",
        [{"client_id": "NORTHGATE", "id": "KILNWORKS", "name": "Kilnworks Pottery", "active": True},
         {"client_id": "NORTHGATE", "id": "LOOMFIELD", "name": "Loomfield Textiles", "active": True},
         {"client_id": "NORTHGATE", "id": "BRIGHTPAN", "name": "Brightpan Cookware", "active": True},
         {"client_id": "HARBOUR", "id": "ROASTERY", "name": "Harbour Roastery", "active": True}],
    )  # fmt: skip
    insert("uoms", [{"code": "CASE", "name": "Case", "active": True}])

    products, uoms, barcodes = [], [], []
    for client, items in (("NORTHGATE", HOMEWARE), ("HARBOUR", COFFEE)):
        for sku, description, length, width, height, weight, _stock in items:
            products.append(
                {
                    "id": sku, "client_id": client, "description": description,
                    "length": length, "width": width, "height": height,
                    "weight": weight,
                    "lot_tracked": client == "HARBOUR", "expiry_tracked": client == "HARBOUR",
                    "receipt_tracked": False, "active": True, "base_uom_code": "EA",
                    "default_uom": "EA", "default_inbound_uom": "EA", "default_pick_uom": "EA",
                }
            )  # fmt: skip
            uoms += [
                {"product_id": sku, "uom_code": "EA", "conversion_factor": 1},
                {"product_id": sku, "uom_code": "CASE", "conversion_factor": 12},
            ]
            # 200-299 is the GS1 range for use inside a company, so these are nobody's real barcodes.
            barcodes.append(
                {"product_id": sku, "barcode": f"2000000{len(products):05d}", "is_primary": True, "active": True}
            )
    insert("products", products)
    insert("product_uoms", uoms)
    insert("product_barcodes", barcodes)


def add_locations() -> None:
    kinds = [
        # id, name, explode_container, pick_from, replenish_from, ship_from, merge_inventory_entries, allow negative
        ("RECV", "Receiving", False, False, False, False, False, False),
        ("PICK", "Pick face", True, True, False, False, True, False),
        ("BULK", "Reserve rack", False, False, True, False, False, False),
        ("QC", "Quality control", False, False, False, False, False, False),
        ("PACK", "Packing", False, False, False, True, False, False),
        ("DOCK", "Dispatch dock", False, False, False, True, False, False),
        ("MARSHAL", "Marshalling lane", False, False, False, True, False, False),
        ("EQUIPMENT", "Picking equipment", False, False, False, False, False, False),
        ("SUSPENSE", "Suspense", False, False, False, False, True, True),
    ]
    names = ("id", "name", "explode_container", "pick_from", "replenish_from", "ship_from",
             "merge_inventory_entries", "allow_negative_inventory")  # fmt: skip
    insert("location_types", [dict(zip(names, kind)) for kind in kinds])
    zones = [("INBOUND", "Goods in"), ("QC", "Quality control"), ("PACKING", "Packing"), ("DISPATCH", "Dispatch"),
             ("CONTROL", "Stock control")]  # fmt: skip
    for aisle in AISLES:
        zones += [(f"PICK-{aisle}", f"Aisle {aisle} pick faces"), (f"BULK-{aisle}", f"Aisle {aisle} reserve")]
    insert("zones", [{"id": code, "description": name} for code, name in zones])
    insert(
        "areas",
        [{"id": code, "name": name} for code, name in
         [("RECV", "Receiving"), ("PICK", "Picking"), ("BULK", "Reserve storage"), ("OUT", "Outbound")]],
    )  # fmt: skip
    links = [("RECV", "INBOUND"), ("OUT", "PACKING"), ("OUT", "DISPATCH")]
    links += [(kind, f"{kind}-{aisle}") for aisle in AISLES for kind in ("PICK", "BULK")]
    insert("area_zones", [{"area_id": area, "zone_id": zone} for area, zone in links])

    rows, sequence = [], 0
    for index, aisle in enumerate(AISLES):
        # Aisles A/B and C/D face each other; B and C stand back to back.
        y = index + ((index + 1) // 2) * 2.7 + (index // 2) * 0.2
        for bay in range(1, BAYS + 1):
            for height, level in enumerate(LEVELS):
                for position in range(1, POSITIONS + 1):
                    sequence += 1
                    kind = "PICK" if level == "A" else "BULK"
                    rows.append(
                        {
                            "id": f"{aisle}{bay:02d}{level}{position:02d}", "zone_id": f"{kind}-{aisle}",
                            "location_type_id": kind, "sort_sequence": sequence,
                            "x": round(((bay - 1) * POSITIONS + position - 1) * 1.2, 2), "y": round(y, 2),
                            "z": round(height * 1.8, 2), "length": 1.2, "width": 1.0, "height": 1.6,
                        }
                    )  # fmt: skip
    floor = [
        ("INB", "INBOUND", "RECV"), ("RETURNS-IN", "INBOUND", "RECV"), ("QC01", "QC", "QC"),
        ("PACK_IN", "PACKING", "PACK"), ("PACK_OUT", "PACKING", "PACK"),
        ("MARSHAL-1", "DISPATCH", "MARSHAL"), ("MARSHAL-2", "DISPATCH", "MARSHAL"),
        ("DOCK-1", "DISPATCH", "DOCK"), ("DOCK-2", "DISPATCH", "DOCK"),
        ("SUSPENSE", "CONTROL", "SUSPENSE"), ("TROLLEY-1", "CONTROL", "EQUIPMENT"),
        ("TROLLEY-2", "CONTROL", "EQUIPMENT"), ("TRUCK-1", "CONTROL", "EQUIPMENT"),
        ("TRUCK-2", "CONTROL", "EQUIPMENT"),
    ]  # fmt: skip
    for offset, (code, zone, kind) in enumerate(floor, start=1):
        rows.append(
            {
                "id": code, "zone_id": zone, "location_type_id": kind, "sort_sequence": 1000 + offset,
                "x": None, "y": None, "z": None, "length": None, "width": None, "height": None,
            }
        )  # fmt: skip
    insert("locations", rows)
    db.session.commit()

    insert(
        "container_types",
        [{"id": code, "name": name, "length": length, "width": width, "height": height}
         for code, name, length, width, height in [
             ("LPN", "Pallet", 1200, 1000, 1500), ("TOTE", "Picking tote", 600, 400, 350),
             ("PKG", "Parcel", 500, 400, 300), ("CAGE", "Roll cage", 800, 700, 1600)]],
    )  # fmt: skip
    totes = [{"id": f"TOTE{number:03d}", "type_id": "TOTE", "version": 1} for number in range(1, 61)]
    insert("containers", totes + [{"id": f"CAGE{number:02d}", "type_id": "CAGE", "version": 1} for number in (1, 2)])
    insert(
        "equipment_types",
        [{"id": "TROLLEY", "name": "Picking trolley", "active": True},
         {"id": "TRUCK", "name": "Pallet truck", "active": True}],
    )  # fmt: skip
    insert(
        "equipment",
        [{"id": code, "equipment_type_id": code.split("-")[0], "location_id": code, "active": True}
         for code in ("TROLLEY-1", "TROLLEY-2", "TRUCK-1", "TRUCK-2")],
    )  # fmt: skip


def add_printer() -> None:
    # No print worker runs on the demo, so labels wait in the queue. Without a printer the handset cannot go on.
    db.session.add(Printer(code="PRINTER-1", name="Goods in label printer", kind="label", connection_type="network",
                           driver="zpl", is_active=True))  # fmt: skip
    db.session.commit()


def add_staff() -> list[int]:
    insert("labour_teams", [{"id": code, "name": name, "active": True} for code, name in
                            [("INBOUND", "Goods in"), ("OUTBOUND", "Pick and pack"), ("STOCK", "Stock control")]])  # fmt: skip
    insert(
        "labour_skills",
        [{"code": code, "name": name, "requires_certification": False, "sort_order": order, "active": True}
         for order, (code, name) in enumerate([("RECEIVE", "Receiving"), ("PICK", "Picking"), ("PACK", "Packing")])],
    )  # fmt: skip
    db.session.execute(
        text(
            "UPDATE wms.labour_activities SET seconds_per_unit = :pick, required_skill_code = 'PICK' WHERE code = 'PICK'"
        ),
        {"pick": 45},
    )
    db.session.execute(
        text(
            "UPDATE wms.labour_activities SET seconds_per_unit = :pack, required_skill_code = 'PACK' WHERE code = 'PACK'"
        ),
        {"pack": 90},
    )
    insert("labour_activities", [{"code": "RECEIVE", "name": "Receiving", "work_unit": "PALLETS",
                                  "seconds_per_unit": 300, "required_skill_code": "RECEIVE", "active": True}])  # fmt: skip
    monday = date.today() - timedelta(days=date.today().weekday())
    insert(
        "labour_shift_patterns",
        [{"code": f"DAY-{skill}", "name": f"Day shift, {label}", "start_time": time(8), "end_time": time(16, 30),
          "activity_code": skill, "unpaid_break_start": time(12), "unpaid_break_minutes": 30,
          "paid_break_start": time(10), "paid_break_minutes": 15, "active": True,
          "cycle_days": 7, "anchor_date": monday, "working_days": [1, 2, 3, 4, 5]}
         for skill, label in [("RECEIVE", "receiving"), ("PICK", "picking"), ("PACK", "packing")]],
    )  # fmt: skip

    # Pages show an account's email address when it has no name, and visitors can see those pages.
    db.session.execute(text("UPDATE public.\"user\" SET username = 'Demo owner' WHERE coalesce(username, '') = ''"))
    roles = {role.name: role for role in db.session.query(Role)}
    people = []
    for name, team, role, skill in STAFF:
        user = User(
            # .invalid can never receive mail, and nobody knows the password.
            email=f"{name.lower().replace(' ', '.')}@staff.invalid", username=name,
            password=hash_password(secrets.token_urlsafe(32)), active=True, force_password_change=False,
            fs_uniquifier=uuid.uuid4().hex, confirmed_at=datetime.now(timezone.utc),
        )  # fmt: skip
        user.roles = [roles[role]]
        db.session.add(user)
        db.session.flush()
        people.append(user.id)
        db.session.execute(
            text('UPDATE public."user" SET team_id = :team, contracted_weekly_hours = 40 WHERE id = :id'),
            {"team": team, "id": user.id},
        )
        second = {"PICK": "PACK", "PACK": "PICK", "RECEIVE": "PICK"}[skill]
        insert(
            "user_labour_skills",
            [{"user_id": user.id, "skill_code": skill, "level": 3 + len(people) % 2},
             {"user_id": user.id, "skill_code": second, "level": 2}],
        )  # fmt: skip
        insert("user_shift_patterns", [{"user_id": user.id, "pattern_code": f"DAY-{skill}", "effective_from": monday}])
    db.session.execute(
        text("SELECT wms.planning_generate_shifts(:first, :last, NULL, NULL)"),
        {"first": monday, "last": monday + timedelta(days=20)},
    )
    insert(
        "order_types",
        [{"code": code, "name": name, "active": True, "order_cutoff": cutoff, "dispatch_time": time(17),
          "weekend_dispatch": False} for code, name, cutoff in
         [("NEXT_DAY", "Next day", time(15)), ("STANDARD", "Standard", time(12)), ("STORE", "Store", time(10)),
          ("TRANSFER", "Transfer", time(10))]],
    )  # fmt: skip
    insert(
        "labour_workload_factors",
        [{"order_type_code": code, "activity_code": activity, "effective_from": monday, "units_per_order": units}
         # Store and transfer orders are not packed.
         for code, pick, pack in [("NEXT_DAY", 2.2, 1), ("STANDARD", 2.6, 1), ("STORE", 5, 0), ("TRANSFER", 5, 0)]
         for activity, units in (("PICK", pick), ("PACK", pack)) if units],
    )  # fmt: skip
    for day in range(14):
        when = date.today() + timedelta(days=day)
        for code, volume in (("NEXT_DAY", 190), ("STANDARD", 130), ("STORE", 10), ("TRANSFER", 4)):
            spread = min(12, volume // 4)
            expected = 0 if when.weekday() > 4 else volume + random.randint(-spread, spread)
            db.session.execute(
                text("SELECT wms.planning_save_forecast(:code, :day, NULL, :volume)"),
                {"code": code, "day": when, "volume": expected},
            )
    db.session.commit()
    return people


def lot_details(owner: str, number: int) -> dict:
    if owner != "HARBOUR":
        return {}
    expiry = date.today() + timedelta(days=21 if number == 3 else 120 + number * 9)
    return {"expiry_date": expiry, "lot": {"lot_code": f"HC{date.today():%y}{100 + number}"}}


def add_stock() -> None:
    faces = [
        row.id
        for row in db.session.query(Locations).filter_by(location_type_id="PICK").order_by(Locations.sort_sequence)
    ]
    reserve = [
        row.id
        for row in db.session.query(Locations).filter_by(location_type_id="BULK").order_by(Locations.sort_sequence)
    ]
    random.shuffle(reserve)
    pallet, triggers = 1000, []
    items = [("NORTHGATE", *item) for item in HOMEWARE] + [("HARBOUR", *item) for item in COFFEE]
    for number, (owner, sku, _name, _l, _w, _h, _weight, quantity) in enumerate(items):
        details = lot_details(owner, number)
        receiving.receive_blind(sku, quantity, faces[number], owner_id=owner, change_source="demo.seed", **details)
        for _ in range(random.randint(1, 3)):
            pallet += 1
            receiving.receive_blind(
                sku, random.choice((96, 120, 144, 192)), reserve.pop(), owner_id=owner,
                container=f"LP{pallet:08d}", change_source="demo.seed", **details,
            )  # fmt: skip
        # Two products start below their minimum, so the scheduler raises replenishments by itself.
        triggers.append({"location_id": faces[number], "item_id": sku, "owner_id": owner, "min": 12, "max": 72})
    insert("replenishment_trigger_levels", triggers)
    db.session.commit()


def add_inbound() -> None:
    owners = {owner.id: owner for owner in db.session.query(Owners)}
    clients = {client.id: client for client in db.session.query(Clients)}
    today = datetime.combine(date.today(), time(0), tzinfo=timezone.utc)
    insert(
        "receiving_slots",
        [{"id": f"BAY-{n}", "name": f"Receiving bay {n}", "active": True, "sort_order": n} for n in (1, 2, 3)],
    )
    db.session.commit()
    # PO-10482 and IN-2408 are the references used in the website's recording.
    orders = [
        ("PO-10482", "NORTHGATE", "KILNWORKS", 0, [("MUG-WHT-350", 240)]),
        # The getting started guide has every visitor receive 24 of these, so there must be plenty to go round.
        ("PO-10490", "NORTHGATE", "KILNWORKS", 0, [("MUG-BLU-350", 4800)]),
        ("PO-10483", "NORTHGATE", "KILNWORKS", 0, [("PLATE-WHT-27", 180), ("PLATE-WHT-20", 180), ("BOWL-WHT-16", 144)]),
        ("PO-10484", "NORTHGATE", "LOOMFIELD", 1, [("TOWEL-TEA-3", 300), ("APRON-NVY", 120), ("THROW-CRM", 60)]),
        ("PO-10485", "NORTHGATE", "BRIGHTPAN", 2, [("PAN-FRY-28", 96), ("PAN-SAUCE-18", 96)]),
        ("PO-20117", "HARBOUR", "ROASTERY", 0, [("COF-HOUSE-1KG", 240), ("COF-COLOM-250", 288)]),
        ("PO-20118", "HARBOUR", "ROASTERY", 3, [("COF-ETHIO-250", 288), ("COF-DECAF-250", 192)]),
    ]
    for reference, owner, supplier, days, lines in orders:
        create_order_with_lines(
            {
                "id": reference, "supplier": supplier, "status": "OPEN",
                "creation_date": today - timedelta(days=6), "expected_arrival_date": today + timedelta(days=days, hours=9),
                "lines": [{"id": f"{reference}-{n}", "product_id": sku, "expected_quantity": quantity, "status": "OPEN"}
                          for n, (sku, quantity) in enumerate(lines, start=1)],
            },
            owner=owners[owner], client=clients[owners[owner].client_id], order_type="PURCHASE_ORDER",
        )  # fmt: skip
    bookings = [
        ("IN-2408", "NORTHGATE", "PO-10482", "BAY-1", 0, 13), ("IN-2409", "NORTHGATE", "PO-10483", "BAY-2", 0, 14),
        ("IN-2410", "HARBOUR", "PO-20117", "BAY-1", 0, 15), ("IN-2411", "NORTHGATE", "PO-10484", "BAY-1", 1, 9),
        ("IN-2412", "NORTHGATE", "PO-10485", "BAY-2", 2, 10), ("IN-2413", "HARBOUR", "PO-20118", "BAY-3", 3, 11),
    ]  # fmt: skip
    for reference, client, order, bay, days, hour in bookings:
        lines = (
            db.session.query(InboundOrderLines).filter_by(inbound_order_id=order).order_by(InboundOrderLines.id).all()
        )
        start = today + timedelta(days=days, hours=hour)
        create_shipment(
            {
                "id": reference, "reference": order, "client_id": client, "type": "SHIPMENT", "receiving_slot_id": bay,
                "planned_start_at": start, "planned_end_at": start + timedelta(minutes=45),
                "indicative_quantity": sum(line.expected_quantity for line in lines),
                "lines": [{"id": f"{reference}-{n}", "inbound_order_line_id": line.id, "product_id": line.product_id,
                           "expected_quantity": line.expected_quantity} for n, line in enumerate(lines, start=1)],
            }
        )  # fmt: skip
        db.session.commit()

    # Received this morning and still waiting to be put away.
    create_order_with_lines(
        {"id": "PO-10479", "supplier": "KILNWORKS", "status": "OPEN", "creation_date": today - timedelta(days=9),
         "expected_arrival_date": today + timedelta(hours=7),
         "lines": [{"id": "PO-10479-1", "product_id": "VASE-STONE", "expected_quantity": 192, "status": "OPEN"},
                   {"id": "PO-10479-2", "product_id": "JAR-1L", "expected_quantity": 144, "status": "OPEN"}]},
        owner=owners["NORTHGATE"], client=clients["NORTHGATE"], order_type="PURCHASE_ORDER",
    )  # fmt: skip
    for line, sku, quantity, pallet in [("PO-10479-1", "VASE-STONE", 96, "LP00002001"),
                                        ("PO-10479-1", "VASE-STONE", 96, "LP00002002"),
                                        ("PO-10479-2", "JAR-1L", 72, "LP00002003")]:  # fmt: skip
        receiving.receive_by_purchase_order(sku, quantity, line, "INB", owner_id="NORTHGATE", container=pallet,
                                            change_source="demo.seed")  # fmt: skip
    db.session.commit()


def add_inspection() -> None:
    inspections.save_profile(
        {
            "id": "GOODS_IN_CHECK", "name": "Goods in check", "active": True,
            "description": "A quick check of new stock before it can be sold.",
            "steps": [
                {"step_code": "PACKAGING", "step_type": "QUESTION", "label": "Is the packaging undamaged?",
                 "configuration": {"answer_type": "boolean", "required": True}},
                {"step_code": "SAMPLE", "step_type": "QUESTION", "label": "How many of a sample of 10 are faulty?",
                 "configuration": {"answer_type": "number", "required": True, "min": 0, "max": 10}},
                {"step_code": "PASS", "step_type": "ACTION", "label": "Pass the stock",
                 "configuration": {"action": "SET_OUTCOME", "outcome": "PASS"},
                 "run_when": {"step": "SAMPLE", "op": "eq", "value": 0}},
                {"step_code": "FAIL", "step_type": "ACTION", "label": "Fail the stock",
                 "configuration": {"action": "SET_OUTCOME", "outcome": "FAIL"},
                 "run_when": {"step": "SAMPLE", "op": "gt", "value": 0}},
            ],
        }
    )  # fmt: skip
    insert(
        "product_inspection_profiles",
        [{"product_id": sku, "inspection_type_id": "QC", "inspection_profile_id": "GOODS_IN_CHECK"}
         for sku in ("VASE-STONE", "MUG-WHT-350", "LAMP-DESK-BLK")],
    )  # fmt: skip
    db.session.commit()
    receiving.receive_blind(
        "LAMP-DESK-BLK", 48, "QC01", owner_id="NORTHGATE", container="LP00002004", change_source="demo.seed"
    )
    db.session.commit()


def add_orders() -> dict[str, list[str]]:
    """Create orders in groups that later stand at different stages of the day."""
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    # Orders avoid the products kept low on purpose, so the waves can be fully reserved.
    low = {"CANDLE-CEDAR", "CLOCK-WALL-30", "COF-COLOM-250"}
    goods = {"NORTHGATE": [item[0] for item in HOMEWARE if item[0] not in low],
             "HARBOUR": [item[0] for item in COFFEE if item[0] not in low]}  # fmt: skip
    number, groups = 70410, {}

    def order(group, client, lines, *, kind, due, age, deliver_to=None):
        nonlocal number
        number += 1
        name, street, city, postcode = deliver_to or CUSTOMERS[number % len(CUSTOMERS)]
        reference = f"SO-{number}"
        create_order(
            {
                "id": reference, "alias": reference, "client_id": client, "customer": name,
                "delivery_name": name, "delivery_address_1": street, "delivery_city": city,
                "delivery_postcode": postcode, "delivery_country": "GB", "order_type": kind, "ship_by_date": due,
                "lines": [{"id": f"{reference}-{n}", "alias": str(n), "product_id": sku, "owner_id": client,
                           "ordered_quantity": quantity} for n, (sku, quantity) in enumerate(lines, start=1)],
            }
        )  # fmt: skip
        db.session.execute(
            text("UPDATE wms.orders SET creation_date = :at WHERE id = :id"), {"at": now - age, "id": reference}
        )
        groups.setdefault(group, []).append(reference)

    def basket(client, size, most=2):
        return [(sku, random.randint(1, most)) for sku in random.sample(goods[client], size)]

    for group, count, size in (("shipped", 14, 2), ("packing", 5, 2), ("picking", 8, 3), ("ready", 8, 2)):
        for index in range(count):
            client = "HARBOUR" if index % 4 == 3 else "NORTHGATE"
            days = 1 + index % 6 if group == "shipped" else 0
            order(group, client, basket(client, size), kind="NEXT_DAY" if index % 2 else "STANDARD",
                  due=now + timedelta(hours=2 + index % 5) - timedelta(days=days),
                  age=timedelta(days=days, hours=20 + index % 4))  # fmt: skip
    for group, count in (("singles_packing", 6), ("singles", 9)):
        for index in range(count):
            client = "HARBOUR" if index % 4 == 3 else "NORTHGATE"
            order(group, client, basket(client, 1), kind="NEXT_DAY" if index % 2 else "STANDARD",
                  due=now + timedelta(hours=3 + index % 4), age=timedelta(hours=18 + index % 4))  # fmt: skip
    for index in range(26):
        client = "HARBOUR" if index % 5 == 4 else "NORTHGATE"
        order("new", client, basket(client, 1 if index % 3 else 3), kind="NEXT_DAY" if index % 2 else "STANDARD",
              due=now + timedelta(hours=5 + index), age=timedelta(minutes=12 * index + 5))  # fmt: skip

    oldest_pallet = dict(
        db.session.execute(
            text(
                "SELECT DISTINCT ON (i.product_id) i.product_id, i.quantity FROM wms.inventory i "
                "JOIN wms.locations l ON l.id = i.location_id WHERE l.location_type_id = 'BULK' "
                "ORDER BY i.product_id, i.creation_date, i.id"
            )
        ).all()
    )

    # Each product's oldest pallet is used once, so every order gets the whole pallets it asks for.
    # A line with a pallet and a few more takes the rest from the pick face.
    for group, kind, place, hours, pallets, loose in [
        ("store_staged", "STORE", "York", 3, {"TOWEL-TEA-3": 0, "JAR-500ML": 6}, {"MUG-WHT-350": 8, "CANDLE-FIG": 6}),
        ("stores", "STORE", "Leeds", 6, {"PLATE-WHT-27": 0, "BOWL-WHT-16": 8}, {"COASTER-CRK-6": 12, "APRON-NVY": 6}),
        ("stores", "STORE", "Quayside", 7, {"COF-HOUSE-1KG": 10}, {"TEA-EARL-50": 12, "CHOC-HOT-300": 6}),
        ("transfers", "TRANSFER", "Midlands", 9, {"MUG-BLU-350": 0, "JAR-1L": 6}, {"KNIFE-CHEF-20": 6}),
        ("new", "STORE", "Bristol", 26, {"MUG-WHT-350": 0, "GLASS-TUM-4": 4}, {"PLATE-WHT-20": 8}),
        ("new", "STORE", "Norwich", 27, {"FRAME-A4-BLK": 0}, {"CUTLERY-16": 4, "BOARD-BAM-L": 4, "JAR-500ML": 6}),
        ("new", "STORE", "Quayside", 28, {}, {"COF-HOUSE-250": 24, "TEA-EARL-50": 12}),
        ("new", "TRANSFER", "Midlands", 30, {"APRON-NVY": 0, "PLATE-WHT-20": 6}, {"MUG-BLU-350": 8}),
        ("new", "TRANSFER", "South", 31, {"COF-DECAF-250": 0, "TEA-MINT-50": 0}, {"COF-ETHIO-250": 8}),
    ]:
        client, *deliver_to = STORES[place]
        lines = [(sku, oldest_pallet[sku] + extra) for sku, extra in pallets.items()] + list(loose.items())
        order(group, client, lines, kind=kind, due=now + timedelta(hours=hours), age=timedelta(hours=22 - hours // 2),
              deliver_to=deliver_to)  # fmt: skip
    # More than the warehouse holds, so there is a problem order to look into.
    order(
        "new",
        "NORTHGATE",
        [("CLOCK-WALL-30", 900)],
        kind="STORE",
        due=now + timedelta(days=2),
        age=timedelta(hours=4),
        deliver_to=STORES["Leeds"][1:],
    )
    db.session.commit()
    return groups


def handset_settings(process: HandsetProcesses, **values) -> dict:
    """The process's own settings with some values changed."""
    settings = {key: dict(entry) for key, entry in (process.settings or {}).items()}
    for key, value in values.items():
        settings[key] = {**settings.get(key, {"type": "String"}), "value": value}
    return settings


def add_store_picking() -> None:
    """Allocation, clustering and handset setup for orders that skip the pack bench."""
    pallets = AllocationSearchRules(
        code="Find full pallets in reserve", sql_query=FULL_PALLET_RULE, timeout_ms=1500, is_active=True,
        description="Whole reserve pallets that fit within the quantity still needed",
    )  # fmt: skip
    pick_faces = db.session.query(AllocationSearchRules).filter_by(code="Find stock in pick area").one()
    template = AllocationTemplates(
        code="Store Picking", description="Full pallets from reserve, then the rest from the pick faces", is_active=True
    )
    db.session.add_all([pallets, template])
    db.session.flush()
    for sequence, (name, rule) in enumerate(
        [("Full pallets from reserve", pallets), ("The rest from the pick faces", pick_faces)], start=1
    ):
        db.session.add(
            AllocationTemplateSequences(
                allocation_template_id=template.id, sequence=sequence, step_name=name,
                allocation_search_rule_id=rule.id, progression_mode="CONTINUE_IF_REMAINING",
            )
        )  # fmt: skip
    db.session.add(
        GlobalSettings(key=WAVE_TEMPLATES_SETTING, value=json.dumps({"STORE_PICK": template.code}),
                       description="Allocation template each wave strategy uses. Others search the pick faces.")
    )  # fmt: skip

    source = db.session.get(ScheduledJob, "Cluster Wave by Order Container")
    settings = {key: dict(entry) for key, entry in source.settings.items()}
    settings["created_task_subtype"] = {"type": "String", "default": ""}
    settings["full_pallet_subtype"] = {"type": "String", "default": ""}
    for key, value in {
        "wave_strategy_to_apply": "STORE_PICK", "allowed_containers": "CAGE",
        "created_task_subtype": "STORE_PICK", "full_pallet_subtype": "FULL_PALLET",
    }.items():  # fmt: skip
        settings[key]["value"] = value
    db.session.add(
        ScheduledJob(
            id="Cluster Store and Transfer Waves", func_ref=source.func_ref, trigger=source.trigger,
            seconds=source.seconds, args_json=[], kwargs_json={}, paused=False, settings=settings,
        )
    )  # fmt: skip

    processes = {process.script_location: process for process in db.session.query(HandsetProcesses)}
    bulk = processes["Picking/bulk_picking.py"]
    full_pallet = processes["Picking/full_pallet_picking.py"]
    for install in db.session.query(HandsetProcessInstalls).filter_by(process_id=full_pallet.id):
        install.settings = handset_settings(full_pallet, staging_location_id="MARSHAL-1")
    store = HandsetProcessInstalls(
        process_id=bulk.id, menu_path="3. Pick/4. Store Picking", display_name="Store Picking", active=True,
        settings=handset_settings(
            bulk, screen_title="Store Picking", task_subtype_filter="STORE_PICK", valid_equipment_types="TRUCK",
            staging_location_id="MARSHAL-1",
        ),
    )  # fmt: skip
    store.roles = list(db.session.query(HandsetProcessInstalls).filter_by(process_id=bulk.id).first().roles)
    db.session.add(store)
    db.session.commit()


def cluster_singles(wave_id: int) -> None:
    """One tote for the whole wave, as the bulk clustering job makes it."""
    allocations = (
        db.session.query(Allocations)
        .join(WaveOrderlines, WaveOrderlines.id == Allocations.wave_assignment_id)
        .filter(WaveOrderlines.wave_id == wave_id)
        .order_by(Allocations.id)
        .all()
    )
    header = _create_task_header_for_container(
        wave_id, f"W{wave_id}_A{allocations[0].id}_C001", "TOTE", 50, task_subtype="BULK_PICK"
    )
    for allocation in allocations:
        _add_allocation_to_task(header, allocation, 50)
    change_status(wave_id, "READY")


def run_waves(groups: dict[str, list[str]], people: list[int]) -> None:
    insert("wave_strategies", [
        {"id": "MULTI_CONTAINER_PICK", "description": "One tote per order", "active": True},
        {"id": "SINGLES_BULK", "description": "Single-line orders picked together", "active": True},
        {"id": "STORE_PICK", "description": "Full pallets from reserve, the rest one order at a time", "active": True},
    ])  # fmt: skip
    parcels = "SELECT * FROM wave_candidates WHERE coalesce(order_type, '') NOT IN ('STORE', 'TRANSFER')"
    insert("wave_profiles", [
        {"id": "multi_line_orders", "name": "eCom Multi Line", "active": True, "wave_strategy_id": "MULTI_CONTAINER_PICK",
         "description": "Each order is picked into its own tote on a trolley, then packed at the pack bench",
         "filter_sql": f"SELECT orderline_id FROM ({parcels}) AS parcels WHERE order_id IN "
                       "(SELECT order_id FROM wave_candidates GROUP BY order_id HAVING count(*) > 1)"},
        {"id": "single_line_orders", "name": "eCom Singles", "active": True, "wave_strategy_id": "SINGLES_BULK",
         "description": "Orders with one line are picked together in bulk, then packed one by one at the pack bench",
         "filter_sql": f"SELECT orderline_id FROM ({parcels}) AS parcels WHERE order_id IN "
                       "(SELECT order_id FROM wave_candidates GROUP BY order_id HAVING count(*) = 1)"},
        {"id": "store_picks", "name": "Store Picks", "active": True, "wave_strategy_id": "STORE_PICK",
         "description": "Full pallets from reserve, the rest from the pick faces one store at a time, then marshalling",
         "filter_sql": "SELECT orderline_id FROM wave_candidates WHERE order_type = 'STORE'"},
        {"id": "transfer_orders", "name": "Transfer Orders", "active": True, "wave_strategy_id": "STORE_PICK",
         "description": "Picked like store orders and taken straight to marshalling",
         "filter_sql": "SELECT orderline_id FROM wave_candidates WHERE order_type = 'TRANSFER'"},
    ])  # fmt: skip
    db.session.execute(text("UPDATE wms.wave_profiles SET auto_allocate = true, auto_cluster = true, auto_release = true"))
    db.session.commit()

    waves, profiles = {}, {}
    for group, name, profile in (
        ("shipped", "Last week", "multi_line_orders"),
        ("packing", "Morning 1", "multi_line_orders"),
        ("picking", "Morning 2", "multi_line_orders"),
        ("ready", "Afternoon 1", "multi_line_orders"),
        ("singles_packing", "Singles 1", "single_line_orders"),
        ("singles", "Singles 2", "single_line_orders"),
        ("store_staged", "Stores 1", "store_picks"),
        ("stores", "Stores 2", "store_picks"),
        ("transfers", "Transfers 1", "transfer_orders"),
    ):
        profiles[group] = profile
        # Sample waves stay at the stage given here; waves visitors create follow their profile.
        wave = create_wave(name, profile, priority=50, auto_allocate=False, auto_cluster=False, auto_release=False)
        db.session.commit()
        waves[group] = wave_id = wave["wave_id"]
        change_membership(wave_id, groups[group])
        db.session.commit()
        queue_wave(wave_id)
        db.session.commit()
    execute_queue(batch_size=500, max_batches=20)
    db.session.commit()
    for group, wave_id in waves.items():
        change_status(wave_id, "CLUSTERING")
        db.session.commit()
        if profiles[group] == "single_line_orders":
            cluster_singles(wave_id)
        else:
            result = (
                cluster_wave_by_order_container(wave_id, "TOTE")
                if profiles[group] == "multi_line_orders"
                else cluster_wave_by_order_container(
                    wave_id, "CAGE", created_task_subtype="STORE_PICK", full_pallet_subtype="FULL_PALLET"
                )
            )
            if result.get("success") is False:
                raise RuntimeError(f"Clustering {group} failed: {result}")
        db.session.commit()
        if group != "ready":
            change_status(wave_id, "RELEASED")
            db.session.commit()

    pickers = people[2:6]
    tote = 0
    filled = {}
    for group in ("shipped", "packing"):
        headers = [
            row.id for row in db.session.query(TaskHeader.id).filter_by(wave_id=waves[group]).order_by(TaskHeader.id)
        ]
        for index, header_id in enumerate(headers):
            tote += 1
            container, picker = f"TOTE{tote:03d}", pickers[index % len(pickers)]
            assign_tasks_to_user(picker, [header_id], container_ids=[container])
            details = (
                db.session.query(TaskDetail).filter_by(task_header_id=header_id).order_by(TaskDetail.sequence).all()
            )
            for detail_id, quantity in [(row.id, row.planned_quantity) for row in details]:
                complete_pick_step(detail_id, picker, quantity, "PACK_IN", to_container_id=container)
            filled.setdefault(group, []).append(container)

    # Singles wait at the pack bench in one tote; store goods go straight to the marshalling lane.
    for group, destination in (("singles_packing", "PACK_IN"), ("store_staged", "MARSHAL-1")):
        headers = db.session.query(TaskHeader).filter_by(wave_id=waves[group]).order_by(TaskHeader.id).all()
        for index, (header_id, container) in enumerate([(row.id, row.container_id) for row in headers]):
            picker = pickers[index % len(pickers)]
            assign_tasks_to_user(picker, [header_id])
            details = db.session.query(TaskDetail).filter_by(task_header_id=header_id).order_by(TaskDetail.sequence)
            for detail_id, quantity in [(row.id, row.planned_quantity) for row in details]:
                complete_pick_step(detail_id, picker, quantity, destination, to_container_id=container)

    move_containers(filled["shipped"], "PACK_OUT", allocation_policy="allow_all_stock_moves")
    owners = dict(
        db.session.execute(
            text("SELECT container_id, min(owner_id) FROM wms.inventory WHERE container_id = ANY(:totes) GROUP BY 1"),
            {"totes": filled["shipped"]},
        ).all()
    )
    loads = []  # A shipment carries one client's goods.
    for client in ("NORTHGATE", "HARBOUR"):
        totes = [container for container in filled["shipped"] if owners[container] == client]
        loads += [totes[start : start + 3] for start in range(0, len(totes), 3)]
    for index, load in enumerate(loads):
        when = datetime.now(timezone.utc) - timedelta(days=1 + index % 6)
        shipment = create_outbound_shipment(reference=f"SHP-{5201 + index}", shipment_type="ORDER", carrier="Swiftline")
        add_lines_from_containers(shipment.id, container_ids=load)
        ship_outbound_shipment(shipment.id, tracking_reference=f"SW{880100 + index}", shipped_at=when)
    # Spread the finished picks over the past week for the "completed work" chart.
    db.session.execute(
        text(
            "UPDATE wms.task_header SET completed_at = completed_at - make_interval(days => (1 + id % 6)::int), "
            "assigned_at = assigned_at - make_interval(days => (1 + id % 6)::int), "
            "creation_date = creation_date - make_interval(days => (1 + id % 6)::int) WHERE wave_id = :wave"
        ),
        {"wave": waves["shipped"]},
    )
    db.session.commit()

    departure = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) + timedelta(hours=4)
    for reference, vehicle, dock, hours in (
        ("RUN-311", "YK21 WTA", "DOCK-1", 0),
        ("RUN-312", "YK23 WTB", "DOCK-2", 24),
    ):
        create_journey(reference=reference, planned_departure=departure + timedelta(hours=hours), carrier="Swiftline",
                       vehicle_reference=vehicle, dock_location_id=dock)  # fmt: skip
        db.session.commit()


def seed() -> dict[str, int]:
    check_database_is_empty()
    random.seed(20)  # The same warehouse every night.
    add_master_data()
    add_locations()
    add_printer()
    people = add_staff()
    add_stock()
    add_inbound()
    add_inspection()
    add_store_picking()
    run_waves(add_orders(), people)
    request_counts(db.session, location_id="A01A01", to_location_id="A02A02", note="Weekly count")
    db.session.add(
        GlobalSettings(key=DEMO_MARKER, value=date.today().isoformat(),
                       description="Marks a database of sample data. The nightly reset only replaces marked databases.")
    )  # fmt: skip
    db.session.commit()
    names = (
        "products",
        "locations",
        "inventory",
        "orders",
        "waves",
        "task_header",
        "outbound_shipments",
        "inbound_orders",
    )
    counts = {name: db.session.execute(text(f"SELECT count(*) FROM wms.{name}")).scalar() for name in names}
    counts["waves"] = db.session.query(Waves).count()
    return counts
