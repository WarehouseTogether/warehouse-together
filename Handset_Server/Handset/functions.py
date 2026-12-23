# functions.py
import asyncio
from aiohttp import web
import socketio

def validate_po(po):
    return True

def validate_sku(sku):
    return True

def validate_qty(qty):
    return True

async def handset_input(prompt, sid, options=None):
    clients[sid]['future'] = asyncio.Future()
    data = {'title': prompt}
    if options:
        data['options'] = options
    await sio.emit('input_request', data, room=sid)
    return await clients[sid]['future']