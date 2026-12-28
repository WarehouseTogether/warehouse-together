import React, { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../../gui/src/lib/api', () => ({
  getRecordData: vi.fn(),
  getPageConfig: vi.fn(),
  getTableData: vi.fn(),
  listTableViews: vi.fn(async () => ({ views: [], default_view_id: null, capabilities: { can_create_global: false } })),
  executePageButtonAction: vi.fn(),
  loadFormValues: vi.fn(async () => ({ values: {} })),
}))

import { executePageButtonAction, getPageConfig, getRecordData, getTableData } from '../../../gui/src/lib/api'
import { AppDialogs } from '../../../gui/src/components/core/AppDialogs'
import { HttpError } from '../../../gui/src/lib/http'
import { PageSystemProvider } from '../../../gui/src/providers/PageSystemProvider'
import RecordPage, { sectionParameters } from '../../../gui/src/modules/RecordPage'
import sectionCases from '../../fixtures/record_sections.json'

;(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true

const blocked = { source: 'record', field: 'blocked', op: 'not_empty' }
const page = {
  page: { id: 1, name: 'order', alias: 'Order', type: 'record', folder_id: 1 },
  version: { id: 1, version: '1' },
  config: {
    type: 'record',
    record: {
      title: 'Order {record.id}',
      not_found: 'This order does not exist.',
      refresh: 5,
      refresh_when: { source: 'record', field: 'moving', op: 'eq', value: true },
      fields: { status: { title: 'Status', sort_order: 2 }, customer: { title: 'Customer', sort_order: 1 } },
      steps: { field: 'status', items: [{ title: 'New', values: ['NEW'] }, { title: 'Picking', values: ['PICKING'] }, { title: 'Shipped', values: ['SHIPPED'] }] },
      buttons: {
        ship: {
          title: 'Ship', disabled_when: blocked, disabled_reason: '{record.blocked}',
          action: { type: 'operation', operation: 'orders.ship', selection: 'none', confirm: 'Ship {record.id}?' },
        },
      },
      sections: [
        { title: 'Lines', page: 'order_lines', parameters: { order: { type: 'url_param', value: 'order_id' } } },
        { title: 'Notes', page: 'order_notes', parameters: { order: { type: 'record_field', value: 'id' } } },
      ],
    },
  },
} as any
const tablePage = (name: string) => ({
  page: { id: 2, name, alias: name, type: 'Table', folder_id: 1 },
  version: { id: 1, version: '1' },
  config: {
    type: 'Table',
    elements: {
      table: {
        columns: { line: { title: 'Line', visible: true, sort_order: 1 } },
        buttons: {
          remove: {
            title: 'Remove', disabled_when: blocked, disabled_reason: '{record.blocked}',
            action: { type: 'operation', operation: 'orders.remove', selection: 'multiple' },
          },
        },
      },
    },
  },
}) as any

let record: any
let root: Root
let container: HTMLDivElement
let address: URLSearchParams

function Host() {
  const [params, setParams] = React.useState(address)
  address = params
  return <RecordPage pageName="order" pageConfig={page} urlParams={params} onParamsChange={setParams} />
}
const settle = () => act(async () => { for (let i = 0; i < 12; i += 1) await Promise.resolve() })
async function open(query = 'order_id=SO-1') {
  address = new URLSearchParams(query)
  await act(async () => root.render(<PageSystemProvider><Host /><AppDialogs /></PageSystemProvider>))
  await settle()
}
const button = (name: string) => [...document.querySelectorAll('button')].find(item => item.textContent?.trim() === name)
const tab = (name: string) => [...container.querySelectorAll<HTMLElement>('[role=tab]')].find(item => item.textContent === name)!
const press = async (item?: HTMLElement) => { await act(async () => item!.click()); await settle() }

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  record = { id: 'SO-1', status: 'PICKING', customer: '', blocked: '', moving: false }
  vi.mocked(getRecordData).mockReset().mockImplementation(async () => ({ record }))
  vi.mocked(getPageConfig).mockReset().mockImplementation(async (name: string) => tablePage(name))
  vi.mocked(getTableData).mockReset().mockResolvedValue({ draw: 1, recordsTotal: 1, recordsFiltered: 1, data: [{ line: 'L1' }] } as any)
  vi.mocked(executePageButtonAction).mockReset().mockResolvedValue({ success: true, message: 'Done.' } as any)
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
})
afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('section parameters shared contract', () => {
  for (const test of sectionCases) {
    it(test.name, () => {
      const section = { title: 'S', page: 's', parameters: test.parameters as any }
      expect(Object.fromEntries(sectionParameters(section, new URLSearchParams(test.params as any), test.record))).toEqual(test.result)
    })
  }
})

