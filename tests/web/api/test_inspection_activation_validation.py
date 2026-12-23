"""Exercise activation's real validator through the authenticated API path."""
from types import SimpleNamespace
from unittest.mock import patch

from flask import g

from tests.web.api.test_inspections_api import client
from Web.database import db
from Web.engine.inspection.definition import evaluate
import pytest


def conflicting_steps():
    return [
        {'step_code': key, 'step_type': 'ACTION', 'label': key,
         'configuration': {'action': 'SET_OUTCOME', 'outcome': key.upper()}}
        for key in ('pass', 'fail')
    ]


def test_activation_rejects_conflict_before_database_mutation(client):
    def authenticate():
        g.audit_actor = {'user_id': 1, 'username': 'configurator'}
    user = SimpleNamespace(active=True, roles=[SimpleNamespace(name='configurator')])
    with (
        patch('Web.api.auth_utils.validate_session_or_api_key', side_effect=authenticate),
        patch.object(db.session, 'get', return_value=user),
        patch.object(db.session, 'query') as queries,
    ):
        response = client.post('/api/inspections/profiles', json={
            'id': 'CONFLICT', 'name': 'Conflict', 'active': True, 'steps': conflicting_steps(),
        })
    assert response.status_code == 400
    assert 'unconditional outcome' in response.json['message']
    queries.assert_not_called()


def test_old_saved_snapshot_still_rejects_multiple_outcomes_at_execution():
    # Saved snapshots may predate the activation validator; keep the runtime guard.
    with pytest.raises(ValueError, match='More than one outcome'):
        evaluate(conflicting_steps(), {'pass': {}, 'fail': {}})
