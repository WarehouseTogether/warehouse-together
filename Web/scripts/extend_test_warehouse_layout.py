#!/usr/bin/env python3
"""Extend measured test racks to A–J, bays 1–8, levels A–E, positions 1–3.

Dry-run by default. Inserts missing zones/locations only; existing rows and
operational references are preserved. Re-running is safe.
"""

from datetime import datetime, timezone
from decimal import Decimal
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from sqlalchemy import create_engine, text


def desired_locations():
    rows = []
    for aisle in 'ABCDEFGHIJ':
        index = ord(aisle) - ord('A')
        y = Decimal(index) + Decimal((index + 1) // 2) * Decimal('2.7') + Decimal(index // 2) * Decimal('0.2')
        for bay in range(1, 9):
            for level in 'ABCDE':
                kind = 'PICK' if level == 'A' else 'BULK'
                for position in range(1, 4):
                    rows.append(
                        dict(
                            id=f'{aisle}{bay:02}{level}{position:02}',
                            zone_id=f'{aisle}_{kind}',
                            location_type_id=kind,
                            x=Decimal((bay - 1) * 3 + position - 1) * Decimal('1.2'),
                            y=y,
                            z=Decimal(ord(level) - ord('A')) * Decimal('1.8'),
                            length=Decimal('1.2'),
                            width=Decimal('1'),
                            height=Decimal('1.6'),
                        )
                    )
    return rows


def run(apply):
    from Web.config import SQLALCHEMY_DATABASE_URI

    expected = desired_locations()
    with create_engine(SQLALCHEMY_DATABASE_URI).begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout='5s'"))
        if apply:
            conn.execute(text('LOCK TABLE wms.zones, wms.locations IN SHARE ROW EXCLUSIVE MODE'))
        existing = {r['id']: dict(r) for r in conn.execute(text('SELECT * FROM wms.locations')).mappings()}
        zones = set(conn.execute(text('SELECT id FROM wms.zones')).scalars())
        for row in expected:
            if row['id'] in existing:
                old = existing[row['id']]
                if any(old[k] != v for k, v in row.items()):
                    raise ValueError(f'Existing location differs from planned layout: {row["id"]}')
        additions = [row for row in expected if row['id'] not in existing]
        new_zones = sorted({row['zone_id'] for row in expected} - zones)
        summary = {
            'rack_locations': len(expected),
            'new_locations': len(additions),
            'new_pick_locations': sum(r['location_type_id'] == 'PICK' for r in additions),
            'new_bulk_locations': sum(r['location_type_id'] == 'BULK' for r in additions),
            'new_zones': new_zones,
        }
        if apply and (additions or new_zones):
            target = ROOT / 'output/warehouse-3d' / f'{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-extension.json'
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('x') as handle:
                target.chmod(0o600)
                json.dump(
                    {'new_locations': additions, 'new_zones': new_zones, 'summary': summary},
                    handle,
                    default=str,
                    indent=2,
                )
            for zone in new_zones:
                conn.execute(
                    text('INSERT INTO wms.zones (id,description) VALUES (:id,:description)'),
                    {
                        'id': zone,
                        'description': f'Aisle {zone[0]} {"picking" if zone.endswith("PICK") else "bulk storage"}',
                    },
                )
            if additions:
                conn.execute(
                    text(
                        'INSERT INTO wms.locations (id,zone_id,location_type_id,x,y,z,length,width,height) VALUES (:id,:zone_id,:location_type_id,:x,:y,:z,:length,:width,:height)'
                    ),
                    additions,
                )
            actual = {r['id']: dict(r) for r in conn.execute(text('SELECT * FROM wms.locations')).mappings()}
            assert all(actual[k] == v for k, v in existing.items()), 'Existing locations changed'
            assert all(all(actual[row['id']][key] == value for key, value in row.items()) for row in expected)
            summary['receipt'] = str(target)
        summary['applied'] = apply
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    run(parser.parse_args().apply)
