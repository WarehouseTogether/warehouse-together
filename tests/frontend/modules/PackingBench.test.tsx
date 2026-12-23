import React, { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
vi.mock('../../../gui/src/lib/http', () => ({ http: { get: vi.fn(), post: vi.fn() } }))
vi.mock('../../../gui/src/lib/api', () => ({ getNextSequenceValues: vi.fn(), findPrinterByCode: vi.fn(), renderLabelPage: vi.fn(), queuePrintJob: vi.fn() }))
vi.mock('../../../gui/src/lib/printReport', () => ({ printReportPage: vi.fn() }))
import { http } from '../../../gui/src/lib/http'
import { printReportPage } from '../../../gui/src/lib/printReport'
import { getNextSequenceValues, findPrinterByCode, renderLabelPage, queuePrintJob } from '../../../gui/src/lib/api'
import PackingBench from '../../../gui/src/modules/PackingBench'
;(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true
let root: Root, container: HTMLDivElement
const inventoryRow = (id: number, quantity = 1) => ({
  id, product_id: 'SKU', location_id: 'PACK_IN', container_id: 'TOTE', quantity,
  allocated_quantity: quantity, product: { id: 'SKU', description: 'Widget' },
  allocations: [{ id, orderline_id: 'LINE', order_id: 'ORDER', quantity, status: 'ALLOCATED' }],
})
let rows: ReturnType<typeof inventoryRow>[]
let cartonRows: ReturnType<typeof inventoryRow>[]
let sourceType: string | null
let closedCartons: any[]
async function relocate(url: string, body: any) {
  if (url.endsWith('/packing-completion')) {
    const cartonId = decodeURIComponent(url.split('/')[3])
    const existing = closedCartons.find(carton => carton.id === cartonId)
    if (existing) return { data: existing } as any
    for (const move of body.moves) await relocate(`/api/allocations/${move.allocation_id}/relocate`, {
      to_location_id: body.destination_id, to_container_id: cartonId, quantity: move.quantity,
    })
    const saved = { id: cartonId, packing_close: { request: body, order_ids: ['ORDER'] } }
    closedCartons.push(saved)
    return { data: saved } as any
  }
  const match = url.match(/allocations\/(\d+)\/relocate/)
  if (!match) return {} as any
  const allocationId = Number(match[1])
  const source = rows.find(row => row.allocations.some(alloc => alloc.id === allocationId))!
  const remainder = source.quantity - body.quantity
  rows = rows.filter(row => row !== source)
  if (remainder > 0) rows.push({ ...source, quantity: remainder, allocated_quantity: remainder,
    allocations: source.allocations.map(alloc => ({ ...alloc, id: 98 + allocationId, quantity: remainder })) })
  cartonRows.push({ ...source, quantity: body.quantity, allocated_quantity: body.quantity,
    allocations: source.allocations.map(alloc => ({ ...alloc, quantity: body.quantity })),
    container_id: body.to_container_id, location_id: body.to_location_id })
  return { move_result: { remaining_allocation_id: remainder > 0 ? 99 : null } } as any
}
beforeEach(() => {
  vi.resetAllMocks()
  localStorage.clear()
  closedCartons = []
  rows = [inventoryRow(1, 10)]
  cartonRows = []
  sourceType = 'tote'
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  vi.mocked(http.get).mockImplementation(async (url: string) => {
    if (url.startsWith('/api/containers?')) return { data: closedCartons } as any
    if (url.startsWith('/api/containers/')) return { data: { id: 'TOTE', type_id: sourceType, location_id: 'PACK_IN' } } as any
    if (url.startsWith('/api/products?')) return { data: [{ id: new URL(url, 'http://localhost').searchParams.get('filter[code]'), description: 'Widget' }] } as any
    if (url.startsWith('/api/orders/')) return { data: { orderlines: [{ id: 'LINE' }] } } as any
    if (url.startsWith('/api/inventory?')) {
      const params = new URL(url, 'http://localhost').searchParams
      const page = Number(params.get('page[number]'))
      const stock = params.get('filter[container_id]') === 'TOTE' ? rows : cartonRows
      return { data: stock.slice((page - 1) * 50, page * 50), meta: { page: { number: page, total_pages: Math.ceil(stock.length / 50) } } } as any
    }
    throw new Error(`Unexpected GET ${url}`)
  })
  vi.mocked(http.post).mockImplementation(relocate)
  let sequence = 0
  vi.mocked(getNextSequenceValues).mockImplementation(async () => ({ data: { formatted: [++sequence === 1 ? 'CARTON' : `CARTON-${sequence}`] } }) as any)
})
afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
})
async function render(defaultQuantity?: number, overrides: any = {}) {
  await act(async () => root.render(<PackingBench pageName="pack" pageConfig={{
    page: { id: 1, name: 'pack', alias: 'Pack', type: 'packing' },
    config: { packing_config: {
      movement: { pack_to_location_id: 'SHIP' },
      confirmation: { mode: 'auto_full', qty: { mode: 'auto', default: defaultQuantity } },
      post_carton_close: { destination: { mode: 'confirm_only', default_location_id: 'SHIP' } },
      ...overrides,
      cartons: { carton_id: { mode: 'sequence_or_scan', sequence_code: 'PACK' }, ...overrides.cartons },
    } as any },
  }} />))
}
async function fill(input: HTMLInputElement, value: string) {
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, value)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
}
async function enter(input: HTMLInputElement) {
  await act(async () => input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })))
}
async function scan(code: string) {
  const input = container.querySelector('input[placeholder]') as HTMLInputElement
  await fill(input, code)
  await enter(input)
}
async function click(text: string) {
  const button = [...container.querySelectorAll('button')].find(b => b.textContent?.trim() === text)!
  expect(button).toBeTruthy()
  await act(async () => button.click())
}
function expectClose(id: number, quantity: number, cartonId = 'CARTON') {
  expect(http.post).toHaveBeenCalledWith(`/api/containers/${encodeURIComponent(cartonId)}/packing-completion`, expect.objectContaining({
    source_container_id: 'TOTE', destination_id: 'SHIP',
    moves: expect.arrayContaining([{ allocation_id: id, quantity }]),
  }))
}
it('moves the edited quantity and packs the split remainder into the next carton', async () => {
  await render()
  await scan('TOTE')
  await scan('SKU')
  await click('×10')
  const edit = container.querySelector('input[type="number"]') as HTMLInputElement
  await fill(edit, '5')
  await enter(edit)
  await click('Complete Carton')
  expectClose(1, 5, 'CARTON')
  await scan('SKU')
  await click('Complete Carton')
  expectClose(99, 5, 'CARTON-2')
})
it('includes the 51st receipt layer in the packing workload and movement', async () => {
  rows = Array.from({ length: 51 }, (_, index) => inventoryRow(index + 1))
  await render()
  await scan('TOTE')
  expect(http.get).toHaveBeenCalledWith(expect.stringContaining('page[number]=2'))
  await scan('SKU')
  await click('Complete Carton')
  expect(vi.mocked(http.post).mock.calls.filter(([url]) => url.endsWith('/packing-completion'))).toHaveLength(1)
  expect(vi.mocked(http.post).mock.calls[0][1].moves).toHaveLength(51)
})
it('asks which product was scanned before staging an ambiguous code', async () => {
  await render()
  await scan('TOTE')
  vi.mocked(http.get).mockResolvedValueOnce({ data: [{ id: 'OTHER', description: 'Other item' }, { id: 'SKU', description: 'Widget' }] })
  await scan('SHARED')
  expect(container.querySelector('[role="dialog"]')?.textContent).toContain('Multiple products match')
  expect(container.textContent).not.toContain('1 item(s) staged')
  await click('SKU — Widget')
  expect(container.textContent).toContain('1 item(s) staged')
})

