import json
from pathlib import Path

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


def test_manager_rejects_a_negative_template_before_querying_demand():
    with pytest.raises(ValueError, match="allocation_template_id must be 0 or a positive integer"):
        allocation_queue_manager(Config(allocation_template_id=-1))


def test_installed_manager_does_not_name_a_template():
    # Template IDs differ between installs; ID 1 is the replenishment template on a new one.
    manifest = Path(__file__).resolve().parents[2] / "deployment/engine_setup/manifest.json"
    jobs = {job["id"]: job for job in json.loads(manifest.read_text())["scheduled_jobs"]}
    assert jobs["Allocation Queue Manager"]["settings"]["allocation_template_id"]["value"] == 0
