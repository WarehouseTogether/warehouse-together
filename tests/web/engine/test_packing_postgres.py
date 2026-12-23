# ruff: noqa: F401, F811 -- imported pytest fixtures
"""Atomic close/recovery against a disposable PostgreSQL stock schema."""

import os
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func

from Web.engine import packing
from Web.models import Allocations, Containers, Inventory
from tests.web.engine.test_stock_regressions_postgres import queue_row, stock_db


def reserve(session, quantity):
    row = session.query(Inventory).filter_by(container_id="TOTE").one()
    alloc = Allocations(inventory_id=row.id, orderline_id="OL", quantity=quantity, status="ALLOCATED",
                        allocation_queue_id=queue_row(session, "OL", row.product_id, row.owner_id))
    session.add(alloc)
    session.commit()
    return alloc.id


pytestmark = pytest.mark.skipif(os.environ.get('STOCK_POSTGRES_TESTS') != '1', reason='isolated PostgreSQL tests')


def payload(*moves):
    return dict(
        source_container_id='TOTE',
        destination_id='DEST',
        moves=[dict(allocation_id=id, quantity=qty) for id, qty in moves],
        weight=1.25,
        weight_uom='kg',
    )


def test_close_and_lost_response_retry_preserve_one_carton(stock_db):
    allocation = reserve(stock_db, 10)
    request = payload((allocation, 4))
    carton = packing.close_carton('CARTON', None, request)
    assert carton.packed_from_container_id == 'TOTE'
    assert carton.packing_close['request']['weight'] == 1.25
    stock_db.remove()  # A different request/process only has the same ID/payload.
    again = packing.close_carton('CARTON', None, request)
    assert again.id == 'CARTON'
    assert stock_db.query(Inventory).filter_by(container_id='CARTON').one().quantity == 4
    assert stock_db.query(Inventory).filter_by(container_id='TOTE').one().quantity == 6
    assert stock_db.query(Allocations).count() == 2


def test_failure_on_second_move_rolls_back_carton_and_first_move(stock_db):
    first = reserve(stock_db, 4)
    second = reserve(stock_db, 6)
    request = payload((first, 4), (second, 7))
    with pytest.raises(ValueError, match='more than'):
        packing.close_carton('CARTON', None, request)
    assert stock_db.get(Containers, 'CARTON') is None
    assert stock_db.query(Inventory).one().quantity == 10
    assert stock_db.query(Inventory).one().container_id == 'TOTE'
    assert stock_db.query(Allocations).count() == 2


def test_changed_request_cannot_reuse_carton_id(stock_db):
    allocation = reserve(stock_db, 10)
    packing.close_carton('CARTON', None, payload((allocation, 4)))
    with pytest.raises(packing.CartonCloseConflict, match='different contents'):
        packing.close_carton('CARTON', None, payload((allocation, 5)))
    assert stock_db.query(func.sum(Inventory.quantity)).scalar() == 10


def test_other_workstation_cannot_pack_stock_already_closed(stock_db):
    allocation = reserve(stock_db, 10)
    request = payload((allocation, 10))
    packing.close_carton('FIRST', None, request)
    with pytest.raises(packing.CartonCloseConflict, match='left this tote'):
        packing.close_carton('SECOND', None, request)
    assert stock_db.get(Containers, 'SECOND') is None


def test_concurrent_same_close_moves_stock_once(stock_db):
    allocation = reserve(stock_db, 10)
    request = payload((allocation, 4))
    stock_db.remove()

    def close():
        try:
            return packing.close_carton('CARTON', None, request).id
        finally:
            stock_db.remove()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: close(), range(2)))
    assert results == ['CARTON', 'CARTON']
    assert stock_db.query(Inventory).filter_by(container_id='CARTON').one().quantity == 4
    assert stock_db.query(Inventory).filter_by(container_id='TOTE').one().quantity == 6


def test_regular_existing_container_is_not_a_close_retry(stock_db):
    allocation = reserve(stock_db, 10)
    stock_db.add(Containers(id='EXISTING'))
    stock_db.commit()
    with pytest.raises(packing.CartonCloseConflict):
        packing.close_carton('EXISTING', None, payload((allocation, 10)))
    assert stock_db.query(Inventory).one().container_id == 'TOTE'


def test_migration_preserves_existing_containers_and_recovery_history(stock_db, monkeypatch):
    import importlib
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import text

    migration = importlib.import_module('Web.alembic.versions.20260927_120001_atomic_carton_close')
    bind = stock_db.get_bind()
    stock_db.remove()
    with bind.begin() as connection:
        connection.execute(
            text('ALTER TABLE wms.containers DROP COLUMN packed_from_container_id, DROP COLUMN packing_close')
        )
        monkeypatch.setattr(migration, 'op', Operations(MigrationContext.configure(connection)))
        migration.upgrade()
        assert connection.execute(text("SELECT count(*) FROM wms.containers WHERE id='TOTE'")).scalar() == 1
        migration.downgrade()
        migration.upgrade()
    allocation = reserve(stock_db, 10)
    packing.close_carton('CARTON', None, payload((allocation, 4)))
    stock_db.remove()
    with bind.begin() as connection:
        monkeypatch.setattr(migration, 'op', Operations(MigrationContext.configure(connection)))
        with pytest.raises(RuntimeError, match='recovery history'):
            migration.downgrade()
