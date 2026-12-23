import asyncio
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace
from Handset.Common.Flows import inspection


def test_retry_uses_same_payload_and_false_answer():
    initial = {
        'id': 1,
        'status': 'IN_PROGRESS',
        'revision': 0,
        'subject': {'product_id': 'P', 'quantity': 1},
        'current_step': {
            'step_code': 'q',
            'step_type': 'QUESTION',
            'label': 'Damaged?',
            'configuration': {'answer_type': 'boolean'},
        },
    }
    completed = {'status': 'COMPLETED', 'outcome': 'ACCEPT'}
    client = SimpleNamespace(title=AsyncMock(), handset_input=AsyncMock(side_effect=['No', 'Retry', 'Done']))
    request = AsyncMock(side_effect=[initial, asyncio.TimeoutError('timeout'), completed])
    with patch.object(inspection, 'request', request):
        asyncio.run(inspection.call(client, 1))
    first, retry = request.call_args_list[1:]
    assert first.args == retry.args
    assert first.args[3]['answer'] is False


def test_confirmed_receipt_inspection_failure_does_not_retry_receipt():
    client = SimpleNamespace(alert=AsyncMock())
    with patch.object(inspection, 'collection', AsyncMock(side_effect=asyncio.TimeoutError('timeout'))) as request:
        asyncio.run(inspection.after_receipt(client, {'data': [{'id': 'receipt-1'}]}))
    assert request.call_count == 1
    assert 'Receipt is confirmed' in client.alert.call_args.args[0]


def test_text_question_emits_supported_input_request():
    initial = {
        'id': 1,
        'status': 'IN_PROGRESS',
        'revision': 0,
        'subject': {'product_id': 'P', 'quantity': 1},
        'current_step': {
            'step_code': 'q',
            'step_type': 'QUESTION',
            'label': 'Lot marking?',
            'configuration': {'answer_type': 'text'},
        },
    }
    client = SimpleNamespace(title=AsyncMock(), handset_input=AsyncMock(side_effect=['ABC', 'Done']))
    with patch.object(inspection, 'request', AsyncMock(side_effect=[initial, {'status': 'COMPLETED'}])) as request:
        asyncio.run(inspection.call(client, 1))
    assert client.handset_input.call_args_list[0].kwargs['type'] == 'input'
    assert request.call_args_list[1].args[3]['answer'] == 'ABC'


def inspection_state(step=None, **updates):
    return {
        'id': 1,
        'status': 'IN_PROGRESS',
        'revision': 4,
        'subject': {
            'product_id': 'P',
            'quantity': 3,
            'base_uom_code': 'EA',
            'owner_id': 'O',
            'location_id': 'QC01',
            'container_id': 'LP',
        },
        'profile': {'name': 'QC', 'steps': [step] if step else []},
        'current_step': step,
        'results': [],
        **updates,
    }


def question(kind='boolean', **cfg):
    return {
        'step_code': 'q',
        'step_type': 'QUESTION',
        'label': 'Check goods',
        'configuration': {'answer_type': kind, 'help': 'Check all selected units.', **cfg},
    }


def test_numeric_question_shows_unit_help_and_stock_identity():
    initial = inspection_state(question('number', unit='kg'))
    client = SimpleNamespace(title=AsyncMock(), handset_input=AsyncMock(side_effect=['1.25', 'Done']))
    with patch.object(inspection, 'request', AsyncMock(side_effect=[initial, {'status': 'COMPLETED'}])) as request:
        asyncio.run(inspection.call(client, 1))
    prompt = client.handset_input.call_args_list[0]
    assert prompt.kwargs['input_type'] == 'number'
    assert prompt.kwargs['input_mode'] == 'decimal'
    assert prompt.kwargs['input_suffix'] == 'kg'
    assert all(
        text in prompt.args[0]
        for text in [
            'Owner: O',
            'Quantity: 3 EA',
            'Location: QC01',
            'Container: LP',
            'Step 1 of 1',
            'Check all selected units.',
        ]
    )
    assert request.call_args.args[3]['answer'] == '1.25'


