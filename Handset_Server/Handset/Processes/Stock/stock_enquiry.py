"""One scan resolves SKU/barcode, location and LP without choosing a type first."""

import asyncio

import aiohttp
from Handset_Server.diagnostic_http import handset_session

from Handset.Common.Flows._api import build_headers, extract_data
from Handset.Common.Flows.operational_enquiries import choose, path_id, read, read_all

__name__ = "Stock Enquiry"
__description__ = "Scan a SKU, product barcode, location or LP to enquire on stock."
__default_handset_path__ = "8. Other/2. Inventory/3. Stock Enquiry"
__category__ = "Inventory"
__default_roles__ = ['admin', 'operative', 'shift_manager', 'stock_control', 'superuser']
__version__ = "1.0.0"


async def resolve_scan(session, headers, code):
    products, location, container = await asyncio.gather(
        read_all(session, headers, "/products", {"filter[code]": code}),
        read(session, headers, f"/locations/{path_id(code)}", {"include": "type,location_lock"}, missing_ok=True),
        read(session, headers, f"/containers/{path_id(code)}", {"include": "type"}, missing_ok=True),
    )
    matches = []
    seen = set()
    for product in products:
        if product["id"] not in seen:
            matches.append({"kind": "SKU", "record": product})
            seen.add(product["id"])
    for kind, payload in (("Location", location), ("LP", container)):
        if payload:
            matches.append({"kind": kind, "record": extract_data(payload)})
    return matches


def match_label(match):
    row = match["record"]
    description = row.get("description")
    return f"{match['kind']}: {row['id']}" + (f" — {description}" if description else "")


def stock_line(row):
    unit = (row.get("product") or {}).get("base_uom_code") or "base units"
    lines = [
        f"SKU: {row['product_id']} — {(row.get('product') or {}).get('description') or ''}",
        f"Location: {row['location_id']} | LP: {row.get('container_id') or 'Loose stock'}",
        f"On hand: {row['quantity']} {unit}",
        f"Allocated: {row.get('allocated_quantity', 'Unknown')} | Unallocated: {row.get('unallocated_quantity', 'Unknown')}",
    ]
    if int(row.get("held_quantity") or 0):
        lines.append(f"Held (pending count): {row['held_quantity']}")
    lines += [
        f"Owner: {row.get('owner_id') or 'Unknown'}",
    ]
    for key, title in (("lot_code", "Lot"), ("expiry_date", "Expiry"), ("receipt_id", "Receipt")):
        if row.get(key):
            lines.append(f"{title}: {row[key]}")
    return "\n".join(lines)


async def show_enquiry(client, session, headers, match):
    kind, record = match["kind"], match["record"]
    field = {"SKU": "product_id", "Location": "location_id", "LP": "container_id"}[kind]
    page = 1
    while True:
        payload = await read(session, headers, "/inventory", {
            f"filter[{field}]": record["id"], "page[number]": page, "page[size]": 4,
            "include": "product", "sort": "id",
        })
        rows = extract_data(payload)
        meta = payload.get("meta", {}).get("page", {})
        total_pages = max(1, meta.get("total_pages", 1))
        lines = [match_label(match)]
        if kind == "SKU":
            lines.append(f"Base unit: {record.get('base_uom_code') or 'Unknown'}")
        elif kind == "Location":
            lines.append(f"Zone: {record.get('zone_id') or 'Not set'} | Type: {record.get('location_type_id') or 'Not set'}")
            if record.get("location_lock_id"):
                lines.append("Location has a lock; check movement restrictions.")
        else:
            lines.append(f"Location: {record.get('location_id') or 'Not set'} | Type: {record.get('type_id') or 'Not set'}")
            lines.append(f"Parent LP: {record.get('parent_container_id') or 'None'}")
            lines.append("Stock below is directly in this LP. Use Child LPs for nested contents.")
        lines.append(f"Stock records — page {page} of {total_pages}")
        lines.extend(stock_line(row) for row in rows)
        if not rows:
            lines.append("No stock records found in this scope.")
        lines.append("Unallocated stock may still be restricted by warehouse rules.")
        options = ["Scan again", "Refresh"]
        if page > 1:
            options.append("Previous")
        if page < total_pages:
            options.append("Next")
        if kind == "LP":
            options.append("Child LPs")
        options.append("Back")
        answer = str(await client.handset_input("\n\n".join(lines), type="select", options=options) or "").strip()
        if answer.lower() in {"scan again", "back"}:
            return
        if answer == "Next" and page < total_pages:
            page += 1
        elif answer == "Previous" and page > 1:
            page -= 1
        elif answer == "Refresh":
            page = 1
            resource = {"SKU": "products", "Location": "locations", "LP": "containers"}[kind]
            record = extract_data(await read(session, headers, f"/{resource}/{path_id(record['id'])}", {
                "include": "type,location_lock" if kind == "Location" else "type",
            }))
            match = {"kind": kind, "record": record}
        elif answer == "Child LPs" and kind == "LP":
            children = await read_all(session, headers, "/containers", {
                "filter[parent_container_id]": record["id"], "include": "type", "sort": "id",
            })
            if not children:
                await client.alert("No child LPs found.", severity="info")
            else:
                child = await choose(client, f"Child LPs in {record['id']}", children, lambda row: row["id"])
                if child:
                    await show_enquiry(client, session, headers, {"kind": "LP", "record": child})


async def start(client, user, config, **kwargs):
    await client.title(__name__)
    headers = build_headers(client)
    async with handset_session(timeout=aiohttp.ClientTimeout(total=30)) as session:
        while True:
            code = str(await client.handset_input("Scan SKU, location or LP", type="input", options=["Back"]) or "").strip()
            if code.lower() == "back":
                return {"status": "cancel", "outputs": {}}
            if not code:
                continue
            try:
                matches = await resolve_scan(session, headers, code)
                if not matches:
                    await client.alert("No SKU, location or LP matches this scan.")
                    continue
                match = matches[0] if len(matches) == 1 else await choose(
                    client, "This scan matches more than one record. Choose an enquiry.", matches, match_label,
                )
                if match:
                    await show_enquiry(client, session, headers, match)
            except (ValueError, aiohttp.ClientError, asyncio.TimeoutError) as exc:
                await client.alert(f"Enquiry could not be loaded: {str(exc) or 'Connection timed out'}. Scan again.")
