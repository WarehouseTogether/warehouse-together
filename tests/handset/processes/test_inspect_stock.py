import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from Handset.Processes.Inspection import inspect_stock


def client_with(*answers):
    return SimpleNamespace(title=AsyncMock(), handset_input=AsyncMock(side_effect=answers))


def stock_row(id=1):
    return {
        'id': id,
        'product_id': 'P',
        'owner_id': 'O',
        'quantity': 3,
        'location_id': 'QC01',
        'container_id': 'LP',
        'receipt_id': 'R',
        'product': {'base_uom_code': 'EA'},
    }


def test_queue_confirms_stock_identity_and_retries_same_start_command():
    row = stock_row()
    client = client_with('Start / resume inspection', 'Retry')
    with (
        patch.object(inspect_stock, 'collection', AsyncMock(return_value=[row])) as collection,
        patch.object(inspect_stock, 'choose_row', AsyncMock(return_value=row)),
        patch.object(
            inspect_stock,
            'request',
            AsyncMock(side_effect=[asyncio.TimeoutError(), {'inspection_required': True, 'id': 7}]),
        ) as request,
        patch.object(inspect_stock, 'call', AsyncMock()) as run,
    ):
        asyncio.run(inspect_stock.open_stock(client, 'QC', 'QC01'))
    filters = collection.call_args.args[2]
    assert filters['filter[location_id]'] == 'QC01'
    assert filters['filter[qty_min]'] == 1
    assert 'q' not in filters
    prompt = client.handset_input.call_args_list[0].args[0]
    assert all(
        value in prompt
        for value in ['Owner: O', 'Quantity: 3 EA', 'Container: LP', 'Receipt: R', 'Inspection type: QC']
    )
    assert request.call_args_list[0].args == request.call_args_list[1].args
    assert request.call_args.args[3]['inventory_id'] == 1
    run.assert_awaited_once_with(client, 7)


def test_back_from_confirmation_does_not_create_inspection():
    row = stock_row()
    with (
        patch.object(inspect_stock, 'collection', AsyncMock(return_value=[row])),
        patch.object(inspect_stock, 'choose_row', AsyncMock(return_value=row)),
        patch.object(inspect_stock, 'request', AsyncMock()) as request,
    ):
        asyncio.run(inspect_stock.open_stock(client_with('Back'), 'QC', 'QC01'))
    request.assert_not_awaited()


def test_barcode_resolves_to_product_and_keeps_location_filter():
    with (
        patch.object(
            inspect_stock, 'collection', AsyncMock(side_effect=[[], [{'id': 'SKU'}], [stock_row()]])
        ) as collection,
        patch.object(inspect_stock, 'choose_row', AsyncMock(return_value=None)),
    ):
        asyncio.run(inspect_stock.open_stock(client_with(), 'QC', 'BENCH2', '123456'))
    assert collection.call_args_list[1].args[1:] == ('/products', {'filter[code]': '123456'})
    filters = collection.call_args_list[2].args[2]
    assert filters['filter[product_id]'] == 'SKU'
    assert filters['filter[location_id]'] == 'BENCH2'
    assert 'q' not in filters


def test_resume_queue_spans_types_and_locations():
    row = {
        'id': 7,
        'inspection_type': 'INBOUND',
        'product_id': 'P',
        'owner_id': 'O',
        'quantity': 3,
        'status': 'IN_PROGRESS',
    }
    client = client_with()
    with (
        patch.object(inspect_stock, 'collection', AsyncMock(side_effect=[[], [row]])) as collection,
        patch.object(inspect_stock, 'choose_row', AsyncMock(return_value=row)),
        patch.object(inspect_stock, 'call', AsyncMock()) as run,
    ):
        asyncio.run(inspect_stock.open_queue(client))
    assert [c.args[2] for c in collection.call_args_list] == [
        {'filter[status]': 'PENDING'},
        {'filter[status]': 'IN_PROGRESS'},
    ]
    run.assert_awaited_once_with(client, 7)


def test_history_lists_completed_and_cancelled_newest_first():
    with (
        patch.object(inspect_stock, 'collection', AsyncMock(side_effect=[[{'id': 1}], [{'id': 8}]])) as collection,
        patch.object(inspect_stock, 'choose_row', AsyncMock(return_value=None)) as choose,
    ):
        asyncio.run(inspect_stock.open_queue(client_with(), history=True))
    assert [c.args[2]['filter[status]'] for c in collection.call_args_list] == ['COMPLETED', 'CANCELLED']
    assert choose.call_args.args[2] == [{'id': 8}, {'id': 1}]


def test_stock_selection_pages_and_goes_back_without_losing_later_rows():
    client = client_with('Next', 'Previous', 'Next', '#8')
    rows = [stock_row(i) for i in range(1, 9)]
    result = asyncio.run(inspect_stock.choose_row(client, 'Stock', rows, lambda r: f"#{r['id']}"))
    assert result['id'] == 8
    assert '#8' not in client.handset_input.call_args_list[0].kwargs['options']
    assert '#8' in client.handset_input.call_args_list[1].kwargs['options']


def test_landing_changes_location_and_type_then_browses_queue():
    client = client_with('Change location', 'BENCH2', 'Change inspection type', 'QC stock queue', 'Back')
    config = SimpleNamespace(get=AsyncMock(side_effect=lambda name, **kw: kw['default']))
    with (
        patch.object(inspect_stock, 'collection', AsyncMock(return_value=[{'id': 'RETURN', 'name': 'Returns'}])),
        patch.object(inspect_stock, 'choose_row', AsyncMock(return_value={'id': 'RETURN'})),
        patch.object(inspect_stock, 'open_stock', AsyncMock()) as queue,
    ):
        asyncio.run(inspect_stock.start(client, None, config))
    assert 'QC01' in client.handset_input.call_args_list[0].args[0]
    queue.assert_awaited_once_with(client, 'RETURN', 'BENCH2', '')


def test_direct_resume_bypasses_stock_search():
    client = client_with('I:42', 'Back')
    config = SimpleNamespace(get=AsyncMock(side_effect=lambda name, **kw: kw['default']))
    with (
        patch.object(inspect_stock, 'call', AsyncMock()) as run,
        patch.object(inspect_stock, 'collection', AsyncMock()) as collection,
    ):
        asyncio.run(inspect_stock.start(client, None, config))
    run.assert_awaited_once_with(client, 42)
    collection.assert_not_awaited()