def test_optional_question_can_skip_without_saving_false():
    initial = inspection_state(question(required=False))
    client = SimpleNamespace(title=AsyncMock(), handset_input=AsyncMock(side_effect=['Skip question', 'Done']))
    with patch.object(inspection, 'request', AsyncMock(side_effect=[initial, {'status': 'COMPLETED'}])) as request:
        asyncio.run(inspection.call(client, 1))
    assert request.call_args.args[3]['answer'] is None


def test_choice_matching_menu_label_is_still_an_answer():
    initial = inspection_state(question('choice', options=['Inspection options', 'Skip question'], required=False))
    client = SimpleNamespace(title=AsyncMock(), handset_input=AsyncMock(side_effect=['Inspection options', 'Done']))
    with patch.object(inspection, 'request', AsyncMock(side_effect=[initial, {'status': 'COMPLETED'}])) as request:
        asyncio.run(inspection.call(client, 1))
    assert request.call_args.args[3]['answer'] == 'Inspection options'
    assert 'Inspection options…' in client.handset_input.call_args_list[0].kwargs['options']
    assert 'Skip question…' in client.handset_input.call_args_list[0].kwargs['options']


def test_leave_preserves_progress_without_submitting_an_answer():
    initial = inspection_state(question())
    client = SimpleNamespace(
        title=AsyncMock(), handset_input=AsyncMock(side_effect=['Inspection options', 'Leave inspection'])
    )
    with patch.object(inspection, 'request', AsyncMock(return_value=initial)) as request:
        asyncio.run(inspection.call(client, 1))
    request.assert_awaited_once_with(client, 'GET', '/1')


def test_cancel_requires_reason_and_confirmation_and_uses_revision():
    initial = inspection_state(question())
    client = SimpleNamespace(
        title=AsyncMock(),
        handset_input=AsyncMock(
            side_effect=[
                'Inspection options',
                'Cancel inspection',
                ' ',
                'Back',
                'Cancel inspection',
                'Wrong goods',
                'Cancel inspection',
                'Done',
            ]
        ),
    )
    with patch.object(inspection, 'request', AsyncMock(side_effect=[initial, {'status': 'CANCELLED'}])) as request:
        asyncio.run(inspection.call(client, 1))
    request.assert_awaited_with(client, 'POST', '/1/cancel', {'revision': 4, 'reason': 'Wrong goods'})
    assert request.await_count == 2
    assert 'Completed movements and condition changes are retained' in client.handset_input.call_args_list[-2].args[0]


def test_uncertain_cancellation_reloads_instead_of_blindly_repeating():
    initial = inspection_state(question())
    client = SimpleNamespace(
        title=AsyncMock(),
        handset_input=AsyncMock(
            side_effect=[
                'Inspection options',
                'Cancel inspection',
                'Wrong goods',
                'Cancel inspection',
                'Reload progress',
                'Done',
            ]
        ),
    )
    with patch.object(
        inspection, 'request', AsyncMock(side_effect=[initial, asyncio.TimeoutError(), {'status': 'CANCELLED'}])
    ) as request:
        asyncio.run(inspection.call(client, 1))
    assert [c.args[1:3] for c in request.call_args_list] == [('GET', '/1'), ('POST', '/1/cancel'), ('GET', '/1')]


def test_invalid_answer_can_reload_and_change_answer_with_new_key():
    initial = inspection_state(question('number'))
    client = SimpleNamespace(title=AsyncMock(), handset_input=AsyncMock(side_effect=['bad', 'Reload', '2', 'Done']))
    with patch.object(
        inspection,
        'request',
        AsyncMock(side_effect=[initial, ValueError('Enter a number'), initial, {'status': 'COMPLETED'}]),
    ) as request:
        asyncio.run(inspection.call(client, 1))
    first, second = request.call_args_list[1].args[3], request.call_args_list[3].args[3]
    assert first['answer'] == 'bad' and second['answer'] == '2'
    assert first['request_key'] != second['request_key']


