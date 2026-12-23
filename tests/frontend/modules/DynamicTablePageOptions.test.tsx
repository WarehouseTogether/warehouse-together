import React, { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../../gui/src/providers/PageSystemContext', () => ({
  usePageSystem: () => ({
    openOverlay: vi.fn(),
    closeAllOverlays: vi.fn(),
    dataRefreshToken: 0,
    refreshData: vi.fn(),
    showFlash: vi.fn(),
  }),
}))

vi.mock('../../../gui/src/lib/api', () => ({
  createTableView: vi.fn(),
  deleteTableView: vi.fn(),
  executePageButtonAction: vi.fn(),
  getPageConfig: vi.fn(),
  getTableData: vi.fn(),
  listTableViews: vi.fn(),
  updateTableView: vi.fn(),
}))

import { executePageButtonAction, getPageConfig, getTableData, listTableViews, type PageConfig } from '../../../gui/src/lib/api'
import { AppDialogs } from '../../../gui/src/components/core/AppDialogs'
import DynamicTable from '../../../gui/src/modules/DynamicTable'
;(globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
let container: HTMLDivElement | null = null

const config = (table: Record<string, any>): PageConfig => ({
  page: { id: 9, name: 'jobs', alias: 'Jobs', type: 'Table', folder_id: 1 },
  version: { id: 1, version: 'test' },
  config: {
    type: 'Table',
    elements: {
      table: {
        columns: { code: { title: 'Code', visible: true, sort_order: 1 }, page_name: { title: 'Page', visible: true, sort_order: 2 } },
        buttons: {},
        ...table,
      },
    },
  },
})

const flush = async () => {
  await act(async () => {
    for (let i = 0; i < 6; i += 1) await Promise.resolve()
  })
}

const setHidden = (hidden: boolean) => Object.defineProperty(document, 'hidden', { configurable: true, get: () => hidden })
const calls = () => vi.mocked(getTableData).mock.calls.length

beforeEach(() => {
  vi.mocked(getTableData).mockResolvedValue({
    draw: 1,
    recordsTotal: 1,
    recordsFiltered: 1,
    data: [{ code: 'J1', page_name: 'edit_label' }],
  })
  vi.mocked(listTableViews).mockResolvedValue({ views: [], default_view_id: null, capabilities: { can_create_global: false } })
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
})

afterEach(() => {
  act(() => root?.unmount())
  container?.remove()
  setHidden(false)
  vi.clearAllMocks()
  vi.useRealTimers()
})

describe('DynamicTable auto-refresh', () => {
  it('reloads rows on the interval, pauses while hidden and never stacks requests', async () => {
    vi.useFakeTimers()
    vi.mocked(getPageConfig).mockResolvedValue(config({ refresh: 5 }))
    act(() => root!.render(<DynamicTable pageName="jobs" />))
    await flush()
    const initial = calls()
    expect(initial).toBeGreaterThan(0)

    await act(async () => vi.advanceTimersByTime(5000))
    await flush()
    expect(calls()).toBe(initial + 1)

    setHidden(true)
    await act(async () => vi.advanceTimersByTime(15000))
    await flush()
    expect(calls()).toBe(initial + 1)

    setHidden(false)
    await act(async () => document.dispatchEvent(new Event('visibilitychange')))
    await flush()
    expect(calls()).toBe(initial + 2)

    let release: () => void = () => {}
    vi.mocked(getTableData).mockImplementation(
      () => new Promise(resolve => (release = () => resolve({ draw: 1, recordsTotal: 0, recordsFiltered: 0, data: [] })))
    )
    await act(async () => vi.advanceTimersByTime(5000))
    await flush()
    const during = calls()
    await act(async () => vi.advanceTimersByTime(20000))
    await flush()
    expect(calls()).toBe(during)
    await act(async () => release())
    await flush()
  })

  it('does not refresh when no interval is configured', async () => {
    vi.useFakeTimers()
    vi.mocked(getPageConfig).mockResolvedValue(config({}))
    act(() => root!.render(<DynamicTable pageName="jobs" />))
    await flush()
    const initial = calls()
    await act(async () => vi.advanceTimersByTime(60000))
    await flush()
    expect(calls()).toBe(initial)
  })
})

describe('DynamicTable search box', () => {
  it('sends the typed term as search after a pause', async () => {
    vi.useFakeTimers()
    vi.mocked(getPageConfig).mockResolvedValue(config({ search_columns: ['code', 'page_name'] }))
    act(() => root!.render(<DynamicTable pageName="jobs" />))
    await flush()
    const input = container!.querySelector<HTMLInputElement>('input[type="search"]')!
    expect(input).not.toBeNull()
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
    act(() => {
      setter.call(input, 'lamp')
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await act(async () => vi.advanceTimersByTime(300))
    await flush()
    expect(vi.mocked(getTableData).mock.calls.at(-1)![1]).toMatchObject({ search: 'lamp', start: 0 })
  })

  it('has no search box unless search_columns is set', async () => {
    vi.mocked(getPageConfig).mockResolvedValue(config({}))
    act(() => root!.render(<DynamicTable pageName="jobs" />))
    await flush()
    expect(container!.querySelector('input[type="search"]')).toBeNull()
  })
})

describe('DynamicTable links and confirm text from row values', () => {
  it('links to the page named in the row', async () => {
    vi.mocked(getPageConfig).mockResolvedValue(
      config({
        columns: {
          code: {
            title: 'Code',
            visible: true,
            sort_order: 1,
            link: { link_page: { type: 'table_column', value: 'page_name' }, parameters: { code: { type: 'table_column', value: 'code' } } },
          },
        },
      })
    )
    act(() => root!.render(<DynamicTable pageName="jobs" />))
    await flush()
    expect(container!.querySelector('tbody a')!.getAttribute('href')).toBe('#/pages/edit_label?code=J1&view=none')
  })

  it('fills row placeholders in the confirm message', async () => {
    vi.mocked(getPageConfig).mockResolvedValue(
      config({
        buttons: {
          cancel: {
            title: 'Cancel job',
            display_mode: 'LINE_SELECTED',
            action: { type: 'sql', selection: 'single', sql: 'SELECT 1', confirm: 'Cancel job {row.code}?' },
          },
        },
      })
    )
    act(() =>
      root!.render(
        <>
          <DynamicTable pageName="jobs" />
          <AppDialogs />
        </>
      )
    )
    await flush()
    await act(async () => (container!.querySelector('tbody tr') as HTMLElement).click())
    const button = Array.from(container!.querySelectorAll('button')).find(b => b.textContent?.trim() === 'Cancel job')!
    await act(async () => button.click())
    expect(document.querySelector('[role="dialog"]')!.textContent).toContain('Cancel job J1?')
    expect(executePageButtonAction).not.toHaveBeenCalled()
  })
})

describe('DynamicTable page parameters', () => {
  const page = (parameters: Record<string, any>) => {
    const value = config({ buttons: { plan: { title: 'Plan', link: { link_page: 'plan', parameters: { d: { type: 'url_param', value: 'day' } } } } } })
    value.config.parameters = parameters
    return value
  }
  const show = async (value: PageConfig, query: string, props: any = {}) => {
    await act(async () =>
      root!.render(<DynamicTable pageName="jobs" resolvedConfig={value} urlParams={new URLSearchParams(query)} {...props} />)
    )
    await flush()
  }
  const next = () => container!.querySelector<HTMLButtonElement>('[title="Next day"]')

  it('shows labelled parameters in the toolbar and restarts at page 1, keeping sort and filters', async () => {
    window.history.replaceState(null, '', '#/pages/jobs')
    await show(
      page({ day: { type: 'date', label: 'Day', default: '2026-12-22' }, hidden: { type: 'string', default: 'x' } }),
      'view=none&page=3&sort_column=code&sort_dir=desc',
      { fitContainer: true }
    )
    expect(vi.mocked(getTableData).mock.calls.at(-1)![1]).toMatchObject({ day: '2026-12-22' })
    expect(container!.querySelectorAll('[data-table-toolbar] input')).toHaveLength(1)
    await act(async () => next()!.click())
    expect(Object.fromEntries(new URLSearchParams(window.location.hash.split('?')[1]))).toEqual({
      view: 'none',
      sort_column: 'code',
      sort_dir: 'desc',
      day: '2026-12-23',
    })
  })

  it('passes the shown date to links even when the address has none', async () => {
    window.history.replaceState(null, '', '#/pages/jobs')
    await show(page({ day: { type: 'date', label: 'Day', default: '2026-12-22' } }), 'view=none')
    await act(async () => [...container!.querySelectorAll('button')].find(b => b.textContent === 'Plan')!.click())
    expect(window.location.hash).toContain('d=2026-12-22')
  })

  it('keeps an embedded table filter out of the address', async () => {
    window.history.replaceState(null, '', '#/pages/parent')
    const onParamsChange = vi.fn()
    await show(page({ day: { type: 'date', label: 'Day', default: '2026-12-22' } }), 'view=none', { onParamsChange })
    await act(async () => next()!.click())
    expect(onParamsChange.mock.calls.at(-1)![0].get('day')).toBe('2026-12-23')
    expect(window.location.hash).toBe('#/pages/parent')
  })

  it('leaves pages without labelled parameters as they were', async () => {
    await show(page({ day: { type: 'date' } }), 'view=none&day=2026-12-22')
    expect(next()).toBeNull()
  })
})
