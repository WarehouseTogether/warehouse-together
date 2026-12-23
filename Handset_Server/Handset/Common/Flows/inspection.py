"""Resume the same server-side inspection used by the desktop screen."""

import asyncio
import aiohttp
from Handset_Server.diagnostic_http import handset_session
from uuid import uuid4
from urllib.parse import urlencode
from runtime_config import API_BASE_URL
from Handset.Common.Flows._api import build_headers, response_error


async def request(client, method, path, payload=None):
    return (await request_resource(client, method, f'/inspections{path}', payload))['data']


async def request_resource(client, method, path, payload=None):
    async with handset_session(
        headers=build_headers(client, include_content_type=True), timeout=aiohttp.ClientTimeout(total=30)
    ) as session:
        async with session.request(method, f'{API_BASE_URL}{path}', json=payload) as response:
            if response.status >= 400:
                raise ValueError(await response_error(response))
            return await response.json()


async def collection(client, resource, filters):
    """Follow the generic collection pagination without dropping later stock layers."""
    rows, page = [], 1
    while True:
        params = {**filters, 'page[number]': page, 'page[size]': 500}
        response = await request_resource(client, 'GET', resource + '?' + urlencode(params))
        rows.extend(response['data'])
        if page >= response['meta']['page']['total_pages']:
            return rows
        page += 1


def subject_summary(subject):
    """Identify the exact stock layer before recording any inspection action."""
    lines = [
        f"Product: {subject['product_id']}",
        f"Quantity: {subject['quantity']} {subject.get('base_uom_code') or 'base units'}",
        f"Owner: {subject.get('owner_id') or '—'}",
        f"Location: {subject.get('location_id') or '—'}",
        f"Container: {subject.get('container_id') or 'Loose stock'}",
    ]
    for key, label in [
        ('receipt_id', 'Receipt'),
        ('lot_code', 'Lot'),
        ('expiry_date', 'Expiry'),
        ('condition_code', 'Condition'),
    ]:
        if subject.get(key) is not None:
            lines.append(f'{label}: {subject[key]}')
    return '\n'.join(lines)


async def saved_progress(client, state):
    steps = {s['step_code']: s['label'] for s in state['profile']['steps']}
    lines = []
    for result in state.get('results', []):
        value = result.get('result') or {}
        detail = (
            value.get('answer')
            if 'answer' in value
            else (value.get('outcome') or value.get('location_id') or value.get('condition_code') or '')
        )
        lines.append(f"{steps.get(result['step_code'], result['step_code'])}: {result['status']} · {detail}")
        if result.get('completed_at'):
            lines.append(
                f"{result['completed_at']} · {result.get('channel') or ''} · User {result.get('completed_by')}"
            )
        if result.get('last_error'):
            lines.append(result['last_error'])
    await client.handset_input('\n\n'.join(lines) or 'No saved results yet.', type='buttons', options=['Back'])


async def inspection_options(client, state):
    """Return refreshed state, or None when the operator leaves saved work."""
    while True:
        choice = await client.handset_input(
            f"Inspection #{state['id']} · {state['status']}\n{subject_summary(state['subject'])}",
            type='buttons',
            options=['Back', 'Saved progress', 'Reload progress', 'Cancel inspection', 'Leave inspection'],
        )
        if choice is None or choice == 'Leave inspection':
            return None
        if choice == 'Back':
            return state
        if choice == 'Saved progress':
            await saved_progress(client, state)
        elif choice == 'Reload progress':
            return await request(client, 'GET', f"/{state['id']}")
        elif choice == 'Cancel inspection':
            reason = await client.handset_input('Cancellation reason (required)', type='input', options=['Back'])
            if reason is None or reason == 'Back':
                continue
            if not reason.strip():
                await client.handset_input('A cancellation reason is required.', type='buttons', options=['Back'])
                continue
            confirm = await client.handset_input(
                'Cancel this inspection? Completed movements and condition changes are retained.\n'
                f'Reason: {reason.strip()}',
                type='buttons',
                options=['Cancel inspection', 'Back'],
            )
            if confirm == 'Cancel inspection':
                try:
                    return await request(
                        client,
                        'POST',
                        f"/{state['id']}/cancel",
                        {
                            'revision': state['revision'],
                            'reason': reason.strip(),
                        },
                    )
                except (ValueError, aiohttp.ClientError, asyncio.TimeoutError) as exc:
                    # Cancellation is revision guarded. Read before allowing another attempt,
                    # including when the response was lost after the server committed it.
                    await client.handset_input(str(exc), type='buttons', options=['Reload progress'])
                    return await request(client, 'GET', f"/{state['id']}")


