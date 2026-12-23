import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from Handset.Common.Flows import operational_enquiries as common
from Handset.Processes.Stock import stock_enquiry as enquiry
from Handset.Processes.Receive import inbound_arrival as arrival
from Handset.Processes.Utilities import print_label as printing
from process_catalog.core import discover_processes


class Response:
    def __init__(self, payload, status=200):
        self.payload, self.status = payload, status
    async def __aenter__(self): return self
    async def __aexit__(self, *args): pass
    async def json(self): return self.payload
    async def text(self): return str(self.payload)


class Session:
    def __init__(self, routes): self.routes, self.calls = routes, []
    async def __aenter__(self): return self
    async def __aexit__(self, *args): pass
    def get(self, url, **kwargs): return self.request('GET', url, kwargs)
    def post(self, url, **kwargs): return self.request('POST', url, kwargs)
    def patch(self, url, **kwargs): return self.request('PATCH', url, kwargs)
    def request(self, method, url, kwargs):
        path = url.split('/api', 1)[1]
        self.calls.append((method, path, kwargs))
        response = self.routes.get((method, path), Response({'message': 'Not found'}, 404))
        return response(kwargs) if callable(response) else response


class Config:
    async def get(self, key, default=None, *args, **kwargs): return default


def client(answers=()):
    return SimpleNamespace(handset_token='test', title=AsyncMock(), alert=AsyncMock(),
                           handset_input=AsyncMock(side_effect=answers), refresh_desktop_ui=AsyncMock())


def test_scan_collects_all_types_and_all_barcode_matches_without_mutating():
    def products(kwargs):
        assert kwargs['params']['filter[code]'] == 'A ?'
        page = kwargs['params']['page[number]']
        return Response({'data': [{'id': f'SKU{page}'}], 'meta': {'page': {'total_pages': 2}}})
    session = Session({('GET', '/products'): products,
                       ('GET', '/locations/A%20%3F'): Response({'data': {'id': 'A ?'}}),
                       ('GET', '/containers/A%20%3F'): Response({'data': {'id': 'A ?'}})})
    results = asyncio.run(enquiry.resolve_scan(session, {}, 'A ?'))
    assert [(r['kind'], r['record']['id']) for r in results] == [('SKU', 'SKU1'), ('SKU', 'SKU2'), ('Location', 'A ?'), ('LP', 'A ?')]
    assert all(method == 'GET' for method, _, _ in session.calls)


def test_failed_lookup_does_not_misclassify_scan_as_single_match():
    session = Session({('GET', '/products'): Response({'message': 'Unavailable'}, 503),
                       ('GET', '/locations/A'): Response({'data': {'id': 'A'}})})
    with pytest.raises(ValueError, match='Unavailable'):
        asyncio.run(enquiry.resolve_scan(session, {}, 'A'))


def test_ambiguous_scan_requires_choice_before_inventory_lookup():
    c = client(['A', '2. Location: A', 'Scan again', 'back'])
    session = Session({('GET', '/products'): Response({'data': [{'id': 'A'}]}),
                       ('GET', '/locations/A'): Response({'data': {'id': 'A'}}),
                       ('GET', '/inventory'): Response({'data': [], 'meta': {'page': {'total_pages': 0}}})})
    with patch.object(enquiry.aiohttp, 'ClientSession', return_value=session):
        asyncio.run(enquiry.start(c, None, Config()))
    stock_calls = [kwargs for _, path, kwargs in session.calls if path == '/inventory']
    assert len(stock_calls) == 1
    assert stock_calls[0]['params']['filter[location_id]'] == 'A'
    assert 'filter[product_id]' not in stock_calls[0]['params']
    assert 'No stock records' in c.handset_input.call_args_list[2].args[0]


def test_inventory_pagination_is_scoped_and_does_not_hide_later_rows():
    def inventory(kwargs):
        assert kwargs['params']['filter[container_id]'] == 'LP1'
        page = kwargs['params']['page[number]']
        return Response({'data': [{'product_id': f'SKU{page}', 'location_id': 'L1', 'quantity': 4,
                                  'allocated_quantity': 1, 'unallocated_quantity': 3,
                                  'product': {'base_uom_code': 'EA'}, 'lot_code': 'LOT1'}],
                         'meta': {'page': {'total_pages': 2}}})
    c = client(['Next', 'back'])
    session = Session({('GET', '/inventory'): inventory})
    asyncio.run(enquiry.show_enquiry(c, session, {}, {'kind': 'LP', 'record': {'id': 'LP1'}}))
    assert 'SKU2' in c.handset_input.call_args_list[1].args[0]
    assert 'Allocated: 1 | Unallocated: 3' in c.handset_input.call_args_list[1].args[0]
    assert 'Lot: LOT1' in c.handset_input.call_args_list[1].args[0]
    assert 'directly in this LP' in c.handset_input.call_args_list[0].args[0]


