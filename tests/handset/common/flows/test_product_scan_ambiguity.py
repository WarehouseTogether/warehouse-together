import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

HANDSET_ROOT = Path(__file__).resolve().parents[4] / 'Handset_Server'
if str(HANDSET_ROOT) not in sys.path:
    sys.path.insert(0, str(HANDSET_ROOT))
from Handset.Common.Flows import _api, scan_product, scan_confirm_product


class Response:
    status = 200

    def __init__(self, payload):
        self.payload = payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def json(self):
        return self.payload


class Session:
    def __init__(self, pages):
        self.pages = pages
        self.requests = []

    def get(self, url, **kwargs):
        self.requests.append(kwargs)
        return Response(self.pages[kwargs['params']['page[number]'] - 1])


def session():
    return Session([
        {'data': [{'id': 'SKU', 'description': 'Original product'}], 'meta': {'page': {'total_pages': 2}}},
        {'data': [{'id': 'BARCODE-SKU', 'description': 'Barcode product'}], 'meta': {'page': {'total_pages': 2}}},
    ])


class ProductScanAmbiguityTests(unittest.IsolatedAsyncioTestCase):
    async def test_scan_prompts_for_all_matches_including_later_pages(self):
        client = type('Client', (), {})()
        client.handset_input = AsyncMock(side_effect=['SKU', 'SKU — Original product'])
        client.alert = AsyncMock()
        api_session = session()
        result = await scan_product.run(client, session=api_session, headers={'test': 'header'})
        self.assertEqual(result['outputs']['product_id'], 'SKU')
        prompt = client.handset_input.call_args_list[1]
        self.assertEqual(prompt.kwargs['type'], 'select')
        self.assertIn('BARCODE-SKU — Barcode product', prompt.kwargs['options'])
        self.assertEqual(len(api_session.requests), 2)

    async def test_expected_product_still_requires_choice_and_rejects_wrong_choice(self):
        client = type('Client', (), {})()
        client.handset_input = AsyncMock(side_effect=['SKU', 'BARCODE-SKU — Barcode product', 'back'])
        client.alert = AsyncMock()
        result = await scan_confirm_product.run(client, expected_product_id='SKU', session=session(), headers={'test': 'header'})
        self.assertEqual(result['status'], 'cancel')
        client.alert.assert_awaited_once_with('Incorrect product scanned. Expected SKU.')

    async def test_lookup_without_interactive_client_does_not_guess(self):
        product, error = await _api.lookup_product(session(), {}, 'SKU')
        self.assertIsNone(product)
        self.assertIn('Multiple products', error)

    async def test_unambiguous_scan_has_no_additional_prompt(self):
        client = type('Client', (), {})()
        client.handset_input = AsyncMock()
        product, error = await _api.lookup_product(Session([{'data': [{'id': 'SKU'}]}]), {}, 'SKU', client=client)
        self.assertEqual(product['id'], 'SKU')
        self.assertIsNone(error)
        client.handset_input.assert_not_awaited()
