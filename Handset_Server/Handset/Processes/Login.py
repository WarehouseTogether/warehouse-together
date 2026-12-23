import asyncio
import sys
import json
import aiohttp
from Handset_Server.diagnostic_http import handset_session
from configparser import ConfigParser

from runtime_config import APP_BASE_URL

__version__ = "1.0.0"
__description__ = "User login process"
__name__ = "Login"
__default_handset_path__ = "Login"

async def Login(client):
    base_url = APP_BASE_URL
    endpoint = '/handset/user/self'
    handset_id = client.handset_token
    if not handset_id:
        await client.alert("Handset token missing")
        return None

    url = base_url + endpoint

    async with handset_session() as session:
        async with session.get(url, headers={"X-Handset-Token": handset_id}) as response:
            if response.status == 200:
                user = await response.json()
                # Successful authentication, potentially show a welcome message or proceed
                # await client.alert(f"Welcome, {user['username']}") # Example welcome
                return user
            elif response.status == 404:
                await client.alert("User not found or token invalid.")
                return None
            else:
                # Handle other errors (e.g., 500 Internal Server Error)
                content = await response.text()
                await client.alert(f"Error authenticating: {response.status} - {content}")
                return None

    # Validate username & password
    
