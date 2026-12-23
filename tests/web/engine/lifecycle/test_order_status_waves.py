"""Wave rules depend on assignments and refresh even when order labels do not."""

from copy import deepcopy
from unittest.mock import patch

import pytest

from Web.engine.lifecycle import config, service


def test_wave_rules_use_assignment_signals_without_order_status_groups():
    cleaned = config.validate_lifecycle_config(deepcopy(config.DEFAULT_LIFECYCLE_CONFIG))
    assert 'order_status_groups' not in cleaned['wave']
    assert all(
        not name.startswith(('any_orders_', 'all_orders_'))
        for rule in cleaned['wave']['rules']
        for name in rule['when']
    )
    assert any('all_assignments_finished' in rule['when'] for rule in cleaned['wave']['rules'])


def test_obsolete_whole_order_wave_rules_are_rejected():
    payload = deepcopy(config.DEFAULT_LIFECYCLE_CONFIG)
    payload['wave']['rules'].append(dict(status='COMPLETE', when={'all_orders_complete': True}))
    with pytest.raises(config.LifecycleConfigError, match='unknown signal'):
        config.validate_lifecycle_config(payload)


def test_unshipped_sibling_does_not_prevent_wave_completion():
    signals = dict(
        has_orders=True,
        released=True,
        all_orderlines_shipped=True,
        any_orderline_shipped=True,
        all_pick_tasks_terminal=True,
        all_assignments_finished=True,
    )
    assert (
        service._resolve_status_from_rules(config.DEFAULT_LIFECYCLE_CONFIG['wave']['rules'], signals, None)
        == 'COMPLETE'
    )
    signals['any_fulfilment_shortfall'] = True
    assert (
        service._resolve_status_from_rules(config.DEFAULT_LIFECYCLE_CONFIG['wave']['rules'], signals, None)
        == 'COMPLETE_WITH_SHORTS'
    )


def test_unchanged_order_still_refreshes_its_active_wave_quantities():
    with (
        patch.object(service, '_refresh_order_status', return_value=('PICKING', False)),
        patch.object(service, '_waves_for_orders', return_value=[2, 1]),
        patch.object(service, 'recompute_wave_status') as refresh,
    ):
        assert service.recompute_order_status('O1', config=config.DEFAULT_LIFECYCLE_CONFIG) == 'PICKING'
    assert [call.args[0] for call in refresh.call_args_list] == [1, 2]
