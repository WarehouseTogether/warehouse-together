from flask import Flask
from flask_smorest import Api
import pytest

from Web.api.app_setup import _API_BLUEPRINTS
from Web.api.surface import SURFACE_TAGS, partition_spec, classify_operation
from Web.integrations.api_keys import _key_policy


def test_every_blueprint_has_one_explicit_interface():
    for blueprint in _API_BLUEPRINTS:
        assert sum(blueprint.name in group for group in SURFACE_TAGS.values()) == 1, blueprint.name
    with pytest.raises(ValueError, match="no interface classification"):
        classify_operation('/api/accidental-public-route', ['unknown'])


def test_versioned_event_fields_exist_in_the_source_models():
    from importlib import import_module
    from Web.database import db
    migration = import_module('Web.alembic.versions.20261004_130001_integration_contracts')
    for table, (_resource, fields) in migration.EVENT_TABLES.items():
        assert set(fields.split(',')) <= set(db.metadata.tables[f'wms.{table}'].c.keys()), table


def test_public_and_engine_schemas_are_complete_disjoint_partitions():
    app = Flask(__name__)
    app.config.update(API_TITLE='Contracts', API_VERSION='v1', OPENAPI_VERSION='3.0.2')
    api = Api(app)
    for blueprint in _API_BLUEPRINTS:
        api.register_blueprint(blueprint)
    raw = api.spec.to_dict()
    public = partition_spec(raw, public=True)
    engine = partition_spec(raw, public=False)
    operations = lambda spec: {(path, method) for path, methods in spec['paths'].items()
                               for method in methods if method in {'get', 'post', 'patch', 'put', 'delete'}}
    assert operations(public).isdisjoint(operations(engine))
    assert operations(public) | operations(engine) == operations(raw)
    assert '/api/engine/lookup-sources' not in public['paths']
    assert '/api/engine/lookup-sources' in engine['paths']
    assert '/api/engine/allocation-templates' in engine['paths']
    assert '/api/engine/search-sources' in engine['paths']
    assert '/api/search' in engine['paths']
    assert '/api/inspections/configuration' in engine['paths']
    assert '/api/move/merge-inventory' in engine['paths']
    assert not any(op.get('deprecated') for methods in public['paths'].values() for op in methods.values() if isinstance(op, dict))
    # Partitioning must not mutate the underlying registry for later exports.
    assert 'x-interface' not in raw['paths']['/api/orders']['get']


@pytest.mark.parametrize('payload', [
    {'scopes': ['orders:superpower']}, {'scopes': [False]}, {'client_ids': '   , ' , 'owner_ids': [2]},
    {'scopes': ['x'] * 101}, {'expires_at': '2020-01-01T00:00:00Z'}, {'expires_at': '2099-01-01'},
])
def test_key_policy_rejects_invalid_scope_or_expiry(payload):
    with pytest.raises(ValueError):
        _key_policy(payload)


def test_key_policy_distinguishes_legacy_unrestricted_and_no_capabilities():
    assert _key_policy({})['scopes'] is None
    assert _key_policy({'scopes': []})['scopes'] == []
    result = _key_policy({'scopes': 'orders:read, inventory:read, orders:read',
                          'client_ids': ['C'], 'expires_at': '2099-01-01T00:00:00Z'})
    assert result['scopes'] == ['orders:read', 'inventory:read']
    assert result['expires_at'].tzinfo is not None