describe('record page', () => {
  it('shows the title, facts in order, progress and the first section', async () => {
    await open()
    expect(container.querySelector('h2')!.textContent).toBe('Order SO-1')
    expect([...container.querySelectorAll('dt')].map(item => item.textContent)).toEqual(['Customer', 'Status'])
    expect(container.querySelector('[data-record-field=customer] dd')!.textContent).toBe('—')
    expect(container.querySelector('[aria-current=step]')!.textContent).toBe('Picking')
    expect(tab('Lines').getAttribute('aria-selected')).toBe('true')
    const [name, sent] = vi.mocked(getTableData).mock.calls[0]
    expect([name, new URLSearchParams(sent as any).get('order')]).toEqual(['order_lines', 'SO-1'])
  })

  it('keeps the open tab in the address and moves between tabs with the arrow keys', async () => {
    await open('order_id=SO-1&tab=order_notes')
    expect(tab('Notes').getAttribute('aria-selected')).toBe('true')
    await act(async () => { tab('Notes').dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true })) })
    await settle()
    expect(address.toString()).toBe('order_id=SO-1&tab=order_lines')
    expect(tab('Lines').getAttribute('aria-selected')).toBe('true')
    // The tab is the browser's business, not the record's.
    for (const [, sent] of vi.mocked(getRecordData).mock.calls) expect(sent.has('tab')).toBe(false)
  })

  it('leaves out a section the user may not open and names one that fails', async () => {
    vi.mocked(getPageConfig).mockImplementation(async (name: string) => {
      if (name === 'order_lines') throw new HttpError(403, 'No access')
      throw new HttpError(404, 'Page not found')
    })
    await open()
    expect(container.querySelector('[role=tablist]')).toBeNull()
    expect(container.textContent).toContain('Cannot open Notes')
    expect(container.textContent).not.toContain('Lines')
  })

  it('says when there is no such record', async () => {
    record = null
    await open()
    expect(container.textContent).toContain('This order does not exist.')
    expect(getPageConfig).not.toHaveBeenCalled()
  })

  it('asks first, runs once and reloads the record and its section', async () => {
    await open()
    const reads = vi.mocked(getRecordData).mock.calls.length
    const lists = vi.mocked(getTableData).mock.calls.length
    await press(button('Ship'))
    expect(document.body.textContent).toContain('Ship SO-1?')
    expect(executePageButtonAction).not.toHaveBeenCalled()
    await press([...document.querySelectorAll<HTMLElement>('[role=dialog] button, [role=alertdialog] button')].find(item => item.textContent === 'Ship'))
    expect(executePageButtonAction).toHaveBeenCalledTimes(1)
    const [name, key, , sent] = vi.mocked(executePageButtonAction).mock.calls[0]
    expect([name, key, sent!.toString()]).toEqual(['order', 'ship', 'order_id=SO-1'])
    expect(vi.mocked(getRecordData).mock.calls.length).toBe(reads + 1)
    expect(vi.mocked(getTableData).mock.calls.length).toBe(lists + 1)
  })

  it('gives the record as the reason a button is off, here and in a section', async () => {
    record = { ...record, blocked: 'The order is on hold' }
    await open()
    for (const name of ['Ship', 'Remove']) {
      expect((button(name) as HTMLButtonElement).disabled).toBe(true)
      expect(button(name)!.title).toBe('The order is on hold')
    }
  })

  it('refreshes only while the record is moving, and reloads the list when something changed', async () => {
    vi.useFakeTimers()
    record = { ...record, moving: true }
    await open()
    const lists = vi.mocked(getTableData).mock.calls.length
    const tick = async () => { await act(async () => { await vi.advanceTimersByTimeAsync(5000) }); await settle() }
    await tick()
    expect(getRecordData).toHaveBeenCalledTimes(2)
    expect(vi.mocked(getTableData).mock.calls.length).toBe(lists)
    record = { ...record, status: 'SHIPPED', moving: false }
    await tick()
    expect(container.querySelector('[aria-current=step]')!.textContent).toBe('Shipped')
    expect(vi.mocked(getTableData).mock.calls.length).toBe(lists + 1)
    await tick()
    expect(getRecordData).toHaveBeenCalledTimes(3)
  })

  it('keeps what is on screen, marked as out of date, when a refresh fails', async () => {
    vi.useFakeTimers()
    record = { ...record, moving: true }
    await open()
    vi.mocked(getRecordData).mockRejectedValue(new Error('The server did not answer.'))
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    await settle()
    expect(container.querySelector('h2')!.textContent).toBe('Order SO-1')
    expect(container.querySelector('[role=alert]')!.textContent).toContain('may be out of date')
  })
})
