"""No-network instruction checks for existing partial replenishment semantics."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from Handset.Processes.Move import single_step_replen as process


class Session:
    async def __aenter__(self): return self
    async def __aexit__(self,*args): return False


class Config:
    async def get(self,name,default=None,**kwargs):
        return False if name.startswith('require_') else default


class InstructionReached(Exception):
    pass


@pytest.mark.parametrize('header_status',['IN_PROGRESS','RELEASED'])
def test_partial_or_reopened_task_instructs_remaining_six_not_original_ten(header_status):
    prompts=[]
    async def answer(prompt,**kwargs):
        prompts.append(prompt)
        if 'Confirm quantity:' in prompt: raise InstructionReached()
        return 'Next'
    client=SimpleNamespace(handset_token='isolated-token',title=AsyncMock(),alert=AsyncMock(),handset_input=AsyncMock(side_effect=answer))
    task={'task_header':{'id':2458,'status':header_status,'user_id':1},'task_detail':{'id':5127,'from_location_id':'BULK','to_location_id':'FACE','product_id':'SKU','planned_quantity':'10','actual_quantity':'4'}}
    with patch.object(process.aiohttp,'ClientSession',return_value=Session()),patch.object(process,'get_next_move_task',AsyncMock(return_value=task)),patch.object(process,'update_task_status',AsyncMock(return_value=(True,''))) as update:
        with pytest.raises(InstructionReached): asyncio.run(process.start(client,{'id':1},Config()))
        assert any('Take 6 of SKU' in p for p in prompts)
        assert 'recommended quantity is 6' in prompts[-1]
        assert update.await_count == (1 if header_status=='RELEASED' else 0)
        if header_status=='RELEASED': assert update.await_args.args[0]=='IN PROGRESS'


def test_zero_remaining_is_not_claimed_or_presented_for_execution():
    client=SimpleNamespace(handset_token='isolated-token',title=AsyncMock(),alert=AsyncMock(),handset_input=AsyncMock())
    task={'task_header':{'id':1,'status':'RELEASED'},'task_detail':{'id':1,'from_location_id':'BULK','to_location_id':'FACE','product_id':'SKU','planned_quantity':'10','actual_quantity':'10'}}
    with patch.object(process.aiohttp,'ClientSession',return_value=Session()),patch.object(process,'get_next_move_task',AsyncMock(return_value=task)),patch.object(process,'update_task_status',AsyncMock()) as update:
        asyncio.run(process.start(client,{'id':1},Config()))
        update.assert_not_awaited()
        client.handset_input.assert_not_awaited()
        assert 'Invalid quantity' in client.alert.await_args.args[0]