it('moves repeated staged scans of one allocation together before following the remainder', async () => {
  await render(2)
  await scan('TOTE')
  await scan('SKU')
  await scan('SKU')
  await click('Complete Carton')
  expectClose(1, 4)
  expect(vi.mocked(http.post).mock.calls).toHaveLength(1)
  await scan('SKU')
  await click('Complete Carton')
  expectClose(99, 2, 'CARTON-2')
})

it('retains one close identity across a failed request and browser restart', async () => {
  vi.mocked(http.post).mockRejectedValue(new Error('Network interrupted'))
  await render()
  await scan('TOTE')
  await scan('SKU')
  await click('Complete Carton')
  expect(container.textContent).toContain('Carton CARTON: close not confirmed')
  expect(rows[0].quantity).toBe(10)
  const request = vi.mocked(http.post).mock.calls[0]
  await act(async () => root.unmount())
  root = createRoot(container)
  await render()
  vi.mocked(http.post).mockImplementation(relocate)
  await click('Retry Carton')
  expect(vi.mocked(http.post).mock.calls[1]).toEqual(request)
  expect(getNextSequenceValues).toHaveBeenCalledTimes(1)
  expect(container.textContent).toContain('Packing Complete!')
  expect(container.textContent).toContain('CARTON')
  expect(localStorage.getItem('packing_close_pack')).toBeNull()
})

