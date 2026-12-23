"""Independent regressions for bounded scheduler discovery of quantity work."""
import os

import pytest

from Scheduler.tasks.allocation_queue_manager_task import allocation_queue_manager
from Web.models import AllocationQueue, AllocationTemplates, QueueStatus, WaveOrderlines, Waves
from tests.web.engine.allocation.test_allocation_postgres import allocation_db, add_order


pytestmark = pytest.mark.skipif(
    os.environ.get("ALLOCATION_POSTGRES_TESTS") != "1", reason="requires isolated PostgreSQL schema"
)


class Config:
    def __init__(self, wave_owned):
        self.wave_owned = wave_owned

    def get(self, key, default=None, **_kwargs):
        return {
            "batch_size": 1,
            "wave_statuses_to_queue": "CREATED" if self.wave_owned else "",
            "order_statuses_to_queue": "" if self.wave_owned else "NEW",
            "allocation_template_id": 1,
        }.get(key, default)


@pytest.mark.parametrize("wave_owned", [False, True])
@pytest.mark.parametrize("status", [QueueStatus.UNPROCESSED, QueueStatus.PROCESSING, QueueStatus.FAILED])
def test_full_batch_of_existing_requests_does_not_starve_new_work(allocation_db, wave_owned, status):
    session = allocation_db
    session.add(AllocationTemplates(id=1, code="TEST", description="Test", is_active=True))
    for index in (1, 2):
        _, line, _ = add_order(session, f"ORDER-{index}", queue=False)
        if wave_owned:
            session.add_all([
                Waves(id=index, name=f"Wave {index}", wave_strategy_id="TEST", status="CREATED"),
                WaveOrderlines(id=index, wave_id=index, orderline_id=line.id, quantity=10),
            ])
    session.add(AllocationQueue(
        orderline_id="ORDER-1-LINE", wave_assignment_id=1 if wave_owned else None,
        product_id="SKU", owner_id="OWNER", requested_quantity=10, allocation_type="PICK", status=status,
    ))
    session.commit()

    result = allocation_queue_manager(Config(wave_owned))

    assert result["newly_queued"] == 1
    entries = session.query(AllocationQueue).order_by(AllocationQueue.orderline_id).all()
    assert [entry.orderline_id for entry in entries] == ["ORDER-1-LINE", "ORDER-2-LINE"]
    assert entries[0].status == status
    assert entries[1].wave_assignment_id == (2 if wave_owned else None)


@pytest.mark.parametrize("wave_owned", [False, True])
def test_manager_allocates_what_it_queues_in_the_same_run(allocation_db, wave_owned):
    from sqlalchemy.schema import CreateTable
    from Web.models import AllocationSearchRules, AllocationTemplateSequences

    session = allocation_db
    with session.get_bind().begin() as connection:
        for model in (AllocationSearchRules, AllocationTemplateSequences):
            connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))
    session.add(AllocationTemplates(id=1, code="TEST", description="Test", is_active=True))
    _, line, _ = add_order(session, "ORDER-NOW", queue=False)
    if wave_owned:
        session.add_all([
            Waves(id=9, name="Wave 9", wave_strategy_id="TEST", status="CREATED"),
            WaveOrderlines(id=9, wave_id=9, orderline_id=line.id, quantity=10),
        ])
    session.commit()

    result = allocation_queue_manager(Config(wave_owned))

    # No wait for the processor: the line is allocated before the job returns.
    assert (result["newly_queued"], result["allocated_now"]) == (1, 1)
    session.expire_all()
    entry = session.query(AllocationQueue).filter_by(orderline_id=line.id).one()
    assert entry.status == QueueStatus.COMPLETED
    assert entry.allocation_template_id == 1
