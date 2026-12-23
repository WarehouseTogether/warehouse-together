"""Lost-response count retry reconciles the current snapshot in disposable storage."""
import os
import pytest
from sqlalchemy import func
from Web.engine.counts import service as counts
from Web.engine.inventory import service as inventory
from Web.models import CountResult, GlobalSettings, Inventory, Locations, LocationTypes, ReasonCode, ReasonCodeType, ReasonCodeTypeLink, TaskHeader
from tests.web.engine.test_stock_controls_postgres import controls_db
from tests.web.engine.test_stock_regressions_postgres import stock_db

pytestmark = pytest.mark.skipif(os.environ.get('STOCK_POSTGRES_TESTS') != '1', reason='requires isolated PostgreSQL schemas')


def test_lost_response_ad_hoc_retry_keeps_one_net_physical_correction(controls_db):
    session = controls_db
    session.add_all([LocationTypes(id='SUSPENSE', allow_negative_inventory=True),
                     Locations(id='SUSPENSE', location_type_id='SUSPENSE'),
                     GlobalSettings(key=inventory.INVENTORY_ADJUSTMENT_SUSPENSE_SETTING_KEY, value='SUSPENSE'),
                     ReasonCode(code='COUNT', description='Count'),
                     ReasonCodeType(code='ADJUSTMENT_POSITIVE', description='Positive'),
                     ReasonCodeTypeLink(reason_code='COUNT', type_code='ADJUSTMENT_POSITIVE')])
    session.commit()
    payload = dict(location_id='DEST', lines=[{'product_id': 'OTHER', 'owner_id': 'OWNER', 'counted_quantity': 5}], counted_by_user_id=1, count_mode='COUNT', reason_code='COUNT')
    counts.submit_location_count(**payload)  # Server commits; client does not receive this response.
    counts.submit_location_count(**payload)  # Client repeats the same ad hoc observation.
    rows = session.query(CountResult).order_by(CountResult.id).all()
    assert [row.expected_quantity for row in rows] == [0, 5]
    assert [row.variance_quantity for row in rows] == [5, 0]
    assert session.query(func.sum(Inventory.quantity)).filter(Inventory.location_id == 'DEST').scalar() == 5
    assert session.query(func.sum(Inventory.quantity)).filter(Inventory.location_id == 'SUSPENSE').scalar() == -5
    # These are two observations, not request-key deduplication; both remain auditable.
    assert len({row.submission_id for row in rows}) == 2
    assert session.query(TaskHeader).count() == 2
