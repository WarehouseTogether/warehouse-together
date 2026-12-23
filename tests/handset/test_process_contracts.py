import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from Handset.Common.Flows import _api
from Handset.Processes.Utilities import Change_Equipment, drop_equipment
from Handset.Processes.Move import bin_to_bin_move
from Handset.Processes.Receive import receive_delivery, receive_asn


class Response:
    def __init__(self, data, status=200): self.data, self.status = data, status
    async def __aenter__(self): return self
    async def __aexit__(self, *args): pass
    async def json(self): return self.data
    async def text(self): return str(self.data)


class Session:
    def __init__(self, routes): self.routes, self.calls = routes, []
    async def __aenter__(self): return self
    async def __aexit__(self, *args): pass
    def get(self, url, **kwargs): return self.request('GET', url, **kwargs)
    def post(self, url, **kwargs): return self.request('POST', url, **kwargs)
    def request(self, method, url, **kwargs):
        path = url.split('/api', 1)[-1]
        self.calls.append((method, path, kwargs))
        value = self.routes.get((method, path))
        if callable(value): return value(kwargs)
        return Response(value, 200) if value is not None else Response({'message': 'Not found'}, 404)


class Config:
    async def get(self, name, default=None, **kwargs): return default


def client(answers):
    return SimpleNamespace(handset_token='test', title=AsyncMock(), refresh_desktop_ui=AsyncMock(),
        handset_input=AsyncMock(side_effect=answers), alert=AsyncMock())


def test_equipment_login_uses_existing_route():
    c = client(['FORK1'])
    session = Session({('GET', '/equipment'): {'data': []}, ('POST', '/equipment/FORK1/log-on'): {'data': {'id': 'FORK1'}}})
    with patch.object(Change_Equipment.aiohttp, 'ClientSession', return_value=session):
        result = asyncio.run(Change_Equipment.start(c, {'id': 1}, Config()))
    assert result['status'] == 'ok'
    assert c.alert.call_args.args[0] == 'Logged in!'
    assert session.calls[-1][2]['json'] == {'user_id': 1}


def test_drop_equipment_filters_for_current_user():
    def equipment_list(kwargs):
        assert kwargs['params'] == {'filter[current_user_id]': 1}
        return Response({'data': [{'id': 'TROLLEY1', 'current_user_id': 1}]})
    session = Session({('GET', '/equipment'): equipment_list})
    result, error = asyncio.run(drop_equipment._find_current_equipment(session, {}, 1))
    assert error is None
    assert result['id'] == 'TROLLEY1'


def test_bin_validation_uses_locations_and_scoped_inventory():
    def stock(kwargs):
        assert kwargs['params'] == {'filter[location_id]': 'L1', 'filter[qty_min]': 1, 'page[size]': 1}
        return Response({'data': [{'id': 4, 'quantity': 2}]})
    session = Session({('GET', '/locations/L1'): {'data': {'id': 'L1'}}, ('GET', '/inventory'): stock})
    with patch.object(bin_to_bin_move.aiohttp, 'ClientSession', return_value=session):
        assert asyncio.run(bin_to_bin_move.validate_bin('L1', 'test')) == {'exists': True, 'has_stock': True}
        assert asyncio.run(bin_to_bin_move.validate_bin('MISSING', 'test'))['exists'] is False


def test_delivery_reference_is_separated_and_url_encoded():
    c = client(['Delivery 1', 'back'])
    session = Session({('GET', '/inbound-shipments/Delivery%201'): {'data': {'id': 'IB1', 'lines': []}}})
    with patch.object(receive_delivery.aiohttp, 'ClientSession', return_value=session), \
         patch.object(receive_delivery, 'validate_location', AsyncMock(return_value=({'id': 'INB'}, None))), \
         patch.object(receive_delivery, 'scan_product', AsyncMock(return_value={'status': 'cancel'})) as scan:
        asyncio.run(receive_delivery.start(c, {'id': 1}, Config()))
    scan.assert_awaited_once()
    c.alert.assert_not_awaited()


def test_receipt_validation_retains_nested_detail():
    response = Response({'message': 'Validation failed', 'errors': {'receipt': 'Total would exceed inbound order quantity'}}, 422)
    assert asyncio.run(_api.response_error(response)) == 'Total would exceed inbound order quantity'


def test_asn_summary_uses_confirmed_request_lines_not_missing_receipt_foreign_keys():
    c = client(['LPN1', 'back'])
    lines = [{'id': 'LINE1', 'product_id': 'SKU1', 'container_number': 'LPN1', 'status': 'OPEN', 'remaining_quantity': 4}]
    session = Session({})
    with patch.object(receive_asn.aiohttp, 'ClientSession', return_value=session), \
         patch.object(receive_asn, 'get_location', AsyncMock(return_value=({'id': 'INB'}, None))), \
         patch.object(receive_asn, '_lookup_container', AsyncMock(return_value=({'lines': lines}, None))), \
         patch.object(receive_asn, '_prepare_line_payloads', AsyncMock(return_value=[{'shipment_line_id': 'LINE1', 'quantity': 4}])), \
         patch.object(receive_asn, 'submit_receipt', AsyncMock(return_value={'data': [{'id': 'R1', 'quantity': 4}]})):
        # Skip the optional summary in this fixture, as on the audited installation.
        class ASNConfig(Config):
            async def get(self, name, default=None, **kwargs):
                return False if name == 'show_confirmation_summary' else default
        asyncio.run(receive_asn.start(c, {'id': 1}, ASNConfig()))
    assert 'SKU1 x 4' in c.alert.call_args.args[0]


def test_unfinished_order_pick_is_excluded_and_fails_clearly_if_called():
    from process_catalog.core import discover_processes
    from Handset.Processes.Picking import order_pick_to_container
    assert 'Picking/order_pick_to_container.py' not in {p.script_location for p in discover_processes()}
    c = client([])
    result = asyncio.run(order_pick_to_container.start(c, {'id': 1}, Config()))
    assert result['status'] == 'error'
    c.handset_input.assert_not_awaited()
    assert 'not implemented' in c.alert.call_args.args[0]


def test_asn_receipt_error_does_not_start_inspection_or_show_success():
    from Handset.Common.Flows import inspection

    c = client(['LPN1', 'back'])
    lines = [{'id': 'LINE1', 'product_id': 'SKU1', 'container_number': 'LPN1', 'status': 'OPEN', 'remaining_quantity': 4}]

    class ASNConfig(Config):
        async def get(self, name, default=None, **kwargs):
            return {'show_confirmation_summary': False, 'inline_inspection': True}.get(name, default)

    with (
        patch.object(receive_asn.aiohttp, 'ClientSession', return_value=Session({})),
        patch.object(receive_asn, 'get_location', AsyncMock(return_value=({'id': 'INB'}, None))),
        patch.object(receive_asn, '_lookup_container', AsyncMock(return_value=({'lines': lines}, None))),
        patch.object(receive_asn, '_prepare_line_payloads', AsyncMock(return_value=[{'shipment_line_id': 'LINE1', 'quantity': 4}])),
        patch.object(receive_asn, 'submit_receipt', AsyncMock(side_effect=ValueError('Receipt confirmation was not received.'))) as submit,
        patch.object(inspection, 'after_receipt', AsyncMock()) as followup,
    ):
        asyncio.run(receive_asn.start(c, {'id': 1}, ASNConfig()))
    submit.assert_awaited_once()
    followup.assert_not_awaited()
    c.refresh_desktop_ui.assert_not_awaited()
    c.alert.assert_awaited_once_with('Receipt confirmation was not received.')
