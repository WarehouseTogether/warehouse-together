"""POST /api/waves creates an empty wave from a profile, as the Create Wave form does."""
from unittest.mock import Mock

import pytest
from flask import Flask
from sqlalchemy import event

from Web.api import waves
from Web.database import db
from Web.engine.waves.commands import WaveOperationError, create_wave
from Web.models import Waves, WaveProfiles, WaveStrategies
from tests.web.api.test_operational_authorization import operational_app, submit  # noqa: F401


def test_wave_operator_can_create_a_wave(operational_app, monkeypatch):  # noqa: F811
    mutate = Mock(return_value={'success': True, 'wave_id': 7})
    monkeypatch.setattr(waves, '_command_response', mutate)
    monkeypatch.setattr(waves, '_check_wave_operation', Mock())  # wave page grants are covered elsewhere
    response = submit(operational_app, '/api/waves', {'name': 'W1', 'wave_profile_id': 'multi'}, 'admin')
    assert response.status_code == 200, response.json
    mutate.assert_called_once_with(waves.create_wave, 'W1', 'multi', priority=0, auto_allocate=None,
                                   auto_cluster=None, auto_release=None)


@pytest.mark.parametrize('role', [None, 'viewer', 'picker'])
def test_non_wave_operators_cannot_create_waves(operational_app, monkeypatch, role):  # noqa: F811
    mutate = Mock()
    monkeypatch.setattr(waves, '_command_response', mutate)
    response = submit(operational_app, '/api/waves', {'name': 'W1', 'wave_profile_id': 'multi'}, role)
    assert response.status_code in (401, 403), response.json
    mutate.assert_not_called()


def test_wave_creation_payload_is_validated(operational_app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(waves, '_command_response', Mock())
    monkeypatch.setattr(waves, '_check_wave_operation', Mock())
    response = submit(operational_app, '/api/waves', {'name': '', 'wave_profile_id': 'multi'}, 'admin')
    assert response.status_code == 422


@pytest.fixture
def wave_db():
    app = Flask(__name__)
    app.config.update(SQLALCHEMY_DATABASE_URI='sqlite://', SQLALCHEMY_TRACK_MODIFICATIONS=False)
    db.init_app(app)
    with app.app_context():
        @event.listens_for(db.engine, 'connect')
        def sqlite_functions(connection, _record):
            connection.create_function('btrim', 1, lambda value: value.strip(), deterministic=True)
            connection.create_function('set_config', 3, lambda name, value, local: value)

        with db.engine.begin() as connection:
            connection.exec_driver_sql("ATTACH DATABASE ':memory:' AS wms")
            db.metadata.create_all(connection, tables=[
                WaveStrategies.__table__, WaveProfiles.__table__, Waves.__table__,
            ])
        db.session.add(WaveStrategies(id='MULTI', description='Multi'))
        db.session.add(WaveProfiles(id='multi', name='Multi', wave_strategy_id='MULTI', filter_sql='SELECT 1'))
        db.session.add(WaveProfiles(id='old', name='Old', wave_strategy_id='MULTI', active=False))
        db.session.commit()
        yield
        db.session.remove()
        db.engine.dispose()


def test_create_wave_rejects_duplicate_names_and_unknown_profiles(wave_db):
    # Creation itself is exercised against PostgreSQL by tests/performance/engine_stress_test.py.
    db.session.add(Waves(id=1, name='Morning', status='CREATED', wave_profile_id='multi', wave_strategy_id='MULTI'))
    db.session.commit()
    with pytest.raises(WaveOperationError) as duplicate:
        create_wave(' morning ', 'multi')
    assert duplicate.value.status_code == 409
    for profile in ('missing', 'old'):
        with pytest.raises(WaveOperationError) as missing:
            create_wave('Evening', profile)
        assert missing.value.status_code == 404
    with pytest.raises(WaveOperationError) as blank:
        create_wave('  ', 'multi')
    assert blank.value.status_code == 422