async def call(client, inspection_id):
    state = await request(client, 'GET', f'/{inspection_id}')
    while state['status'] in ('PENDING', 'IN_PROGRESS'):
        step = state.get('current_step')
        if not step and not state.get('can_finish'):
            choice = await client.handset_input(
                'No outcome applies. Ask a supervisor to review this inspection.',
                type='buttons',
                options=['Inspection options', 'Back'],
            )
            if choice != 'Inspection options':
                return
            state = await inspection_options(client, state)
            if state is None:
                return
            continue
        payload = {
            'revision': state['revision'],
            'step_code': step['step_code'] if step else '__finish__',
            'request_key': str(uuid4()),
        }
        subject = state['subject']
        await client.title(f"Inspect {subject['product_id']} · {subject['quantity']}")
        context = f"Inspection #{inspection_id}\n{subject_summary(subject)}\n\n"
        # Profiles may use any choice text, including our normal menu label.
        menu_option = 'Inspection options'
        if step:
            cfg = step['configuration']
            while menu_option in cfg.get('options', []):
                menu_option += '…'
            steps = state.get('profile', {}).get('steps', [])
            position = next((i for i, s in enumerate(steps, 1) if s['step_code'] == step['step_code']), None)
            if position:
                context += f"Step {position} of {len(steps)}\n"
            label = context + step['label']
            if cfg.get('help'):
                label += f"\n{cfg['help']}"
            if step['step_type'] == 'QUESTION':
                kind = cfg['answer_type']
                skip_option = 'Skip question'
                while skip_option in cfg.get('options', []):
                    skip_option += '…'
                extra = ([skip_option] if not cfg.get('required', True) else []) + [menu_option]
                if kind in ('boolean', 'choice'):
                    options = ['Yes', 'No'] if kind == 'boolean' else cfg['options']
                    value = await client.handset_input(label, type='buttons', options=options + extra)
                    if value is None:
                        return
                    if value not in options + extra:
                        continue
                    payload['answer'] = value == 'Yes' if kind == 'boolean' else value
                else:
                    fields = (
                        {'input_type': 'number', 'input_mode': 'decimal', 'input_suffix': cfg.get('unit')}
                        if kind == 'number'
                        else {}
                    )
                    value = await client.handset_input(label, type='input', options=extra, **fields)
                    if value is None:
                        return
                    payload['answer'] = value
                if not cfg.get('required', True) and value == skip_option:
                    payload['answer'] = None
            elif cfg.get('action') == 'MOVE_STOCK':
                value = await client.handset_input(
                    label + f"\nMove only these {subject['quantity']} units to {cfg['location_id']}. "
                    'Remove the selected goods from their container and place them as loose stock. Scan destination.',
                    type='input',
                    options=[menu_option],
                )
                if value is None:
                    return
                payload['confirm_location'] = value
            else:
                if cfg.get('action') == 'SET_CONDITION':
                    label += f"\nSet stock condition to {cfg['condition_code']}"
                elif cfg.get('action') == 'SET_OUTCOME':
                    label += f"\nRecord outcome: {cfg['outcome']}"
                value = await client.handset_input(label, type='buttons', options=['Continue', menu_option, 'Back'])
                if value not in ('Continue', menu_option):
                    return
        else:
            value = await client.handset_input(
                context + f"Finish inspection: {state['outcome']}",
                type='buttons',
                options=['Finish', menu_option, 'Back'],
            )
            if value not in ('Finish', menu_option):
                return
        if value == menu_option:
            state = await inspection_options(client, state)
            if state is None:
                return
            continue
        while True:
            try:
                state = await request(client, 'POST', f'/{inspection_id}/steps', payload)
                break
            except (ValueError, aiohttp.ClientError, asyncio.TimeoutError) as exc:
                choice = await client.handset_input(
                    f'{exc}\nReload to review saved progress or change an unsaved answer.',
                    type='buttons',
                    options=['Retry', 'Reload', 'Back'],
                )
                if choice == 'Back' or choice is None:
                    return
                if choice == 'Reload':
                    state = await request(client, 'GET', f'/{inspection_id}')
                    break
                # Retry sends exactly the same key and payload after uncertain delivery.
    summary = f"Inspection #{inspection_id} {state['status']}: {state.get('outcome') or ''}"
    if state.get('subject'):
        summary += '\n' + subject_summary(state['subject'])
        if state['subject'].get('cancellation_reason'):
            summary += f"\nCancellation reason: {state['subject']['cancellation_reason']}"
    while (
        await client.handset_input(
            summary,
            type='buttons',
            options=['Done', 'Saved progress'],
        )
        == 'Saved progress'
    ):
        await saved_progress(client, state)


async def after_receipt(client, response):
    """Receipt is already acknowledged. Inspection errors must never retry receiving."""
    try:
        for receipt in response.get('data', []):
            inspections = await collection(client, '/inspections', {'filter[receipt_id]': receipt['id']})
            for inspection in inspections:
                if inspection['status'] in ('PENDING', 'IN_PROGRESS'):
                    await call(client, inspection['id'])
    except (ValueError, aiohttp.ClientError, asyncio.TimeoutError) as exc:
        await client.alert(f'Receipt is confirmed. Resume inspection from QC: {exc}')
