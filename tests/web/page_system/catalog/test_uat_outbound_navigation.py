"""Read-only catalog query regressions using an isolated in-memory database."""
import json
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4] / 'Web/page_system/catalog/pages'


def config(path):
    return json.loads((ROOT / path).read_text())


@pytest.fixture
def allocation_db():
    connection = sqlite3.connect(':memory:')
    connection.execute("ATTACH DATABASE ':memory:' AS engine")
    connection.executescript('''
    CREATE TABLE engine.allocation_templates (id INTEGER, code TEXT);
    CREATE TABLE engine.allocation_search_rules (id INTEGER, code TEXT, description TEXT, is_active BOOLEAN);
    CREATE TABLE engine.allocation_template_sequences (
        id INTEGER, allocation_template_id INTEGER, sequence INTEGER, step_name TEXT,
        allocation_search_rule_id INTEGER, must_fully_allocate BOOLEAN, progression_mode TEXT);
    INSERT INTO engine.allocation_templates VALUES (1, 'FIRST'), (2, 'SECOND');
    INSERT INTO engine.allocation_search_rules VALUES (10, 'FIFO', 'Oldest stock', 1), (11, 'BACKUP', 'Fallback', 0);
    INSERT INTO engine.allocation_template_sequences VALUES
        (12, 1, 2, 'Fallback', 11, 0, 'CONTINUE_IF_NO_MATCH'),
        (11, 1, 1, NULL, 10, 1, 'STOP_ON_MATCH'),
        (21, 2, 1, 'Other template', 10, 0, 'CONTINUE_IF_REMAINING');
    ''')
    yield connection
    connection.close()


@pytest.mark.parametrize('template_id,expected_ids', [
    ('1', [11, 12]), ('2', [21]), ('%', [11, 12, 21]),
    ('999', []), ('', []), ("1' OR 1=1 --", []), ('1%', []),
])
def test_rule_drilldown_is_scoped_and_ordered(allocation_db, template_id, expected_ids):
    query = config('allocation/allocation_template_rules.json')['elements']['table']['sql']
    rows = allocation_db.execute(query, {'Template_ID': template_id}).fetchall()
    assert [row[0] for row in rows] == expected_ids
    if template_id == '1':
        assert rows[0][4:] == ('Step 1', 'FIFO', 'Oldest stock', 1, 1, 'STOP_ON_MATCH')
        assert rows[1][7] == 0  # Inactive search rules stay visible for diagnosis.


def test_template_to_rules_link_matches_target_parameter():
    source = config('allocation/allocation_templates.json')['elements']['table']['columns']['id']['link']
    target = config('allocation/allocation_template_rules.json')
    assert source['link_page'] == 'allocation_template_rules'
    assert set(source['parameters']) <= set(target['parameters'])
    assert source['parameters']['Template_ID']['value'] == 'id'