def test_stock_line_shows_units_held_after_a_short_pick():
    row = {'product_id': 'SKU', 'location_id': 'L1', 'quantity': 6, 'allocated_quantity': 0,
           'held_quantity': 6, 'unallocated_quantity': 0}
    assert 'Held (pending count): 6' in enquiry.stock_line(row)
    assert 'Held' not in enquiry.stock_line({**row, 'held_quantity': 0})


def test_choices_with_duplicate_labels_remain_distinct_and_paginated():
    rows = [{'id': i} for i in range(10)]
    c = client(['Next', '10. Same'])
    assert asyncio.run(common.choose(c, 'Choose', rows, lambda _: 'Same')) == {'id': 9}


@pytest.mark.parametrize('status', ['ARRIVED', 'RECEIVING', 'ON_HOLD', 'CLOSED', 'CANCELLED', 'UNKNOWN'])
def test_arrival_cannot_regress_or_reopen_delivery(status):
    c, session = client(), Session({})
    asyncio.run(arrival.confirm_arrival(c, session, {}, {'id': 'IB1', 'status': status}))
    assert session.calls == []
    c.handset_input.assert_not_awaited()


def test_cancelled_arrival_never_writes():
    c, session = client(['Back']), Session({})
    asyncio.run(arrival.confirm_arrival(c, session, {}, {'id': 'IB1', 'status': 'DUE'}))
    assert session.calls == []


def test_arrival_rereads_then_patches_only_status_using_internal_id():
    doc = {'id': 'IB 1', 'reference': 'Delivery 1', 'status': 'DUE', 'receiving_slot_id': 'DOCK1'}
    session = Session({('GET', '/inbound-shipments/IB%201'): Response({'data': doc}),
                       ('PATCH', '/inbound-shipments/IB%201'): Response({'data': {**doc, 'status': 'ARRIVED'}})})
    c = client(['Confirm arrival'])
    asyncio.run(arrival.confirm_arrival(c, session, {'X-Handset-Token': 'test'}, doc))
    assert [method for method, _, _ in session.calls] == ['GET', 'PATCH']
    assert session.calls[-1][2]['json'] == {'status': 'ARRIVED'}
    assert 'Delivery 1 is Arrived' in c.alert.call_args.args[0]


def test_arrival_status_changed_during_confirmation_does_not_write():
    session = Session({('GET', '/inbound-shipments/IB1'): Response({'data': {'id': 'IB1', 'status': 'RECEIVING'}})})
    c = client(['Confirm arrival'])
    asyncio.run(arrival.confirm_arrival(c, session, {}, {'id': 'IB1', 'status': 'DUE'}))
    assert all(method == 'GET' for method, _, _ in session.calls)


def test_lost_arrival_response_reads_back_without_replaying_write():
    doc = {'id': 'IB1', 'status': 'DUE'}
    c = client(['Confirm arrival'])
    with patch.object(arrival, 'load_delivery', AsyncMock(side_effect=[doc, {**doc, 'status': 'ARRIVED'}])), \
         patch.object(arrival, 'mark_arrived', AsyncMock(side_effect=asyncio.TimeoutError())) as write:
        asyncio.run(arrival.confirm_arrival(c, None, {}, doc))
    write.assert_awaited_once()
    assert 'is Arrived' in c.alert.call_args.args[0]


@pytest.mark.parametrize('raw', ['^XA', '~JA', 'line\nline', ''])
def test_print_parameter_rejects_empty_and_printer_commands(raw):
    with pytest.raises(ValueError): printing.parameter_value(raw, {'type': 'string'})


@pytest.mark.parametrize('raw,kind,value', [('12','integer',12), ('false','boolean',False), ('2026-09-20','date','2026-09-20')])
def test_print_parameter_converts_declared_types(raw, kind, value):
    assert printing.parameter_value(raw, {'type': kind}) == value


