import asyncio
import os
import sys
import requests
import json
import aiohttp
from configparser import ConfigParser
from Engine.Locations.Validate import confirm_location_exists
from Engine.Product.Functions import barcode_to_sku
from Engine.Inventory.Count import get_inventory_in_location

__version__ = "1.0.0"
__description__ = "Check SKU presence in a bin"
__name__ = "Check SKU In Bin"
__default_handset_path__ = "Stock/CheckSKUInBin"

async def CheckSKUInBin(client):
    step = "scan_location"

    while True:
        # Step 1: Scan Location
        if step == "scan_location":
            location = await client.handset_input("Scan Location", type='input')
            if location == "Back":
                return
            if confirm_location_exists(location):
                step = "scan_sku"
            else:
                await client.handset_input("Location not found. Please try again.", type='alert')

        # Step 2: Scan SKU
        if step == "scan_sku":
            sku_input = await client.handset_input("Scan barcode or enter SKU", type='input')
            if sku_input == "Back":
                step = "scan_location"
                continue
            sku = barcode_to_sku(sku_input)
            if sku is None:
                await client.handset_input("SKU not found. Please try again.", type='alert')
            else:
                step = "confirm_quantity"

        # Step 3: Confirm Quantity To User
        if step == "confirm_quantity":
            quantity = get_inventory_in_location(location, sku)
            action = await client.handset_input(
                f"Quantity of SKU {sku} is {quantity}",
                type='buttons',
                options=['Return To Menu', 'Check Another']
            )
            if action == "Return To Menu":
                return
            elif action == "Check Another":
                step = "scan_location"