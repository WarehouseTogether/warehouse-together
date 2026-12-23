"""Release/cancellation safeguards without touching the installed warehouse database."""
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from Web.engine.tasks.service import assert_task_wave_released


@pytest.mark.parametrize('released,cancelled,status,expected', [
    (False, False, 'IN_PROGRESS', 'Wave must be released'),
    (True, True, 'RELEASED', 'cancelled wave'),
    (True, False, 'PLANNED', 'Wave must be released'),
    (True, False, 'RELEASED', None),
])
def test_linked_wave_requires_current_release_and_non_cancelled_state(monkeypatch, released, cancelled, status, expected):
    monkeypatch.setattr('Web.engine.orders.holds.held_only_task_ids', lambda *_, **__: set())
    now = datetime.now(timezone.utc)
    wave = SimpleNamespace(id=123, released_at=now if released else None, cancelled_at=now if cancelled else None)
    session = MagicMock()
    query = session.query.return_value
    for method in ('outerjoin', 'join', 'filter', 'distinct'):
        getattr(query, method).return_value = query
    query.first.side_effect = [wave, None]
    header = SimpleNamespace(id=2455, wave_id=123, task_type='PICK', status=status, reference='UAT65-PLANNED')
    if expected:
        with pytest.raises(ValueError, match=expected):
            assert_task_wave_released(session, header)
    else:
        assert_task_wave_released(session, header)
    session.commit.assert_not_called()
    assert header.status == status


def test_unrelated_unreleased_wave_does_not_block_own_released_work():
    from Web.models import Waves, TaskDetail
    own_wave = SimpleNamespace(id=123, released_at=datetime.now(timezone.utc), cancelled_at=None)
    wave_query, details_query = MagicMock(), MagicMock()
    wave_query.filter.return_value = wave_query
    wave_query.first.return_value = own_wave
    details_query.outerjoin.return_value = details_query
    details_query.filter.return_value = details_query
    details_query.first.return_value = None
    session = MagicMock()
    session.query.side_effect = lambda entity: wave_query if entity is Waves else details_query
    assert_task_wave_released(session, SimpleNamespace(id=1, wave_id=123, task_type='PICK', status='RELEASED'))
    assert session.query.call_args_list[0].args == (Waves,)
    session.commit.assert_not_called()