it('replays an atomic close after response loss without creating another carton', async () => {
  vi.mocked(http.post).mockImplementationOnce(async (url, body) => {
    await relocate(url, body)
    throw new Error('Response lost')
  })
  await render(5)
  await scan('TOTE')
  await scan('SKU')
  await click('Complete Carton')
  await click('Retry Carton')
  expect(closedCartons).toHaveLength(1)
  expect(cartonRows.reduce((sum, row) => sum + row.quantity, 0)).toBe(5)
  expect(getNextSequenceValues).toHaveBeenCalledTimes(1)
  await scan('SKU')
  await click('Complete Carton')
  expectClose(99, 5, 'CARTON-2')
})

it('recovers closed carton IDs from an empty tote on another session', async () => {
  await render()
  await scan('TOTE')
  await scan('SKU')
  await click('Complete Carton')
  await click('Pack Next Tote')
  await scan('TOTE')
  expect(container.textContent).toContain('Closed cartons')
  expect(container.textContent).toContain('CARTON')
  expect(container.textContent).not.toContain('is empty')
})

it('keeps a closed carton visible on print failure and retries only the label', async () => {
  vi.mocked(findPrinterByCode).mockResolvedValue({ id: 1 } as any)
  vi.mocked(renderLabelPage).mockResolvedValue({ zpl: '^XA^XZ' } as any)
  vi.mocked(queuePrintJob).mockRejectedValueOnce(new Error('Printer unavailable')).mockResolvedValue({} as any)
  await render(undefined, {
    context: { printer: { mode: 'scan_label_printer', defaults: { label_printer_code: 'LABEL' } } },
    post_carton_close: { destination: { mode: 'confirm_only', default_location_id: 'SHIP' },
      printing: { label: { enabled: true, page_name: 'carton_label' } } },
  })
  await scan('TOTE')
  await scan('SKU')
  await click('Complete Carton')
  expect(container.textContent).toContain('label printing was not confirmed')
  expect(container.textContent).toContain('Carton CARTON is closed')
  await click('Retry Carton')
  expect(http.post).toHaveBeenCalledTimes(1)
  expect(queuePrintJob).toHaveBeenCalledTimes(2)
  expect(container.textContent).toContain('Print label for CARTON')
})

it('prints one delivery note per carton, and a failed print keeps the carton closed', async () => {
  vi.mocked(printReportPage).mockRejectedValueOnce(new Error('No printer')).mockResolvedValue()
  await render(undefined, {
    post_carton_close: { destination: { mode: 'confirm_only', default_location_id: 'SHIP' },
      printing: { packing_slip: { enabled: true } } },
  })
  await scan('TOTE')
  await scan('SKU')
  await click('Complete Carton')
  expect(container.textContent).toContain('its delivery note did not print. No printer')
  expect(http.post).toHaveBeenCalledTimes(1)
  await click('Print delivery note for CARTON')
  const [page, params] = vi.mocked(printReportPage).mock.calls[1]
  expect(page).toBe('packing_slip')
  expect(Object.fromEntries(params)).toEqual({ order_id: 'ORDER', container_id: 'CARTON' })
  expect(container.textContent).not.toContain('did not print')
})

