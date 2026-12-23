"""The migrated wave removal page must preserve its DELETE command body."""
import json
from pathlib import Path
from unittest.mock import MagicMock
from flask import Flask
from Web.page_system.rendering.helpers.form_action_executor import ActionExecutor


def test_remove_problem_order_forwards_json_mapping_for_delete(monkeypatch):
    page = json.loads((Path(__file__).resolve().parents[3] /
        'Web/page_system/catalog/pages/orders/frm_remove_problem_order_from_wave.json').read_text())
    action = next(field['action'] for field in page['form_structure'] if field.get('type') == 'button')
    app = Flask(__name__)
    app.config['INTERNAL_APPLICATION_URL'] = 'http://127.0.0.1:5002'
    session = MagicMock()
    session.__enter__.return_value = session
    session.request.return_value.status_code = 200
    session.request.return_value.json.return_value = {'success':True}
    monkeypatch.setattr('requests.Session', lambda:session)
    executor = ActionExecutor({'id':'remove', 'action_rest':action['request']},page['form_structure'], logger=app.logger)
    with app.test_request_context('/gui/page/remove/actions/execute',headers={'X-CSRFToken':'token'}):
        executor._execute_rest({'wave_id':17,'txt_order_id':'ORD'}, {'order_ids':['ORD']})
    call = session.request.call_args
    assert call.args == ('DELETE','http://127.0.0.1:5002/api/waves/17/orders')
    assert call.kwargs['json'] == {'order_ids':['ORD'],'deallocate':True}
    assert call.kwargs['headers']['X-CSRFToken'] == 'token'
