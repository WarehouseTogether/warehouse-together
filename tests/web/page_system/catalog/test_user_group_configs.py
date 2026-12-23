"""User groups show readable labels and use the existing protected create action."""
import json
import sqlite3
from pathlib import Path

from Web.page_system.config_validator import ConfigValidator
from Web.permissions import BUILTIN_ROLES

ROOT = Path(__file__).resolve().parents[4] / 'Web/page_system/catalog'


def config(name):
    return json.loads((ROOT / 'pages/users' / (name + '.json')).read_text())


def test_create_group_uses_admin_api_service_instead_of_bypassing_reserved_name_guards():
    page = config('frm_create_user_group')
    valid, errors = ConfigValidator.validate_config(page, page_type='Form')
    assert valid, errors
    field, button = page['form_structure']
    assert field['required']
    action = button['action']
    assert action['type'] == 'request'
    assert 'sql' not in action
    assert action['request']['method'] == 'POST'
    assert action['request']['url'] == '/api/roles'
    assert action['request']['json_mapping']['name'] == {'type': 'form_field', 'value': 'txt_group_name'}


def test_group_table_labels_are_friendly_while_membership_keys_remain_ids():
    page = config('user_groups')
    db = sqlite3.connect(':memory:')
    db.execute('CREATE TABLE role (id INTEGER, name TEXT, description TEXT)')
    db.execute('CREATE TABLE roles_users (role_id INTEGER, user_id INTEGER)')
    db.executemany('INSERT INTO role VALUES (?, ?, ?)', [(index, name, value['description']) for index, (name, value) in enumerate(BUILTIN_ROLES.items(), 1)])
    db.execute("INSERT INTO role VALUES (9, 'night shift', 'Custom group')")
    rows = db.execute(page['elements']['table']['sql']).fetchall()
    assert {row[1] for row in rows} == {'Admin', 'Superuser', 'Shift Manager', 'Operative', 'Stock Control', 'night shift'}
    button = page['elements']['table']['buttons']['btn_1755873863068']
    assert button['link']['parameters']['group_id'] == {'type': 'table_column', 'value': 'id'}
    members = config('users_in_groups_list')
    assert members['elements']['table']['columns']['role_name']['visible']
    assert not members['elements']['table']['columns']['role_id_actual']['visible']
    db.close()
