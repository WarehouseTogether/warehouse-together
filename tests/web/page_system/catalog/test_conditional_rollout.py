import json
from pathlib import Path
from Web.page_system.conditions import behavior_state
from Web.page_system.config_validator import ConfigValidator
from Web.page_system.rendering.helpers.form_validator import FormValidator
ROOT = Path(__file__).parents[4] / 'Web/page_system/catalog/pages'
def config(name):
    return json.loads(next(ROOT.rglob(name + '.json')).read_text())
def test_inspection_branches_and_requirements():
    c = config('inspection_step_edit')
    assert ConfigValidator.validate_config(c)[0]
    fields = {f.get('name'): f for f in c['form_structure']}
    for kind, answer, action, visible in [
        ('INFORMATION','choice','MOVE_STOCK',set()),
        ('QUESTION','choice','MOVE_STOCK',{'options'}),
        ('QUESTION','number','SET_OUTCOME',{'min','max'}),
        ('ACTION','choice','MOVE_STOCK',{'location_id'}),
        ('ACTION','number','SET_OUTCOME',{'outcome'}),
    ]:
        values = {'step_type':kind,'answer_type':answer,'action':action}
        shown = {n for n in ('options','min','max','location_id','outcome') if behavior_state(fields[n],{'form':values})['visible']}
        assert shown == visible
        _, errors = FormValidator(c['form_structure']).validate(values)
        for n in ('options','location_id','outcome'):
            assert (n in errors) == (n in visible)
def test_putaway_actions_are_exclusive():
    buttons=config('stock_for_putaway')['elements']['table']['buttons']
    for row,expected in [({'container_id':'LPN1','inventory_id':None},'putaway_container'),({'container_id':None,'inventory_id':12},'putaway_loose')]:
        assert {k for k,b in buttons.items() if behavior_state(b,{'row':row})['visible']} == {expected}
def test_lock_direction_and_inactive_actions():
    button=next(f for f in config('lock_location')['form_structure'] if f['type']=='button')
    for inbound,outbound in [(False,False),(True,False),(False,True),(True,True)]:
        assert behavior_state(button,{'form':{'in_lock':inbound,'out_lock':outbound}})['disabled'] == (not inbound and not outbound)
    for name,key in [('clients','btn_inactivate_client'),('owners','btn_inactivate_owner')]:
        button=config(name)['elements']['table']['buttons'][key]
        for active in [False,True]:
            assert behavior_state(button,{'row':{'active':active}})['disabled'] == (not active)
