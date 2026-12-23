"""Existing UAT process assumptions exercised without a network or stock writes."""
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from Handset.Processes.Stock import location_count
from Handset.Processes.Move import single_step_replen as replen
from Web.engine.counts import service as counts


def config(values=None):
    values = values or {}
    return SimpleNamespace(get=AsyncMock(side_effect=lambda key, default=None, **kw: values.get(key, default)))


def client():
    return SimpleNamespace(handset_token='isolated-test', title=AsyncMock(), alert=AsyncMock(),
                           handset_input=AsyncMock(side_effect=['Finish', 'Submit']), refresh_desktop_ui=AsyncMock())


class CountSettingsTest(unittest.IsolatedAsyncioTestCase):
    async def test_legacy_settings_default_to_check_and_ad_hoc(self):
        cli = client()
        cfg = config({'post_adjustments': True, 'reconciliation_mode': 'DIRECT'})
        with patch.object(location_count, 'scan_location', AsyncMock(return_value={'status': 'cancel'})) as scan, patch.object(location_count, '_fetch_next_count_task', AsyncMock()) as fetch:
            await location_count.start(cli, {'id': 7}, cfg)
        self.assertEqual(scan.call_args.kwargs['prompt'], 'Scan Location')
        fetch.assert_not_awaited()
        self.assertNotIn('post_adjustments', [call.args[0] for call in cfg.get.call_args_list])
        self.assertNotIn('reconciliation_mode', [call.args[0] for call in cfg.get.call_args_list])

    async def test_explicit_check_and_count_match_confirmation_and_payload(self):
        for mode in ('COUNT_CHECK', 'COUNT'):
            cli = client()
            with patch.object(location_count, '_stock_revision', AsyncMock(return_value='a' * 64)), patch.object(location_count, 'scan_location', AsyncMock(return_value={'status': 'ok', 'outputs': {'location_id': 'A'}})), patch.object(location_count, '_submit_location_count', AsyncMock(return_value={'summary': {}, 'count_mode': mode, 'posted': mode == 'COUNT'})) as submit, patch.object(location_count, '_uncounted_stock', AsyncMock(return_value=[])):
                await location_count.start(cli, {'id': 7}, config({'count_mode': mode, 'reason_code': 'COUNT'}))
            prompt = cli.handset_input.call_args_list[1].args[0]
            self.assertTrue(prompt.startswith(f'Submit {mode} for A?'))
            if mode == 'COUNT':
                self.assertIn("empty", prompt)
                self.assertTrue(submit.call_args.args[2]["confirm_empty"])
                self.assertEqual(submit.call_args.args[2]["stock_revision"], "a" * 64)
            self.assertEqual(submit.call_args.args[2]['count_mode'], mode)

    async def test_committing_count_without_reason_stops_before_scan_or_network(self):
        cli = client()
        with patch.object(location_count.aiohttp, 'ClientSession') as session:
            await location_count.start(cli, {'id': 7}, config({'count_mode': 'COUNT'}))
        session.assert_not_called()
        cli.alert.assert_awaited_once_with('Set reason_code before using count_mode COUNT.')

    async def test_queued_count_cancel_releases_claimed_task(self):
        cli = client()
        task = {'task_header': {'id': 42, 'status': 'RELEASED', 'user_id': None}, 'task_detail': {'from_location_id': 'A'}}
        with patch.object(location_count, '_fetch_next_count_task', AsyncMock(return_value=task)), patch.object(location_count, '_claim_task', AsyncMock()) as claim, patch.object(location_count, '_release_task', AsyncMock()) as release, patch.object(location_count, 'scan_location', AsyncMock(return_value={'status': 'cancel'})):
            await location_count.start(cli, {'id': 7}, config({'work_mode': 'task_queue'}))
        claim.assert_awaited_once()
        release.assert_awaited_once()
        self.assertEqual(release.call_args.args[2], 42)


class CountServiceGuardTest(unittest.TestCase):
    def test_mismatched_task_subtype_and_missing_reason_stop_before_stock_snapshot(self):
        for mode, subtype, reason, error in (('COUNT', 'COUNT', None, counts.CountSubmissionValidationError), ('COUNT', 'COUNT_CHECK', 'COUNT', counts.CountSubmissionConflictError), ('COUNT_CHECK', 'COUNT', None, counts.CountSubmissionConflictError)):
            with patch.object(counts, 'db'), patch.object(counts, '_load_task_header_for_count', return_value=SimpleNamespace(id=42, task_subtype=subtype)), patch.object(counts, '_build_expected_quantity_by_key') as snapshot, patch.object(counts, 'adjust_inventory') as adjust:
                with self.assertRaises(error):
                    counts.submit_location_count(location_id='A', lines=[], counted_by_user_id=7, task_header_id=42, count_mode=mode, reason_code=reason)
            snapshot.assert_not_called()
            adjust.assert_not_called()


class ReplenLaunchTest(unittest.IsolatedAsyncioTestCase):
    async def execute_cancel(self, status, user_id, allowed=True):
        cli = client()
        task = {'task_header': {'id': 42, 'status': status, 'user_id': user_id}, 'task_detail': {'id': 43, 'from_location_id': 'A', 'to_location_id': 'B', 'product_id': 'SKU', 'planned_quantity': 5, 'actual_quantity': 1}}
        with patch.object(replen, 'get_next_move_task', AsyncMock(return_value=task)), patch.object(replen, 'update_task_status', AsyncMock(return_value=(allowed, 'denied' if not allowed else 'ok'))) as update, patch.object(replen, 'scan_location', AsyncMock(return_value={'status': 'cancel'})) as scan:
            await replen.start(cli, {'id': 7}, config())
        return update, scan

    async def test_launch_claims_before_scan_and_back_releases(self):
        update, scan = await self.execute_cancel('RELEASED', None)
        self.assertEqual([call.args[0] for call in update.call_args_list], ['IN PROGRESS', 'RELEASED'])
        scan.assert_awaited_once()

    async def test_owned_partial_work_resumes_without_duplicate_claim(self):
        update, scan = await self.execute_cancel('IN_PROGRESS', 7)
        self.assertEqual([call.args[0] for call in update.call_args_list], ['RELEASED'])
        scan.assert_awaited_once()

    async def test_other_users_task_cannot_advance_if_claim_denied(self):
        update, scan = await self.execute_cancel('IN_PROGRESS', 8, allowed=False)
        self.assertEqual([call.args[0] for call in update.call_args_list], ['IN PROGRESS'])
        scan.assert_not_awaited()


class StockRetryTest(unittest.IsolatedAsyncioTestCase):
    async def test_lost_response_reuses_key_for_one_command_only(self):
        from Handset.Common.Flows._api import post_stock
        import asyncio
        session = MagicMock()
        session.post.side_effect = [asyncio.TimeoutError(), MagicMock(), MagicMock()]
        for _ in range(2):
            async with post_stock(session, "test", json={"quantity": 2}, headers={}):
                pass
        first, retry, new = [call.kwargs["headers"]["Idempotency-Key"] for call in session.post.call_args_list]
        self.assertEqual(first, retry)
        self.assertNotEqual(first, new)
