from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from Web.engine.counts import service


def stock(receipt, quantity, owner='O', container=None):
    return SimpleNamespace(product_id='P', owner_id=owner, container_id=container,
                           receipt_id=receipt, quantity=quantity, lot_id=None, expiry_date=None)


def expected(rows, tracked):
    session = MagicMock()
    session.query.return_value.filter.return_value.with_for_update.return_value.populate_existing.return_value.all.return_value = rows
    with patch.object(service, 'db', SimpleNamespace(session=session)):
        return service._build_expected_quantity_by_key('L', {'P': tracked})


def test_untracked_receipts_compare_as_one_physical_count():
    quantities = expected([stock('R1', 2), stock('R2', 3)], False)
    submitted, order = service._normalize_submitted_lines(
        location_id='L', lines=[{'product_id': 'P', 'owner_id': 'O', 'counted_quantity': 5}],
        receipt_tracking={'P': False})
    rows = service._build_result_rows(
        location_id='L', submission_id='s', task_header_id=None, counted_by_user_id=1,
        counted_at=datetime.now(timezone.utc), submitted_lines_by_key=submitted,
        ordered_submitted_keys=order, expected_quantity_by_key=quantities)
    assert len(rows) == 1
    assert (rows[0]['expected_quantity'], rows[0]['counted_quantity'], rows[0]['variance_quantity']) == (5, 5, 0)


def test_tracked_receipts_and_owner_container_boundaries_stay_distinct():
    assert len(expected([stock('R1', 2), stock('R2', 3)], True)) == 2
    assert len(expected([stock('R1', 2), stock('R2', 3, owner='OTHER'), stock('R3', 1, container='C')], False)) == 3


def test_explicit_untracked_receipt_lines_aggregate_without_losing_units():
    submitted, order = service._normalize_submitted_lines(location_id='L', receipt_tracking={'P': False}, lines=[
        {'product_id': 'P', 'owner_id': 'O', 'receipt_id': 'R1', 'counted_quantity': 2},
        {'product_id': 'P', 'owner_id': 'O', 'receipt_id': 'R2', 'counted_quantity': 3},
    ])
    assert len(order) == 1
    assert submitted[order[0]]['counted_quantity'] == 5
    assert submitted[order[0]]['receipt_id'] is None


@pytest.mark.parametrize('tracked,mode', [(False, 'FIFO'), (True, 'STRICT')])
@pytest.mark.parametrize('counted', [3, 7])
def test_committing_variance_uses_existing_layer_reconciliation(tracked, mode, counted):
    session = MagicMock()
    session.query.return_value.filter.return_value.with_for_update.return_value.scalar.return_value = 'L'
    receipt = 'R1' if tracked else None
    key = service._count_key(location_id='L', product_id='P', owner_id='O', container_id=None,
                             receipt_id=receipt, lot_code=None, expiry_date=None)
    with patch.object(service, 'db', SimpleNamespace(session=session)), \
         patch.object(service, '_receipt_tracking_for_count', return_value={'P': tracked}), \
         patch.object(service, '_build_expected_quantity_by_key', return_value={key: 5}), \
         patch.object(service, '_persist_count_results', side_effect=lambda rows: rows), \
         patch.object(service, 'adjust_inventory') as adjust:
        result = service.submit_location_count(location_id='L', counted_by_user_id=1, count_mode='COUNT',
            reason_code='COUNT', create_task_if_missing=False,
            lines=[{'product_id': 'P', 'owner_id': 'O', 'receipt_id': receipt, 'counted_quantity': counted}])
    assert result['summary']['posted_lines'] == 1
    assert adjust.call_args.kwargs['quantity_change'] == counted - 5
    assert adjust.call_args.kwargs['selection_mode'] == mode
    assert adjust.call_args.kwargs['reconciliation_mode'] == 'SUSPEND'
    assert adjust.call_args.kwargs['auto_commit'] is False
