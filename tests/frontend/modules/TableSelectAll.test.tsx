import React, { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../../gui/src/lib/api', () => ({
  getPageConfig: vi.fn(),
  getTableData: vi.fn(),
  listTableViews: vi.fn(async () => ({ views: [], default_view_id: null, capabilities: { can_create_global: false } })),
  executePageButtonAction: vi.fn(),
}))

import { executePageButtonAction, getTableData } from '../../../gui/src/lib/api'
import { PageSystemProvider } from '../../../gui/src/providers/PageSystemProvider'
import DynamicTable from '../../../gui/src/modules/DynamicTable'

;(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true

const config = (table = {}) => ({
  page: { id: 2, name: 'lines', alias: 'Lines', type: 'Table', folder_id: 1 },
  version: { id: 1, version: '1' },
  config: {
    type: 'Table',
    elements: {
      table: {
        select_all: true,
        columns: { id: { title: 'Line', visible: true, sort_order: 1 } },
        buttons: {
          remove: { title: 'Remove', sort_order: 1, action: { type: 'operation', operation: 'x.remove', selection: 'multiple' } },
          split: {
            title: 'Split', sort_order: 2,
            disabled_when: { source: 'selection', field: 'count', op: 'neq', value: 1 },
            action: { type: 'operation', operation: 'x.split', selection: 'single' },
          },
          pin: {
            title: 'Pin', sort_order: 3,
            action: { type: 'operation', operation: 'x.pin', selection: 'multiple', input: { id: { type: 'record_field', value: 'id' } } },
          },
        },
        ...table,
      },
    },
  },
}) as any
const record = { page: 'order', params: { order_id: 'SO-1' }, row: { id: 'SO-1' } }

let total: number
let root: Root
let container: HTMLDivElement
const settle = () => act(async () => { for (let i = 0; i < 12; i += 1) await Promise.resolve() })
async function open(table = {}, props = {}) {
  await act(async () => root.render(
    <PageSystemProvider>
      <DynamicTable pageName="lines" urlParams={new URLSearchParams()} resolvedConfig={config(table)} {...props} />
    </PageSystemProvider>
  ))
  await settle()
}
const button = (name: string) =>
  [...container.querySelectorAll('button')].find(item => item.textContent?.trim() === name) as HTMLButtonElement
const press = async (item: HTMLElement) => { await act(async () => item.click()); await settle() }
const choosePage = async () => press(container.querySelector<HTMLElement>('thead input[type=checkbox]')!)
const bar = () => container.querySelector('[data-select-all]')?.textContent

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  total = 1200
  vi.mocked(getTableData).mockReset().mockImplementation(async () => (
    { draw: 1, recordsTotal: total, recordsFiltered: total, data: [{ id: 'L1' }, { id: 'L2' }] } as any
  ))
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

describe('selecting every matching row', () => {
  it('is offered once the page is selected and sends the number shown instead of rows', async () => {
    await open()
    expect(bar()).toBeUndefined()
    await choosePage()
    expect(bar()).toContain('The 2 rows on this page are selected.')
    await press(button('Select all 1,200 rows'))
    expect(bar()).toContain('All 1,200 rows are selected.')
    await press(button('Remove'))
    const payload = vi.mocked(executePageButtonAction).mock.calls[0][2]
    expect(payload).toEqual({ select_all: { search: '', filters: expect.any(String), count: 1200 } })
    // Nothing stays selected for the next action.
    expect(bar()).toBeUndefined()
  })

  it('sends the rows themselves when only the page is selected', async () => {
    await open()
    await choosePage()
    await press(button('Remove'))
    expect(vi.mocked(executePageButtonAction).mock.calls[0][2].selected_rows).toEqual([{ id: 'L1' }, { id: 'L2' }])
  })

  it('can be cleared', async () => {
    await open()
    await choosePage()
    await press(button('Select all 1,200 rows'))
    await press(button('Clear selection'))
    expect(bar()).toBeUndefined()
  })

  it.each([
    ['the page has not turned it on', { select_all: false }, 1200],
    ['every row is already on the page', {}, 2],
  ])('is not offered when %s', async (_name, table, count) => {
    total = count
    await open(table)
    await choosePage()
    expect(bar()).toBeUndefined()
  })

  it('asks for a filter when there are too many rows', async () => {
    total = 5001
    await open()
    await choosePage()
    expect(bar()).toContain('Filter the list to 5,000 rows or fewer')
  })
})

describe('actions in a list', () => {
  it('shows that an action is running and does not start another', async () => {
    let finish!: (value: any) => void
    vi.mocked(executePageButtonAction).mockReturnValue(new Promise(resolve => { finish = resolve }))
    await open()
    await choosePage()
    vi.useFakeTimers()
    await press(button('Remove'))
    expect(button('Remove').disabled).toBe(true)
    await act(async () => { await vi.advanceTimersByTimeAsync(1000) })
    expect(container.textContent).toContain('Working...')
    const buttons = [...container.querySelectorAll('button')].filter(item => /Split|Remove|Working/.test(item.textContent || ''))
    for (const item of buttons) await press(item)
    expect(executePageButtonAction).toHaveBeenCalledTimes(1)
    await act(async () => finish({ success: true, message: 'Done.' }))
    await settle()
    expect(container.textContent).not.toContain('Working...')
  })

  it('hides what needs a record when the list is opened on its own', async () => {
    await open()
    expect(button('Pin')).toBeUndefined()
    expect(button('Remove')).toBeDefined()
  })

  it('sends the record it is shown in, without the row', async () => {
    await open({}, { record })
    await choosePage()
    await press(button('Pin'))
    expect(vi.mocked(executePageButtonAction).mock.calls[0][2].record).toEqual({ page: 'order', params: { order_id: 'SO-1' } })
  })
})