it('blocks completion until an outstanding product scan finishes', async () => {
  await render(2)
  await scan('TOTE')
  await scan('SKU')
  let resolveProduct!: (value: any) => void
  vi.mocked(http.get).mockImplementationOnce(() => new Promise(resolve => { resolveProduct = resolve }))
  const input = container.querySelector('input[placeholder]') as HTMLInputElement
  await fill(input, 'SKU')
  await enter(input)
  const complete = [...container.querySelectorAll('button')].find(b => b.textContent?.trim() === 'Complete Carton')!
  expect(complete.disabled).toBe(true)
  await act(async () => resolveProduct({ data: [{ id: 'SKU', description: 'Widget' }] }))
  expect(complete.disabled).toBe(false)
  await click('Complete Carton')
  expectClose(1, 4, 'CARTON')
})


it('requires the actual carton barcode in scan-only mode before any creation or movement', async () => {
  await render(undefined, { cartons: { carton_id: { mode: 'scan_only' } } })
  await scan('TOTE')
  await scan('SKU')
  await click('Complete Carton')
  expect(container.querySelector('input[placeholder="Scan carton barcode"]')).toBeTruthy()
  expect(http.post).not.toHaveBeenCalled()
  expect(getNextSequenceValues).not.toHaveBeenCalled()
  await scan('TOTE')
  expect(container.textContent).toContain('Scan a new carton')
  expect(http.post).not.toHaveBeenCalled()
  await scan('PHYSICAL-CARTON')
  expect(http.post).toHaveBeenCalledWith('/api/containers/PHYSICAL-CARTON/packing-completion', expect.objectContaining({ type_id: 'carton' }))
  expectClose(1, 10, 'PHYSICAL-CARTON')
})

it('can cancel a carton scan and return to staging without moving stock', async () => {
  await render(undefined, { cartons: { carton_id: { mode: 'scan_only' } } })
  await scan('TOTE')
  await scan('SKU')
  await click('Complete Carton')
  expect((container.querySelector('[title="Click to edit quantity"]') as HTMLButtonElement).disabled).toBe(true)
  await click('Cancel carton scan')
  expect((container.querySelector('[title="Click to edit quantity"]') as HTMLButtonElement).disabled).toBe(false)
  expect(http.post).not.toHaveBeenCalled()
})

it.each([
  ['tote', true, false], ['PALLET', true, true], [null, true, true], [null, false, false], ['PALLET', false, true],
])('keeps explicit source type restrictions with type %s, allow-null %s', async (type, allowNull, accepted) => {
  sourceType = type as string | null
  await render(undefined, { source: { allowed_container_type_ids: ['PALLET'], allow_null_container_type: allowNull } })
  await scan('TOTE')
  if (accepted) {
    await scan('SKU')
    await click('Complete Carton')
    expect(http.post).toHaveBeenCalledWith('/api/containers/CARTON/packing-completion', expect.anything())
  } else {
    expect(container.textContent).toContain('not allowed for packing')
    expect(http.post).not.toHaveBeenCalled()
  }
})

it('single-carton mode rejects partial closure and completes all contents in one carton', async () => {
  await render(5, { cartons: { multi_carton: false } })
  await scan('TOTE')
  await scan('SKU')
  await click('Complete Carton')
  expect(container.textContent).toContain('Single-carton packing requires all tote contents')
  expect(http.post).not.toHaveBeenCalled()
  expect(getNextSequenceValues).not.toHaveBeenCalled()
  await scan('SKU')
  await click('Complete Carton')
  expect(vi.mocked(http.post).mock.calls.filter(([url]) => url.endsWith('/packing-completion'))).toHaveLength(1)
  expectClose(1, 10, 'CARTON')
  expect(container.textContent).toContain('Packing Complete!')
})

