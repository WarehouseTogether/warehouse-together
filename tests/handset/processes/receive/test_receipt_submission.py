import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from Handset.Common.Flows import inspection
from Handset.Processes.Receive import BlindReceive, receive_delivery, receive_purchase_order


@pytest.mark.parametrize("process, args", [
    (BlindReceive, ("SKU", 2, "INB", "LPN", "token")),
    (receive_delivery, ("SKU", 2, "LINE", "INB", "LPN", "token")),
    (receive_purchase_order, ("SKU", 2, "LINE", "INB", "LPN", "token")),
])
@pytest.mark.parametrize("confirmed", [True, False])
def test_receiving_only_starts_inspection_after_confirmation(process, args, confirmed):
    client = SimpleNamespace()
    result = {"data": [{"id": "receipt-1"}]}
    submit = AsyncMock(return_value=result)
    if not confirmed:
        submit.side_effect = ValueError("Receipt confirmation was not received.")
    with patch.object(process, "submit_receipt", submit), patch.object(inspection, "after_receipt", AsyncMock()) as followup:
        if confirmed:
            assert "Success:" in asyncio.run(process.post_receipt(*args, user_id=42, inspection_client=client))
            followup.assert_awaited_once_with(client, result)
        else:
            with pytest.raises(ValueError, match="Receipt confirmation"):
                asyncio.run(process.post_receipt(*args, user_id=42, inspection_client=client))
            followup.assert_not_awaited()
    submit.assert_awaited_once()
