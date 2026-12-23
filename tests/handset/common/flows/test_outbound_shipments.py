"""Reference lookup reports closed shipments accurately instead of hiding them."""
import asyncio

from Handset.Common.Flows.outbound_shipments import find_outbound_shipment_by_reference


class Response:
    status = 200

    def __init__(self, rows):
        self.rows = rows

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return False

    async def json(self):
        return {'data': self.rows}


class Session:
    def __init__(self, shipment):
        self.shipment = shipment
        self.params = None

    def get(self, _url, *, headers, params):
        self.params = params
        rows = [] if params.get('filter[status]') == 'OPEN' and self.shipment['status'] != 'OPEN' else [self.shipment]
        return Response(rows)


def test_shipped_reference_returns_its_status_instead_of_not_found():
    session = Session({'id': 'S1', 'reference': 'PARCEL-1', 'status': 'SHIPPED'})
    shipment, error = asyncio.run(find_outbound_shipment_by_reference(session, {}, 'PARCEL-1', require_open=True))
    assert shipment is None
    assert error == 'Outbound shipment is not open (status=SHIPPED)'
    assert 'filter[status]' not in session.params


def test_open_reference_still_resolves_case_insensitively():
    expected = {'id': 'S1', 'reference': 'PARCEL-1', 'status': 'OPEN'}
    shipment, error = asyncio.run(find_outbound_shipment_by_reference(Session(expected), {}, 'parcel-1', require_open=True))
    assert shipment == expected
    assert error is None


def test_reference_lookup_rejects_partial_matches():
    session = Session({'id': 'S1', 'reference': 'PARCEL-123', 'status': 'OPEN'})
    shipment, error = asyncio.run(find_outbound_shipment_by_reference(session, {}, 'PARCEL', require_open=True))
    assert shipment is None
    assert error == "Outbound shipment 'PARCEL' not found"
