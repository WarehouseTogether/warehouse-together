#!/usr/bin/env python3
"""One-time correction of the local test rack IDs and measured 3D layout.

Dry-run by default. Refuses a second application once geometry is populated.
No operational rows are deleted and no triggers are disabled.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine, text

CODE = re.compile(r'^([A-Z])(\d{2})([A-Z])(\d{2})$')
FIELDS = ('x', 'y', 'z', 'length', 'width', 'height')
EXTRA_REFS = [
    ('wms', 'inventory_transaction_log', 'from_location_id'),
    ('wms', 'inventory_transaction_log', 'to_location_id'),
    ('wms', 'outbound_shipment_lines', 'source_location_id_snapshot'),
]


def swap_code(code):
    match = CODE.fullmatch(code)
    if not match:
        raise ValueError(f'Not a rack location: {code}')
    aisle, position, level, bay = match.groups()
    if int(position) < 1 or int(bay) < 1:
        raise ValueError(f'Bay and position must be positive: {code}')
    return f'{aisle}{bay}{level}{position}'


def make_plan(rows):
    racks = [row for row in rows if CODE.fullmatch(row['id'])]
    if not racks:
        raise ValueError('No matching rack locations found')
    if any(row.get(field) is not None for row in racks for field in FIELDS):
        raise ValueError('Rack geometry already exists; refusing to swap IDs again or overwrite measurements')
    positions = defaultdict(int)
    for row in racks:
        new = swap_code(row['id'])
        positions[new[0]] = max(positions[new[0]], int(new[4:6]))
    result = []
    for row in racks:
        old = row['id']
        new = swap_code(old)
        aisle = ord(new[0]) - ord('A')
        # A/B face each other across an aisle; B/C have a back-to-back flue.
        y = Decimal(aisle) + Decimal((aisle + 1) // 2) * Decimal('2.7') + Decimal(aisle // 2) * Decimal('0.2')
        result.append(
            {
                'old': old,
                'new': new,
                'temporary': f'__W3D_RENAME__{old}',
                'x': Decimal(((int(new[1:3]) - 1) * positions[new[0]]) + int(new[4:6]) - 1) * Decimal('1.2'),
                'y': y,
                'z': Decimal(ord(new[3]) - ord('A')) * Decimal('1.8'),
                'length': Decimal('1.2'),
                'width': Decimal('1.0'),
                'height': Decimal('1.6'),
            }
        )
    existing = {row['id'] for row in rows}
    old_ids = {row['old'] for row in result}
    new_ids = {row['new'] for row in result}
    if len(new_ids) != len(result) or new_ids & (existing - old_ids):
        raise ValueError('Renamed IDs would collide with another location')
    if any(row['temporary'] in existing for row in result):
        raise ValueError('Temporary rename namespace already exists')
    return result


def qualified(schema, table):
    return f'"{schema}"."{table}"'


def foreign_keys(conn):
    return list(
        conn.execute(
            text("""
        SELECT ns.nspname AS schema, t.relname AS table, k.conname AS name,
               a.attname AS column, k.condeferrable AS deferrable,
               k.condeferred AS deferred, cardinality(k.conkey) AS arity
        FROM pg_constraint k JOIN pg_class t ON t.oid=k.conrelid
        JOIN pg_namespace ns ON ns.oid=t.relnamespace
        JOIN pg_attribute a ON a.attrelid=t.oid AND a.attnum=ANY(k.conkey)
        WHERE k.contype='f' AND k.confrelid='wms.locations'::regclass
        ORDER BY 1,2,3
    """)
        ).mappings()
    )


def run(apply=False):
    from Web.config import SQLALCHEMY_DATABASE_URI

    engine = create_engine(SQLALCHEMY_DATABASE_URI)
    backup_path = None
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        conn.execute(text("SET LOCAL statement_timeout = '120s'"))
        fks = foreign_keys(conn)
        if any(fk['arity'] != 1 for fk in fks):
            raise ValueError('Composite foreign key found; review required')
        refs = sorted(set((fk['schema'], fk['table'], fk['column']) for fk in fks) | set(EXTRA_REFS))
        tables = sorted({(s, t) for s, t, _ in refs} | {('wms', 'locations')})
        if apply:
            # Block background writers for this short correction; rollback restores all DDL too.
            conn.execute(
                text('LOCK TABLE ' + ', '.join(qualified(*item) for item in tables) + ' IN ACCESS EXCLUSIVE MODE')
            )
            if list(foreign_keys(conn)) != list(fks):
                raise ValueError('Location foreign keys changed during planning')
        locations = list(conn.execute(text('SELECT * FROM wms.locations ORDER BY id')).mappings())
        plan = make_plan(locations)
        mapping = {row['old']: row['new'] for row in plan}
        ids = list(mapping)
        snapshots = {}
        columns_by_table = defaultdict(list)
        for s, t, col in refs:
            columns_by_table[(s, t)].append(col)
        for (s, t), columns in columns_by_table.items():
            where = ' OR '.join(f'"{column}" = ANY(:ids)' for column in columns)
            if t == 'inventory_transaction_log':
                where += " OR old_row->>'location_id' = ANY(:ids) OR new_row->>'location_id' = ANY(:ids)"
            snapshots[(s, t)] = list(
                conn.execute(text(f'SELECT * FROM {qualified(s, t)} WHERE {where}'), {'ids': ids}).mappings()
            )
        counts = {f'{s}.{t}': len(rows) for (s, t), rows in snapshots.items()}
        summary = {
            'rack_locations': len(plan),
            'changed_ids': sum(p['old'] != p['new'] for p in plan),
            'unmapped_other_locations': len(locations) - len(plan),
            'affected_rows': counts,
            'examples': plan[:3],
        }
        if not apply:
            print(json.dumps(summary, default=str, indent=2))
            return
        backup_path = (
            ROOT / 'output' / 'warehouse-3d' / (datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-before.json')
        )
        backup_path.parent.mkdir(parents=True, exist_ok=True)
        with backup_path.open('x') as output:
            backup_path.chmod(0o600)
            json.dump(
                {
                    'plan': plan,
                    'locations': [dict(row) for row in locations],
                    'tables': {f'{s}.{t}': [dict(row) for row in rows] for (s, t), rows in snapshots.items()},
                    'foreign_keys': [dict(row) for row in fks],
                },
                output,
                default=str,
            )
        conn.execute(
            text(
                'CREATE TEMP TABLE layout_mapping (old text PRIMARY KEY, new text UNIQUE, temporary text UNIQUE, x numeric, y numeric, z numeric, length numeric, width numeric, height numeric) ON COMMIT DROP'
            )
        )
        conn.execute(
            text('INSERT INTO layout_mapping VALUES (:old,:new,:temporary,:x,:y,:z,:length,:width,:height)'), plan
        )
        for fk in fks:
            if not fk['deferrable']:
                conn.execute(
                    text(
                        f'ALTER TABLE {qualified(fk["schema"], fk["table"])} ALTER CONSTRAINT "{fk["name"]}" DEFERRABLE INITIALLY DEFERRED'
                    )
                )
        conn.execute(text('SET CONSTRAINTS ALL DEFERRED'))
        # Correct historical snapshots before the inventory trigger writes new rename audit entries.
        for s, t, col in EXTRA_REFS:
            conn.execute(
                text(
                    f'UPDATE {qualified(s, t)} r SET "{col}"=m.new FROM layout_mapping m WHERE r."{col}"=m.old AND m.old<>m.new'
                )
            )
        for col in ('old_row', 'new_row'):
            conn.execute(
                text(
                    f"UPDATE wms.inventory_transaction_log r SET {col}=jsonb_set(r.{col}, '{{location_id}}', to_jsonb(m.new), false) FROM layout_mapping m WHERE r.{col}->>'location_id'=m.old AND m.old<>m.new"
                )
            )
        # Two phases also avoid immediate unique-key collisions on referencing tables.
        for source, target in [('old', 'temporary'), ('temporary', 'new')]:
            conn.execute(text(f'UPDATE wms.locations l SET id=m.{target} FROM layout_mapping m WHERE l.id=m.{source}'))
            for fk in fks:
                if fk['schema'] == 'wms' and fk['table'] == 'inventory':
                    continue  # One audit entry per actual ID change, without temporary IDs.
                conn.execute(
                    text(
                        f'UPDATE {qualified(fk["schema"], fk["table"])} r SET "{fk["column"]}"=m.{target} FROM layout_mapping m WHERE r."{fk["column"]}"=m.{source}'
                    )
                )
        conn.execute(
            text("SELECT set_config('wms.audit_action', :context, true)"),
            {'context': json.dumps({'change_type': 'LOCATION_RENAME', 'change_source': 'TEST_DATA_SETUP'})},
        )
        conn.execute(
            text(
                "UPDATE wms.inventory r SET location_id=m.new FROM layout_mapping m WHERE r.location_id=m.old AND m.old<>m.new"
            )
        )
        conn.execute(
            text(
                'UPDATE wms.locations l SET x=m.x,y=m.y,z=m.z,length=m.length,width=m.width,height=m.height FROM layout_mapping m WHERE l.id=m.new'
            )
        )
        conn.execute(text('SET CONSTRAINTS ALL IMMEDIATE'))
        for fk in fks:
            if not fk['deferrable']:
                conn.execute(
                    text(
                        f'ALTER TABLE {qualified(fk["schema"], fk["table"])} ALTER CONSTRAINT "{fk["name"]}" NOT DEFERRABLE INITIALLY IMMEDIATE'
                    )
                )
        # Verify every captured row retained all values except intended location references.
        for (s, t), before in snapshots.items():
            if not before:
                continue
            if 'id' not in before[0]:
                raise ValueError(f'Expected id key for verification in {s}.{t}')
            after = {
                str(row['id']): dict(row)
                for row in conn.execute(
                    text(f'SELECT * FROM {qualified(s, t)} WHERE id = ANY(:ids)'),
                    {'ids': [row['id'] for row in before]},
                ).mappings()
            }
            for old in before:
                expected = dict(old)
                for col in columns_by_table[(s, t)]:
                    expected[col] = mapping.get(expected[col], expected[col])
                if t == 'inventory_transaction_log':
                    for col in ('old_row', 'new_row'):
                        if isinstance(expected[col], dict) and expected[col].get('location_id') in mapping:
                            expected[col] = {**expected[col], 'location_id': mapping[expected[col]['location_id']]}
                if expected != after.get(str(old['id'])):
                    raise ValueError(f'Unexpected row change in {s}.{t}, id={old["id"]}')
        after_locations = {r['id']: dict(r) for r in conn.execute(text('SELECT * FROM wms.locations')).mappings()}
        by_old = {p['old']: p for p in plan}
        assert len(after_locations) == len(locations)
        for old in locations:
            expected = dict(old)
            if old['id'] in by_old:
                p = by_old[old['id']]
                expected.update({field: p[field] for field in FIELDS})
                expected['id'] = p['new']
            if expected != after_locations.get(expected['id']):
                raise ValueError(f'Unexpected location change: {old["id"]}')
        if list(foreign_keys(conn)) != list(fks):
            raise ValueError('Foreign-key settings were not restored')
        summary['backup'] = str(backup_path)
    summary['committed'] = True
    backup_path.with_name(backup_path.name.replace('-before.json', '-result.json')).write_text(
        json.dumps(summary, default=str, indent=2) + '\n'
    )
    print(json.dumps(summary, default=str, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    run(parser.parse_args().apply)
