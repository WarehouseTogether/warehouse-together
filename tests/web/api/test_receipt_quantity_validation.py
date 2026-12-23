"""Whole-unit validation runs after real session/token auth and before receipt writes."""
import pytest

from tests.web.api.test_receipt_authorization import auth_app, submit


@pytest.mark.parametrize('quantity', [1.9, -1.9, True, False, '1.9', 'NaN', 'Infinity'])
@pytest.mark.parametrize('asn', [False, True])
def test_fractional_or_non_numeric_receipts_do_not_reach_recording(auth_app, quantity, asn):
    app, recorder, operation = auth_app
    payload = {'location': 'INB', 'receipt_type': 'BLIND', 'product_id': 'SKU', 'quantity': quantity}
    if asn:
        payload = {'location': 'INB', 'receipt_type': 'ASN', 'container': 'LPN',
                   'lines': [{'shipment_line_id': 'LINE', 'quantity': quantity}]}
    response = submit(app, token='token-receiver', payload=payload)
    assert response.status_code == 422
    assert 'whole number' in response.get_data(as_text=True)
    recorder.assert_not_called()
    operation.assert_not_called()


@pytest.mark.parametrize('quantity', [2, 2.0, '2'])
@pytest.mark.parametrize('asn', [False, True])
def test_whole_quantity_is_preserved(auth_app, quantity, asn):
    app, recorder, _ = auth_app
    payload = {'location': 'INB', 'receipt_type': 'BLIND', 'product_id': 'SKU', 'quantity': quantity}
    if asn:
        payload = {'location': 'INB', 'receipt_type': 'ASN', 'container': 'LPN',
                   'lines': [{'shipment_line_id': 'LINE', 'quantity': quantity}]}
    response = submit(app, role_id=2, payload=payload)
    assert response.status_code == 201
    recorded = recorder.call_args.args[3]
    assert (recorded['lines'][0]['quantity'] if asn else recorded['quantity']) == 2
