import asyncio
import aiohttp
from uuid import uuid4
from Handset.Common.Flows.inspection import call, request, collection, subject_summary

__name__ = 'Inspect Stock'
__description__ = 'Inspect stock using configured questions and actions'
__default_handset_path__ = 'Inspection/Inspect Stock'
__default_roles__ = ['admin', 'shift_manager', 'stock_control', 'superuser']
__version__ = '1.1.0'


async def choose_row(client, prompt, rows, label):
    """Keep queues usable on a small screen without hiding later stock layers."""
    if not rows:
        await client.handset_input('No records found.', type='buttons', options=['Back'])
        return None
    page, size = 0, 6
    while True:
        options = {label(row): row for row in rows[page * size : (page + 1) * size]}
        navigation = (['Previous'] if page else []) + (['Next'] if (page + 1) * size < len(rows) else [])
        selected = await client.handset_input(
            f'{prompt}\nPage {page + 1} of {(len(rows) + size - 1) // size}',
            type='buttons',
            options=list(options) + navigation + ['Back'],
        )
        if selected is None or selected == 'Back':
            return None
        if selected in options:
            return options[selected]
        if selected == 'Next' and 'Next' in navigation:
            page += 1
        elif selected == 'Previous' and page:
            page -= 1


async def open_queue(client, history=False):
    # As on desktop, include all types and locations: an action may already have
    # moved the stock away from the QC bench while its inspection is unfinished.
    rows = []
    for status in ('COMPLETED', 'CANCELLED') if history else ('PENDING', 'IN_PROGRESS'):
        rows.extend(await collection(client, '/inspections', {'filter[status]': status}))
    rows.sort(key=lambda row: row['id'], reverse=history)
    selected = await choose_row(
        client,
        'Inspection history' if history else 'Inspections in progress',
        rows,
        lambda row: f"#{row['id']} · {row['inspection_type']} · {row['product_id']} · "
        f"Owner {row['owner_id']} · Qty {row['quantity']} · {row['status']}",
    )
    if selected:
        await call(client, selected['id'])


async def open_stock(client, kind, location, scan=''):
    filters = {'filter[qty_min]': 1, 'include': 'product', 'sort': 'id'}
    if location:
        filters['filter[location_id]'] = location
    if scan:
        filters['q'] = scan
    stock = await collection(client, '/inventory', filters)
    if not stock and scan:
        # The generic stock search matches SKU/LP. Resolve product barcodes using
        # the existing product lookup, then search those products in this bench.
        products = await collection(client, '/products', {'filter[code]': scan})
        filters.pop('q', None)
        for product in products:
            stock.extend(await collection(client, '/inventory', {**filters, 'filter[product_id]': product['id']}))
    selected = await choose_row(
        client,
        'Select the exact stock quantity',
        stock,
        lambda row: f"#{row['id']} · {row['product_id']} · Qty {row['quantity']} · "
        f"Owner {row['owner_id']} · {row['location_id']} · {row.get('container_id') or 'Loose stock'}",
    )
    if not selected:
        return
    subject = {**selected, 'base_uom_code': (selected.get('product') or {}).get('base_uom_code')}
    confirm = await client.handset_input(
        subject_summary(subject) + f'\nInspection type: {kind}\nInspect the whole displayed quantity.',
        type='buttons',
        options=['Start / resume inspection', 'Back'],
    )
    if confirm != 'Start / resume inspection':
        return
    payload = {'inventory_id': selected['id'], 'inspection_type': kind, 'request_key': str(uuid4())}
    while True:
        try:
            state = await request(client, 'POST', '', payload)
            break
        except (ValueError, aiohttp.ClientError, asyncio.TimeoutError) as exc:
            if await client.handset_input(str(exc), type='buttons', options=['Retry', 'Back']) != 'Retry':
                return
            # An uncertain response must not create another attempt on retry.
    if state['inspection_required']:
        await call(client, state['id'])
    else:
        await client.handset_input(state['message'], type='buttons', options=['Back'])


async def start(client, user, config):
    kind = await config.get(
        'inspection_type', default='QC', type='String', description='Inspection type code used by this installation'
    )
    location = await config.get(
        'qc_location', default='QC01', type='String', description='Location to search; empty searches all locations'
    )
    while True:
        await client.title('Inspect Stock')
        scan = await client.handset_input(
            f"QC location: {location or 'All locations'} · Type: {kind}\n"
            'Scan container/product barcode, or I:inspection ID',
            type='input',
            options=[
                'QC stock queue',
                'Inspections in progress',
                'Inspection history',
                'Change location',
                'Change inspection type',
                'Back',
            ],
        )
        if not scan or scan == 'Back':
            return
        scan = scan.strip()
        try:
            if scan == 'Change location':
                value = await client.handset_input(
                    'Scan QC location (blank searches all locations)', type='input', options=['Back']
                )
                if value is not None and value != 'Back':
                    location = value.strip()
                continue
            if scan == 'Change inspection type':
                types = await collection(client, '/inspections/types', {'filter[active]': 'true'})
                selected = await choose_row(
                    client, 'Inspection type', types, lambda row: f"{row['id']} · {row['name']}"
                )
                if selected:
                    kind = selected['id']
                continue
            if scan in ('Inspections in progress', 'Inspection history'):
                await open_queue(client, history=scan == 'Inspection history')
                continue
            if scan.upper().startswith('I:'):
                await call(client, int(scan[2:]))
                continue
            await open_stock(client, kind, location, '' if scan == 'QC stock queue' else scan)
        except (ValueError, aiohttp.ClientError, asyncio.TimeoutError) as exc:
            await client.handset_input(str(exc), type='buttons', options=['Back'])
