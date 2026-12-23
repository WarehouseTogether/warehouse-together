# ruff: noqa: F401, F811 -- imported pytest fixtures
"""Final-review probes for the serial-tracking branch (leave-FULL sweep edge cases).

Run with STOCK_POSTGRES_TESTS=1; everything lives in the disposable schema of ``serial_db``.
"""
import os

import pytest
from sqlalchemy import text

from Web.database import db
from Web.engine.inventory import serial_mode_sweep
from Web.models import Containers, Inventory, InventoryTransactionLog, Products
from tests.web.engine.inventory.test_serials_full_postgres import full_db, serial_line
from tests.web.engine.inventory.test_serials_postgres import PRODUCT, serial_db, stock_db, sweep

pytestmark = pytest.mark.skipif(os.environ.get('STOCK_POSTGRES_TESTS') != '1', reason='isolated PostgreSQL tests')


def leave_full(session, mode='OUT'):
    session.execute(text("UPDATE wms.products SET serial_capture = :m WHERE id = :id"), {'m': mode, 'id': PRODUCT})
    session.commit()


def serials_left(session):
    session.expire_all()
    return sorted(r.serial_number for r in session.query(Inventory).filter(Inventory.serial_number.isnot(None)))


def test_sweep_keyset_walks_mixed_case_serials_in_small_batches(full_db):
    for s in ['b2', 'A1', 'c3', 'B10', 'a2', 'Z9', 'z10']:
        serial_line(full_db, s, location='DEST')
    leave_full(full_db)
    result = serial_mode_sweep.clear_serials_left_full(batch_size=2, session=full_db)
    assert result['cleared'] == 7 and serials_left(full_db) == []


def test_sweep_keeps_serials_under_a_packed_ancestor_three_levels_up(full_db):
    full_db.add(Containers(id='TOP', packing_close={'request': {}}))
    full_db.flush()
    full_db.add(Containers(id='MID', parent_container_id='TOP'))
    full_db.flush()
    full_db.add(Containers(id='LOW', parent_container_id='MID'))
    full_db.commit()
    serial_line(full_db, 'DEEP', location='DEST', container='LOW')
    serial_line(full_db, 'LOOSE', location='DEST')
    leave_full(full_db)
    serial_mode_sweep.clear_serials_left_full(batch_size=1, session=full_db)
    assert serials_left(full_db) == ['DEEP']


def test_marker_is_not_reset_when_the_product_left_full_again_during_the_run(full_db, monkeypatch):
    for s in ['A1', 'A2', 'A3']:
        serial_line(full_db, s, location='DEST')
    leave_full(full_db)
    real = serial_mode_sweep._clear_batch
    state = {'n': 0}

    def flaky(session, product_id, after, batch_size):
        out = real(session, product_id, after, batch_size)
        state['n'] += 1
        if state['n'] == 1:  # back to FULL and out again: a newer request
            full_db.execute(text("UPDATE wms.products SET serial_capture = 'FULL' WHERE id = :id"), {'id': PRODUCT})
            full_db.execute(text("SELECT pg_sleep(0.01)"))
            full_db.commit()
            full_db.execute(text("UPDATE wms.products SET serial_capture = 'IN_OUT' WHERE id = :id"), {'id': PRODUCT})
            full_db.commit()
        return out

    monkeypatch.setattr(serial_mode_sweep, '_clear_batch', flaky)
    serial_mode_sweep.clear_serials_left_full(batch_size=1, session=full_db)
    full_db.expire_all()
    assert full_db.get(Products, PRODUCT).serial_clear_requested_at is not None
    monkeypatch.undo()
    assert sweep(full_db)['products'] == 1
    assert full_db.get(Products, PRODUCT).serial_clear_requested_at is None


def test_sweep_resumes_after_a_failed_batch_and_clears_each_line_once(full_db, monkeypatch):
    for i in range(7):
        serial_line(full_db, f'R{i}', location='DEST')
    leave_full(full_db)
    real = serial_mode_sweep._clear_batch
    state = {'n': 0}

    def boom(session, product_id, after, batch_size):
        state['n'] += 1
        if state['n'] == 3:
            raise RuntimeError('boom')
        return real(session, product_id, after, batch_size)

    monkeypatch.setattr(serial_mode_sweep, '_clear_batch', boom)
    with pytest.raises(RuntimeError):
        serial_mode_sweep.clear_serials_left_full(batch_size=2, session=full_db)
    assert len(serials_left(full_db)) == 3 and full_db.get(Products, PRODUCT).serial_clear_requested_at is not None
    monkeypatch.undo()
    assert sweep(full_db)['cleared'] == 3 and serials_left(full_db) == []
    cleared_events = full_db.query(InventoryTransactionLog).filter_by(change_type='SERIAL_MODE_CLEAR').count()
    assert cleared_events == 7


def test_sweep_audit_rows_carry_the_sweep_change_type_and_source(full_db):
    serial_line(full_db, 'AUD1', location='DEST')
    leave_full(full_db)
    sweep(full_db)
    rows = full_db.query(InventoryTransactionLog).filter_by(change_type='SERIAL_MODE_CLEAR').all()
    assert rows and {r.change_source for r in rows} == {serial_mode_sweep.CHANGE_SOURCE}
    # The merge that follows is attributed to the sweep as well, and nothing else is mislabelled.
    other = full_db.query(InventoryTransactionLog).filter(
        InventoryTransactionLog.change_source == serial_mode_sweep.CHANGE_SOURCE,
        InventoryTransactionLog.change_type != 'SERIAL_MODE_CLEAR').all()
    assert all(r.change_type for r in other)
