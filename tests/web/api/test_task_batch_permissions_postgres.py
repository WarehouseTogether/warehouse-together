"""Batch task permission checks against persisted, isolated PostgreSQL stock."""
import os

import pytest
from sqlalchemy.schema import CreateTable

from Web import models as m
from tests.web.engine.tasks.test_task_execution_postgres import (
    task_db, client, seed_task, quantity,
)


pytestmark = pytest.mark.skipif(
    os.environ.get("TASK_POSTGRES_TESTS") != "1", reason="requires isolated PostgreSQL",
)


@pytest.fixture(autouse=True)
def process_permissions(task_db):
    # The task fixture uses a disposable schema. Include the empty assignment
    # tables to prove the picker has no additional custom-process permission.
    with task_db.get_bind().begin() as connection:
        for model in (m.HandsetProcesses, m.HandsetProcessInstalls, m.HandsetProcessInstallRoles):
            connection.execute(CreateTable(model.__table__, include_foreign_key_constraints=[]))


@pytest.mark.parametrize("restricted_type", ["REPLENISHMENT", "MOVE"])
@pytest.mark.parametrize("mixed", [False, True])
def test_picker_batch_cannot_execute_other_task_types(task_db, client, restricted_type, mixed):
    _, restricted_id = seed_task(task_db, task_type=restricted_type, user_id=None)
    detail_ids = [restricted_id]
    if mixed:
        _, pick_id = seed_task(task_db, user_id=None)
        detail_ids.insert(0, pick_id)

    # User 20 has picker only; user 19 in the shared fixture also replenishes.
    response = client.post(
        "/api/task-details/complete-batch", headers={"X-Handset-Token": "other-token"},
        json={"task_detail_ids": detail_ids, "user_id": 20, "actual_qty": 10},
    )
    assert response.status_code == 403, response.get_json()
    assert (quantity(task_db, "SOURCE"), quantity(task_db, "DEST")) == (10, 0)
    for detail_id in detail_ids:
        detail = task_db.get(m.TaskDetail, detail_id)
        assert detail.actual_quantity == 0
        assert detail.status == "RELEASED"
        assert detail.header.user_id is None


def test_picker_batch_can_complete_its_unassigned_pick(task_db, client):
    _, detail_id = seed_task(task_db, user_id=None)
    response = client.post(
        "/api/task-details/complete-batch", headers={"X-Handset-Token": "other-token"},
        json={"task_detail_ids": [detail_id], "user_id": 20, "actual_qty": 10},
    )
    assert response.status_code == 200, response.get_json()
    assert (quantity(task_db, "SOURCE"), quantity(task_db, "DEST")) == (0, 10)
    assert task_db.get(m.TaskDetail, detail_id).actual_quantity == 10


@pytest.mark.parametrize("completion", ["single", "batch"])
def test_operative_can_claim_and_complete_move_with_actual_stock_movement(task_db, client, completion):
    # The canonical role explicitly includes daily movement; this must not
    # broaden the legacy picker-only permissions exercised above.
    task_db.get(m.Role, 2).name = "operative"
    task_db.commit()
    header_id, detail_id = seed_task(task_db, task_type="MOVE", status="RELEASED", user_id=None)
    headers = {"X-Handset-Token": "other-token"}
    claimed = client.post(
        "/api/tasks/claim", headers=headers,
        json={"task_ids": [header_id], "user_id": 20, "set_status": "IN_PROGRESS"},
    )
    assert claimed.status_code == 200, claimed.get_json()
    assert task_db.get(m.TaskHeader, header_id).user_id == 20
    assert (quantity(task_db, "SOURCE"), quantity(task_db, "DEST")) == (10, 0)

    path = f"/api/task-details/{detail_id}/complete"
    payload = {"user_id": 20, "actual_qty": 10}
    if completion == "batch":
        path = "/api/task-details/complete-batch"
        payload["task_detail_ids"] = [detail_id]
    response = client.post(path, headers=headers, json=payload)
    assert response.status_code == 200, response.get_json()
    assert (quantity(task_db, "SOURCE"), quantity(task_db, "DEST")) == (0, 10)
    detail = task_db.get(m.TaskDetail, detail_id)
    assert (detail.actual_quantity, detail.status, detail.header.status) == (10, "COMPLETE", "COMPLETE")