it.each(['scan_location', 'scan_location_or_confirm'])('partial single-carton rejection keeps product scanning available with %s', async (mode) => {
  await render(5, {
    cartons: { multi_carton: false },
    post_carton_close: { destination: { mode } },
  })
  await scan('TOTE')
  await scan('SKU')
  await click('Complete Carton')
  expect(container.textContent).toContain('Single-carton packing requires all tote contents')
  expect(http.post).not.toHaveBeenCalled()
  await scan('SKU')
  expect([...container.querySelectorAll('button')].filter(b => b.textContent?.trim() === '×5')).toHaveLength(2)
  expect(container.textContent).not.toContain('Location not found')
})

function mixedRows() {
  rows = [inventoryRow(1, 5), { ...inventoryRow(2, 5), product_id: 'SKU2', product: { id: 'SKU2', description: 'Other Widget' },
    allocations: [{ id: 2, orderline_id: 'LINE2', order_id: 'OTHER-ORDER', quantity: 5, status: 'ALLOCATED' }] }]
}

it('blocks switching orders until the staged carton is closed, including auto-completion', async () => {
  mixedRows()
  vi.mocked(getNextSequenceValues).mockResolvedValueOnce({ data: { formatted: ['A-CARTON'] } } as any)
    .mockResolvedValueOnce({ data: { formatted: ['B-CARTON'] } } as any)
  await render(undefined, { mixed_tote_packing: { enabled: true, quantity_mode: 'prompt', auto_complete_single_line_orders: true } })
  await scan('TOTE')
  await scan('SKU')
  await fill(container.querySelector('input[type="number"]') as HTMLInputElement, '2')
  await click('Confirm')
  await scan('SKU2')
  expect(container.textContent).toContain('Complete the current carton before packing a different order')
  expect(container.querySelector('input[type="number"]')).toBeNull()
  expect(http.post).not.toHaveBeenCalled()
  await click('Complete Carton')
  await scan('SKU2')
  await click('Confirm')
  expectClose(1, 2, 'A-CARTON')
  expectClose(2, 5, 'B-CARTON')
  expect(cartonRows.filter(row => row.container_id === 'B-CARTON').map(row => row.allocations[0].order_id)).toEqual(['OTHER-ORDER'])
})

it('rejects a mixed-order tote when single-carton mode cannot separate the orders', async () => {
  mixedRows()
  await render(undefined, { cartons: { multi_carton: false }, mixed_tote_packing: { enabled: true } })
  await scan('TOTE')
  expect(container.textContent).toContain('This tote needs separate cartons for its orders')
  expect(http.post).not.toHaveBeenCalled()
})

// ---------------------------------------------------------------------------
// Serials at carton close
// ---------------------------------------------------------------------------

const serialRow = (id: number, quantity: number, mode: string, serial: string | null = null) => ({
  ...inventoryRow(id, quantity), serial_number: serial,
  product: { id: 'SKU', description: 'Widget', serial_capture: mode },
})
const rejected = (status: number, message: string, entries?: any[]) =>
  Object.assign(new Error(message), {
    status,
    data: entries ? { code: status, message, errors: { serial_numbers: entries } } : { code: status, message },
  })
const blocked = (serial: string, status = 'UNKNOWN') => rejected(
  422, `Serial ${serial} is ${status.toLowerCase()}, not in the warehouse; a supervisor can override`,
  [{ index: 0, serial, move_index: 0, allocation_id: 1, code: 'SERIAL_OVERRIDE_REQUIRED', status,
    message: `Serial ${serial} is ${status.toLowerCase()}, not in the warehouse; a supervisor can override` }],
)
function input(label: string) {
  return container.querySelector(`input[aria-label="${label}"]`) as HTMLInputElement
}
async function scanSerial(serial: string, label = 'Serial number') {
  await fill(input(label), serial)
  await enter(input(label))
}
function closeBodies() {
  return vi.mocked(http.post).mock.calls.filter(([url]) => url.endsWith('/packing-completion')).map(([, body]) => body as any)
}