def test_print_uses_selected_parameters_printer_and_copies_once():
    label = {'page_name': 'lp_label', 'title': 'LP Label', 'parameters': {'container_id': {'type': 'string'}}}
    printers = [{'id': 3, 'code': 'P1', 'name': 'Dock'}]
    session = Session({('GET', '/containers/LP%201'): Response({'data': {'id': 'LP 1'}}),
                       ('POST', '/print-jobs'): Response({'data': {'id': 9, 'status': 'queued'}}, 201)})
    c = client(['LP 1', '1. P1 — Dock', '0', '2', 'Print'])
    asyncio.run(printing.print_one(c, session, {}, label, printers, 20))
    posts = [kwargs for method, _, kwargs in session.calls if method == 'POST']
    assert posts == [{'headers': {}, 'json': {'page_name': 'lp_label', 'params': {'container_id': 'LP 1'}, 'printer_id': 3, 'copies': 2}}]
    assert 'queued' in c.alert.call_args.args[0]
    assert 'printed successfully' not in c.alert.call_args.args[0]


def test_print_confirmation_back_does_not_queue():
    c = client(['1. P1 — Dock', '1', 'Back'])
    with patch.object(printing, 'queue_label', AsyncMock()) as write:
        asyncio.run(printing.print_one(c, None, {}, {'page_name': 'label'}, [{'id': 1, 'code': 'P1', 'name': 'Dock'}], 20))
    write.assert_not_awaited()


def test_print_timeout_never_automatically_reprints():
    c = client(['1. P1 — Dock', '1', 'Print'])
    with patch.object(printing, 'queue_label', AsyncMock(side_effect=asyncio.TimeoutError())) as write:
        asyncio.run(printing.print_one(c, None, {}, {'page_name': 'label'}, [{'id': 1, 'code': 'P1', 'name': 'Dock'}], 20))
    write.assert_awaited_once()
    assert 'may already exist' in c.alert.call_args.args[0]


def test_new_processes_are_discoverable_and_print_settings_are_catalogued():
    processes = {p.script_location: p for p in discover_processes()}
    assert 'Stock/stock_enquiry.py' in processes
    assert 'Receive/inbound_arrival.py' in processes
    assert processes['Utilities/print_label.py'].settings['max_copies']['default'] == 20


def test_child_lp_stock_is_loaded_separately_from_parent():
    def stock(kwargs):
        container = kwargs['params']['filter[container_id]']
        rows = [] if container == 'PARENT' else [{'product_id': 'CHILD-SKU', 'location_id': 'L1', 'quantity': 7}]
        return Response({'data': rows, 'meta': {'page': {'total_pages': 1}}})
    session = Session({('GET', '/inventory'): stock,
                       ('GET', '/containers'): Response({'data': [{'id': 'CHILD'}]})})
    c = client(['Child LPs', '1. CHILD', 'Back', 'Back'])
    asyncio.run(enquiry.show_enquiry(c, session, {}, {'kind': 'LP', 'record': {'id': 'PARENT'}}))
    assert 'CHILD-SKU' in c.handset_input.call_args_list[2].args[0]
    assert 'LP: PARENT' in c.handset_input.call_args_list[3].args[0]
    children = [kwargs for _, path, kwargs in session.calls if path == '/containers']
    assert children[0]['params']['filter[parent_container_id]'] == 'PARENT'


def test_malformed_successful_print_acknowledgement_is_uncertain():
    session = Session({('POST', '/print-jobs'): Response({'data': {}}, 201)})
    with pytest.raises(RuntimeError, match='acknowledgement'):
        asyncio.run(printing.queue_label(session, {}, 'label', 1, {}, 1))
    assert len(session.calls) == 1


def test_lp_label_renders_scanned_identifier_instead_of_fixed_example():
    import json
    from pathlib import Path
    from flask import Flask
    from Web.engine.printing.service import render_label_page_to_zpl
    config = json.loads(Path('Web/page_system/catalog/pages/containers/lbl_licence_plate.json').read_text())
    page = SimpleNamespace(id=1, name='lbl_licence_plate', type='label', alias='LP Label')
    with Flask(__name__).test_request_context():
        for code in ('LP001', 'W118_C001'):
            rendered = render_label_page_to_zpl(page, config, {'container_id': code})['zpl']
            assert f'^FD{code}^FS' in rendered
            assert '^FD11111^FS' not in rendered
    barcode = next(row for row in config['label']['layout']['elements'] if row['kind'] == 'barcode')
    assert barcode['source'] == 'expr' and barcode['value'] == 'params.container_id'
