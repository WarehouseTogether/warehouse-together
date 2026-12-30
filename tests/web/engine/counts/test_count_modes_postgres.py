"""Count checks and real counts stay apart: dispatched separately, and only a real count changes stock."""

import os

import pytest
from flask import Flask
from flask_smorest import Api
from sqlalchemy import func

from Web.api import auth_utils, tasks
from Web.engine.counts import service as counts
from Web.engine.inventory import service as inventory
from Web.models import (
    GlobalSettings,
    Inventory,
    Locations,
    LocationTypes,
    ReasonCode,
    ReasonCodeType,
    ReasonCodeTypeLink,
    TaskDetail,
    TaskHeader,
)
from tests.web.engine.test_stock_controls_postgres import controls_db
from tests.web.engine.test_stock_regressions_postgres import stock_db

pytestmark = pytest.mark.skipif(
    os.environ.get("STOCK_POSTGRES_TESTS") != "1", reason="requires isolated PostgreSQL schemas"
)


@pytest.fixture
def next_count(controls_db, monkeypatch):
    """The request the Location Count script makes for its next task."""
    monkeypatch.setattr(auth_utils, "validate_session_or_api_key", lambda: True)
    app = Flask(__name__)
    app.config.update(TESTING=True, API_TITLE="Counts", API_VERSION="1", OPENAPI_VERSION="3.0.2")
    Api(app).register_blueprint(tasks.blp)

    def fetch(subtype):
        response = app.test_client().get(
            "/api/tasks/next",
            query_string={
                "unit": "detail",
                "prefer": "in_progress",
                "filter[task_type]": "COUNT",
                "filter[task_subtype]": subtype,
                "filter[user_id]": "1",
            },
        )
        if response.status_code == 404:
            return None
        assert response.status_code == 200, response.get_json()
        return response.get_json()["data"]["task_header"]["id"]

    return fetch


def test_wrong_check_raises_a_real_count_and_only_that_posts(controls_db, next_count):
    session = controls_db
    session.add_all(
        [
            LocationTypes(id="SUSPENSE", allow_negative_inventory=True),
            Locations(id="SUSPENSE", location_type_id="SUSPENSE"),
            GlobalSettings(key=inventory.INVENTORY_ADJUSTMENT_SUSPENSE_SETTING_KEY, value="SUSPENSE"),
            ReasonCode(code="COUNT", description="Count"),
            ReasonCodeType(code="ADJUSTMENT_NEGATIVE", description="Negative"),
            ReasonCodeTypeLink(reason_code="COUNT", type_code="ADJUSTMENT_NEGATIVE"),
            Inventory(product_id="OTHER", owner_id="OWNER", quantity=5, location_id="DEST"),
        ]
    )
    check = TaskHeader(task_type="COUNT", task_subtype="COUNT_CHECK", status="RELEASED", priority=50)
    session.add(check)
    session.flush()
    session.add(TaskDetail(task_header_id=check.id, sequence=1, status="RELEASED", from_location_id="DEST"))
    session.commit()
    check_id = check.id

    def stock(location):
        return session.query(func.sum(Inventory.quantity)).filter(Inventory.location_id == location).scalar() or 0

    def submit(task_id, mode):
        return counts.submit_location_count(
            location_id="DEST",
            lines=[{"product_id": "OTHER", "owner_id": "OWNER", "counted_quantity": 3}],
            counted_by_user_id=1,
            task_header_id=task_id,
            count_mode=mode,
            reason_code="COUNT",
        )

    assert next_count("COUNT") is None
    assert next_count("COUNT_CHECK") == check_id

    checked = submit(check_id, "COUNT_CHECK")
    assert checked["posted"] is False
    assert (stock("DEST"), stock("SUSPENSE")) == (5, 0)

    real_id = checked["follow_up_count_task_header_id"]
    assert next_count("COUNT_CHECK") is None
    assert next_count("COUNT") == real_id

    with pytest.raises(counts.CountSubmissionConflictError):
        submit(real_id, "COUNT_CHECK")
    session.rollback()

    counted = submit(real_id, "COUNT")
    assert counted["posted"] is True
    assert (stock("DEST"), stock("SUSPENSE")) == (3, 2)
    assert next_count("COUNT") is None