it('scans one serial per unit before staging, with undo and a local repeat check', async () => {
  rows = [serialRow(1, 10, 'OUT') as any]
  await render(2)
  await scan('TOTE')
  await scan('SKU')
  expect(container.textContent).toContain('Scan serial 1 of 2 for Widget')
  expect(container.textContent).not.toContain('1 item(s) staged')
  await scanSerial('S1')
  await scanSerial('s1')
  expect(container.textContent).toContain('Serial s1 has already been scanned')
  await scanSerial('WRONG')
  expect(container.textContent).toContain('1 item(s) staged')
  await scan('SKU')
  await scanSerial('s1')
  expect(container.textContent).toContain('Serial s1 has already been scanned')
  await scanSerial('S3')
  await click('Undo last')
  await scanSerial('S4')
  await scanSerial('S5')
  await click('Complete Carton')
  expect(closeBodies()[0].moves).toEqual([
    { allocation_id: 1, quantity: 4, serial_numbers: ['S1', 'WRONG', 'S4', 'S5'] },
  ])
})

it('splits scans across allocations and skips units already on a serial line', async () => {
  rows = [serialRow(1, 1, 'FULL', 'KNOWN-1'), serialRow(2, 2, 'FULL')] as any
  await render()
  await scan('TOTE')
  await scan('SKU')
  expect(container.textContent).toContain('Scan serial 1 of 2')
  await scanSerial('N1')
  await scanSerial('N2')
  await click('Complete Carton')
  expect(closeBodies()[0].moves).toEqual([
    { allocation_id: 1, quantity: 1 },
    { allocation_id: 2, quantity: 2, serial_numbers: ['N1', 'N2'] },
  ])
  expect(closeBodies()[0]).not.toHaveProperty('serial_override')
})

it('sends no serials for products that do not record them at packing', async () => {
  rows = [serialRow(1, 3, 'IN') as any]
  await render()
  await scan('TOTE')
  await scan('SKU')
  expect(input('Serial number')).toBeNull()
  await click('Complete Carton')
  expect(closeBodies()[0].moves).toEqual([{ allocation_id: 1, quantity: 3 }])
})

it('keeps the scans of a serialised item when its quantity is edited', async () => {
  rows = [serialRow(1, 2, 'OUT') as any]
  await render(1)
  await scan('TOTE')
  await scan('SKU')
  await scanSerial('S1')
  await click('×1')
  const edit = container.querySelector('input[type="number"]') as HTMLInputElement
  await fill(edit, '2')
  await enter(edit)
  expect(container.textContent).toContain('pack it again to change the quantity')
  expect(container.textContent).toContain('×1')
})

it('rescans a rejected serial and retries the same carton', async () => {
  rows = [serialRow(1, 2, 'IN_OUT') as any]
  vi.mocked(http.post).mockRejectedValueOnce(rejected(422, 'Serial S2 is already on hand for product SKU'))
  await render()
  await scan('TOTE')
  await scan('SKU')
  await scanSerial('S1')
  await scanSerial('S2')
  await click('Complete Carton')
  expect(container.querySelector('[aria-label="Serial problem"]')?.textContent).toContain('Serial S2 is already on hand')
  expect(container.textContent).toContain('Rescan the unit labelled S2')
  await scanSerial('s1', 'Replacement serial')
  expect(container.textContent).toContain('Serial s1 has already been scanned')
  await scanSerial('S9', 'Replacement serial')
  const bodies = closeBodies()
  expect(bodies).toHaveLength(2)
  expect(bodies[1].moves).toEqual([{ allocation_id: 1, quantity: 2, serial_numbers: ['S1', 'S9'] }])
  expect(vi.mocked(http.post).mock.calls[1][0]).toBe('/api/containers/CARTON/packing-completion')
  expect(getNextSequenceValues).toHaveBeenCalledTimes(1)
  expect(container.textContent).toContain('Packing Complete!')
})

