import pytest

from Scheduler.tasks.allocation_queue_manager_task import allocation_queue_manager


class Config:
    def __init__(self, **values):
        self.values = values

    def get(self, name, default=None, **_kwargs):
        return self.values.get(name, default)


def test_manager_without_routing_filters_does_not_queue_work():
    result = allocation_queue_manager(Config(wave_statuses_to_queue=""))
    assert result == {"success": True, "newly_queued": 0}


def test_manager_requires_allocation_template_before_querying_demand():
    with pytest.raises(ValueError, match="allocation_template_id must be a positive integer"):
        allocation_queue_manager(Config())
