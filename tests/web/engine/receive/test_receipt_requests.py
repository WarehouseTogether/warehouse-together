import os
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import pytest
from sqlalchemy import Column, Integer, MetaData, Table, create_engine, func, select, text
from sqlalchemy.orm import Session

from Web.engine.receiving.requests import ReceiptRequestConflict, record_receipt_request
from Web.models import ReceiptRequests


@pytest.fixture
def storage():
    url = os.getenv("WT_RECEIPT_TEST_DATABASE_URL", "sqlite://")
    engine = create_engine(url)
    schema = f"receipt_test_{uuid4().hex}" if engine.dialect.name == "postgresql" else None
    if schema:
        with engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = engine.execution_options(schema_translate_map={"wms": schema})
    stock = Table("stock_effect", MetaData(), Column("quantity", Integer), schema=schema)
    ReceiptRequests.__table__.create(engine)
    stock.create(engine)
    try:
        yield engine, stock
    finally:
        if schema:
            with engine.begin() as connection:
                connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        engine.dispose()


def test_replays_original_result_and_rejects_changed_payload(storage):
    engine, stock = storage
    with Session(engine) as session:

        def receive():
            session.execute(stock.insert().values(quantity=2))
            return {"data": [{"id": "original-receipt"}]}

        original = record_receipt_request(session, "user:1", "request-1", {"quantity": 2}, receive)
        replay = record_receipt_request(session, "user:1", "request-1", {"quantity": 2}, receive)
        assert original == replay
        with pytest.raises(ReceiptRequestConflict):
            record_receipt_request(session, "user:1", "request-1", {"quantity": 3}, receive)
        assert session.scalar(select(func.sum(stock.c.quantity))) == 2
        record_receipt_request(session, "user:1", "request-2", {"quantity": 2}, receive)
        record_receipt_request(session, "user:2", "request-1", {"quantity": 2}, receive)
        assert session.scalar(select(func.sum(stock.c.quantity))) == 6


def test_failure_rolls_back_stock_and_allows_retry(storage):
    engine, stock = storage
    with Session(engine) as session:

        def fail():
            session.execute(stock.insert().values(quantity=2))
            raise ValueError("Receipt validation failed")

        with pytest.raises(ValueError):
            record_receipt_request(session, "user:1", "request-1", {}, fail)
        assert session.scalar(select(func.count()).select_from(stock)) == 0
        assert session.query(ReceiptRequests).count() == 0
        assert record_receipt_request(session, "user:1", "request-1", {}, lambda: {"data": []}) == {"data": []}


def test_concurrent_receipt_retries_create_one_stock_effect(storage):
    engine, stock = storage
    if engine.dialect.name != "postgresql":
        pytest.skip("Set WT_RECEIPT_TEST_DATABASE_URL to verify PostgreSQL concurrency")
    first_started, release_first, second_started = Event(), Event(), Event()

    def submit(first):
        with Session(engine) as session:
            if not first:
                second_started.set()

            def receive():
                session.execute(stock.insert().values(quantity=2))
                if first:
                    first_started.set()
                    assert release_first.wait(10)
                return {"data": [{"id": "one-receipt"}]}

            return record_receipt_request(session, "user:1", "same-key", {}, receive)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(submit, True)
        assert first_started.wait(10)
        second = pool.submit(submit, False)
        assert second_started.wait(10)
        release_first.set()
        assert first.result(timeout=10) == second.result(timeout=10)
    with Session(engine) as session:
        assert session.scalar(select(func.sum(stock.c.quantity))) == 2