it('finds an unreadable scan through the serial lookup when the message names none', async () => {
  rows = [serialRow(1, 2, 'OUT') as any]
  const get = vi.mocked(http.get).getMockImplementation()!
  vi.mocked(http.get).mockImplementation(async (url: string) => {
    if (url.startsWith('/api/serials/')) {
      if (url.endsWith('/TOO-LONG')) throw rejected(422, 'Validation failed')
      return { data: { status: 'UNKNOWN' } } as any
    }
    return get(url)
  })
  vi.mocked(http.post).mockRejectedValueOnce(rejected(422, 'Serial number is longer than 50 characters; scan the serial on its own'))
  await render()
  await scan('TOTE')
  await scan('SKU')
  await scanSerial('GOOD')
  await scanSerial('TOO-LONG')
  await click('Complete Carton')
  expect(http.get).toHaveBeenCalledWith('/api/serials/SKU/GOOD')
  expect(container.textContent).toContain('Rescan the unit labelled TOO-LONG')
  await scanSerial('SHORT', 'Replacement serial')
  expect(closeBodies()[1].moves[0].serial_numbers).toEqual(['GOOD', 'SHORT'])
})

it('offers a supervisor override when an IN_OUT serial is blocked', async () => {
  rows = [serialRow(1, 1, 'IN_OUT') as any]
  vi.mocked(http.post).mockRejectedValueOnce(blocked('X1'))
  await render()
  await scan('TOTE')
  await scan('SKU')
  await scanSerial('X1')
  await click('Complete Carton')
  expect(container.textContent).toContain('a supervisor can override')
  await click('Supervisor override')
  expect(container.textContent).toContain('Enter the reason for the override')
  await fill(input('Override reason'), 'Label checked by hand')
  await click('Supervisor override')
  const bodies = closeBodies()
  expect(bodies[1]).toEqual({ ...bodies[0], serial_override: { reason: 'Label checked by hand' } })
  expect(container.textContent).toContain('Packing Complete!')
})

it('shows a refused override and lets the operator rescan instead', async () => {
  rows = [serialRow(1, 1, 'IN_OUT') as any]
  vi.mocked(http.post)
    .mockRejectedValueOnce(blocked('X1', 'SHIPPED'))
    .mockRejectedValueOnce(rejected(403, 'A supervisor is required to override a serial block'))
  await render()
  await scan('TOTE')
  await scan('SKU')
  await scanSerial('X1')
  await click('Complete Carton')
  await fill(input('Override reason'), 'Trust me')
  await click('Supervisor override')
  expect(container.textContent).toContain('Supervisor override refused: A supervisor is required to override a serial block')
  expect(JSON.parse(localStorage.getItem('packing_close_pack')!).pending.serialOverride).toBeUndefined()
  await click('Back to carton')
  expect(container.querySelector('[aria-label="Serial problem"]')).toBeNull()
  expect(localStorage.getItem('packing_close_pack')).toBeNull()
  expect(container.textContent).toContain('1 item(s) staged')
})

it('shows serial warnings without blocking the close', async () => {
  rows = [serialRow(1, 1, 'IN_OUT') as any]
  vi.mocked(http.post).mockImplementationOnce(async (url, body) => {
    const result: any = await relocate(url, body)
    result.data.packing_close.serial_warnings = [
      { serial_number: 'W1', message: 'Some stock on hand has no recorded serial; serial accepted' },
    ]
    return result
  })
  await render()
  await scan('TOTE')
  await scan('SKU')
  await scanSerial('W1')
  await click('Complete Carton')
  expect(container.textContent).toContain('Packing Complete!')
  expect(container.querySelector('[aria-label="Serial warnings"]')?.textContent).toContain(
    'Serial W1: Some stock on hand has no recorded serial; serial accepted'
  )
})