def test_move_condition_outcome_and_finish_follow_server_steps():
    steps = [
        {
            'step_code': 'move',
            'step_type': 'ACTION',
            'label': 'Move goods',
            'configuration': {'action': 'MOVE_STOCK', 'location_id': 'HOLD'},
        },
        {
            'step_code': 'condition',
            'step_type': 'ACTION',
            'label': 'Hold goods',
            'configuration': {'action': 'SET_CONDITION', 'condition_code': 'QC_HOLD'},
        },
        {
            'step_code': 'outcome',
            'step_type': 'ACTION',
            'label': 'Reject goods',
            'configuration': {'action': 'SET_OUTCOME', 'outcome': 'REJECT'},
        },
    ]
    states = [inspection_state(step, revision=i) for i, step in enumerate(steps)]
    states += [
        inspection_state(can_finish=True, outcome='REJECT', revision=3),
        {'status': 'COMPLETED', 'outcome': 'REJECT'},
    ]
    client = SimpleNamespace(
        title=AsyncMock(), handset_input=AsyncMock(side_effect=['HOLD', 'Continue', 'Continue', 'Finish', 'Done'])
    )
    with patch.object(inspection, 'request', AsyncMock(side_effect=states)) as request:
        asyncio.run(inspection.call(client, 1))
    payloads = [c.args[3] for c in request.call_args_list[1:]]
    assert [p['step_code'] for p in payloads] == ['move', 'condition', 'outcome', '__finish__']
    assert [p['revision'] for p in payloads] == [0, 1, 2, 3]
    assert payloads[0]['confirm_location'] == 'HOLD'
    prompts = [c.args[0] for c in client.handset_input.call_args_list]
    assert 'Remove the selected goods from their container' in prompts[0]
    assert 'QC_HOLD' in prompts[1]
    assert 'Record outcome: REJECT' in prompts[2]


def test_completed_history_displays_false_zero_and_audit_without_writes():
    state = inspection_state(
        question(),
        status='COMPLETED',
        outcome='ACCEPT',
        results=[
            {
                'step_code': 'q',
                'status': 'COMPLETED',
                'result': {'answer': False},
                'channel': 'DESKTOP',
                'completed_at': '2026-10-09',
                'completed_by': 2,
            },
            {'step_code': 'weight', 'status': 'COMPLETED', 'result': {'answer': 0}},
        ],
    )
    client = SimpleNamespace(title=AsyncMock(), handset_input=AsyncMock(side_effect=['Saved progress', 'Back', 'Done']))
    with patch.object(inspection, 'request', AsyncMock(return_value=state)) as request:
        asyncio.run(inspection.call(client, 1))
    request.assert_awaited_once_with(client, 'GET', '/1')
    prompt = client.handset_input.call_args_list[1].args[0]
    assert 'False' in prompt and '· 0' in prompt and 'DESKTOP' in prompt and 'User 2' in prompt


def test_collection_follows_all_pages_and_preserves_filters():
    from urllib.parse import parse_qs, urlsplit

    pages = [
        {'data': [{'id': 1}], 'meta': {'page': {'total_pages': 2}}},
        {'data': [{'id': 2}], 'meta': {'page': {'total_pages': 2}}},
    ]
    with patch.object(inspection, 'request_resource', AsyncMock(side_effect=pages)) as request:
        rows = asyncio.run(inspection.collection(None, '/inventory', {'filter[location_id]': 'QC01'}))
    assert rows == [{'id': 1}, {'id': 2}]
    for index, call in enumerate(request.call_args_list, 1):
        query = parse_qs(urlsplit(call.args[2]).query)
        assert query['page[number]'] == [str(index)]
        assert query['filter[location_id]'] == ['QC01']
