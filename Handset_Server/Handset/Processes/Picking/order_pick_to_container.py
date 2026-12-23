import asyncio
import os
import sys
import requests
import json
import aiohttp
from configparser import ConfigParser
import SettingsManager

__version__ = "1.0.0"
__description__ = "Pick items for an order into a container"
__name__ = "Order Pick to Container"
__default_handset_path__ = "5. Picking/Order Pick to Container"

async def start(client, user, config: SettingsManager):
    await client.alert("Order Pick to Container is not implemented. Use Container Picking instead.")
    return {"status": "error", "outputs": {}, "message": "Process not implemented"}