it('uses the structured entry to pick the scan, whatever the message names', async () => {
  rows = [serialRow(1, 2, 'OUT'), serialRow(2, 1, 'OUT')] as any
  vi.mocked(http.post).mockRejectedValueOnce(rejected(422, 'Serial A1 is already on hand for product SKU', [
    { index: 0, serial: 'B1', move_index: 1, allocation_id: 2, message: 'Serial B1 is already on hand for product SKU' },
  ]))
  await render()
  await scan('TOTE')
  await scan('SKU')
  await scanSerial('A1')
  await scanSerial('A2')
  await scanSerial('B1')
  await click('Complete Carton')
  expect(container.textContent).toContain('Rescan the unit labelled B1')
  expect(http.get).not.toHaveBeenCalledWith(expect.stringContaining('/api/serials/'))
  await scanSerial('B2', 'Replacement serial')
  expect(closeBodies()[1].moves).toEqual([
    { allocation_id: 1, quantity: 2, serial_numbers: ['A1', 'A2'] },
    { allocation_id: 2, quantity: 1, serial_numbers: ['B2'] },
  ])
})

it('sends the operator back to scan every serial again for a whole-move rejection', async () => {
  rows = [serialRow(1, 2, 'OUT') as any]
  vi.mocked(http.post).mockRejectedValueOnce(rejected(422, 'Scan one serial per unit: expected 2, got 1', [
    { index: null, serial: null, move_index: 0, allocation_id: 1, message: 'Scan one serial per unit: expected 2, got 1' },
  ]))
  await render()
  await scan('TOTE')
  await scan('SKU')
  await scanSerial('A1')
  await scanSerial('A2')
  await click('Complete Carton')
  expect(container.querySelector('[aria-label="Serial problem"]')).toBeNull()
  expect(container.textContent).toContain('Scan one serial per unit: expected 2, got 1. Pack Widget again to scan its serials.')
  expect(container.textContent).toContain('0 item(s) staged')
  expect(localStorage.getItem('packing_close_pack')).toBeNull()
  await scan('SKU')
  expect(container.textContent).toContain('Scan serial 1 of 2 for Widget')
  await scanSerial('C1')
  await scanSerial('C2')
  await click('Complete Carton')
  expect(closeBodies()[1].moves).toEqual([{ allocation_id: 1, quantity: 2, serial_numbers: ['C1', 'C2'] }])
  expect(vi.mocked(http.post).mock.calls[1][0]).not.toBe(vi.mocked(http.post).mock.calls[0][0])
})

it('offers the override only for entries coded SERIAL_OVERRIDE_REQUIRED', async () => {
  rows = [serialRow(1, 1, 'IN_OUT') as any]
  vi.mocked(http.post).mockRejectedValueOnce(rejected(422, 'Serial X1 is unknown, not in the warehouse; a supervisor can override', [
    { index: 0, serial: 'X1', move_index: 0, allocation_id: 1, message: 'Serial X1 is already on hand' },
  ]))
  await render()
  await scan('TOTE')
  await scan('SKU')
  await scanSerial('X1')
  await click('Complete Carton')
  expect(container.textContent).toContain('Rescan the unit labelled X1')
  expect(input('Override reason')).toBeNull()
})

it('finds the move by allocation_id even if move_index follows allocation-id order', async () => {
  // Staged and sent as allocation 5 then 2; a server sorting by allocation id reports move_index 0 for 2.
  rows = [serialRow(5, 1, 'OUT'), serialRow(2, 1, 'OUT')] as any
  vi.mocked(http.post).mockRejectedValueOnce(rejected(422, 'Serial B1 is already on hand for product SKU', [
    { index: 0, serial: null, move_index: 0, allocation_id: 2, message: 'Serial B1 is already on hand for product SKU' },
  ]))
  await render()
  await scan('TOTE')
  await scan('SKU')
  await scanSerial('A1')
  await scanSerial('B1')
  expect(closeBodies()).toHaveLength(0)
  await click('Complete Carton')
  expect(closeBodies()[0].moves.map((move: any) => move.allocation_id)).toEqual([5, 2])
  expect(container.textContent).toContain('Rescan the unit labelled B1')
  await scanSerial('B2', 'Replacement serial')
  expect(closeBodies()[1].moves).toEqual([
    { allocation_id: 5, quantity: 1, serial_numbers: ['A1'] },
    { allocation_id: 2, quantity: 1, serial_numbers: ['B2'] },
  ])
})
