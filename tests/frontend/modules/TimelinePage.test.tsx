import React, { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

const { get, post, openOverlay, showFlash } = vi.hoisted(() => {
  process.env.TZ = 'Europe/London'
  return { get: vi.fn(), post: vi.fn(), openOverlay: vi.fn(), showFlash: vi.fn() }
})
vi.mock('../../../gui/src/lib/http', () => ({ http: { get, post }, HttpError: class extends Error {} }))
vi.mock('../../../gui/src/providers/PageSystemContext', () => ({
  usePageSystem: () => ({
    openOverlay,
    showFlash,
    closeAllOverlays: vi.fn(),
    refreshData: vi.fn(),
    refreshToken: 0,
    dataRefreshToken: 0,
  }),
}))
import TimelinePage from '../../../gui/src/modules/TimelinePage'
;(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true

let root: Root
let host: HTMLDivElement
const lanes = [{ id: 7, title: 'Priya', group_title: 'Days' }]
const column = (value: string) => ({ type: 'table_column', value })
const settings = {
  day_start: '00:00',
  day_end: '24:00',
  item_link: { open_mode: 'modal', link_page: 'shift', parameters: { p_id: column('id'), week: column('week_start') } },
  create_link: {
    open_mode: 'modal',
    link_page: 'new_shift',
    parameters: { who: column('lane_id'), start: column('start_local'), end: column('end_local') },
  },
  move_action: { type: 'sql', sql: 'x' },
  buttons: { copy: { title: 'Copy week', link: { link_page: 'copy', open_mode: 'modal', parameters: { d: column('date'), w: column('week_start') } } } },
}

async function render(query: string, items: any[], timeline: any = {}, extra: any = {}) {
  get.mockResolvedValue({ lanes, items, summary: extra.summary ?? null, truncated: false })
  const pageConfig: any = { page: { name: 'rota' }, config: { parameters: extra.parameters, timeline: { ...settings, ...timeline } } }
  await act(async () =>
    root.render(<TimelinePage pageName="rota" urlParams={new URLSearchParams(query)} pageConfig={pageConfig} />)
  )
}
const button = (text: string) => [...host.querySelectorAll('button')].find(b => b.textContent!.includes(text))!
const day = (key: string) => host.querySelector<HTMLElement>(`[data-day="${key}"]`)!
const lastParams = () => Object.fromEntries(openOverlay.mock.calls.at(-1)![0].params)
const hashParams = () => new URLSearchParams(window.location.hash.split('?')[1])

async function drag(target: HTMLElement, pixels: number) {
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({ left: 0, width: 1440 } as DOMRect)
  document.elementFromPoint = () => null
  const event = (type: string, x: number) =>
    Object.assign(new MouseEvent(type, { bubbles: true, button: 0, clientX: x, clientY: 0 }), { pointerId: 1 })
  await act(async () => void target.dispatchEvent(event('pointerdown', 100)))
  await act(async () => void window.dispatchEvent(event('pointermove', 100 + pixels)))
  await act(async () => void window.dispatchEvent(event('pointerup', 100 + pixels)))
}

beforeEach(() => {
  vi.clearAllMocks()
  post.mockResolvedValue({ status: 'ok' })
  window.history.replaceState(null, '', '#/pages/rota')
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
})
afterEach(() => {
  act(() => root.unmount())
  host.remove()
})

it('draws and moves shifts by the clock on the day the clocks change', async () => {
  // 08:00–16:00 on 28 March 2027, seven hours after midnight rather than eight.
  const shift = { id: 1, lane_id: 7, title: 'Pick', start_at: '2027-03-28T07:00:00+00:00', end_at: '2027-03-28T15:00:00+00:00' }
  await render('date=2027-03-28&view=day', [shift])
  const bar = button('Pick')
  expect(parseFloat(bar.style.left)).toBeCloseTo((8 / 24) * 100)
  expect(bar.textContent).toContain('08:00–16:00')
  await drag(bar, 60)
  expect(post.mock.calls[0][1].selected_row).toMatchObject({
    lane_id: '7',
    start_at: '2027-03-28T08:00:00.000Z',
    end_at: '2027-03-28T16:00:00.000Z',
    start_local: '2027-03-28T09:00',
    week_start: '2027-03-22',
  })
})

it('does not drag a locked item, and opens the page the item names with item_link parameters', async () => {
  const work = { id: 5, lane_id: 7, title: 'Pick', start_at: '2026-12-22T08:00:00Z', end_at: '2026-12-22T10:00:00Z' }
  await render('date=2026-12-22&view=day', [{ ...work, locked: true, link_page: 'absence' }], {
    item_link: { open_mode: 'modal', parameters: { p_id: column('id'), week: column('week_start') } },
  })
  const bar = button('Pick')
  expect(bar.querySelector('[data-edge]')).toBeNull()
  await drag(bar, 60)
  expect(post).not.toHaveBeenCalled()
  await drag(button('Pick'), 0)
  expect(openOverlay.mock.calls[0][0].page).toBe('absence')
  expect(lastParams()).toMatchObject({ p_id: '5', week: '2026-12-21' })
})

it('shows an item on every day of the week it covers, in start order, and adds to an empty day', async () => {
  await render('date=2026-12-23&view=week', [
    { id: 2, lane_id: 7, title: 'Pack', start_at: '2026-12-22T14:00:00Z', end_at: '2026-12-22T18:00:00Z' },
    { id: 1, lane_id: 7, title: 'Pick', start_at: '2026-12-22T06:00:00Z', end_at: '2026-12-22T14:00:00Z' },
    { id: 3, lane_id: 7, title: 'Leave', start_at: '2026-12-24T12:00:00Z', end_at: '2026-12-27T00:00:00Z' },
    { id: 4, lane_id: 7, title: 'Nights', start_at: '2026-12-20T22:00:00Z', end_at: '2026-12-21T06:00:00Z' },
  ])
  const texts = (key: string) => [...day(key).querySelectorAll('button')].map(b => b.textContent)
  expect(texts('2026-12-21')).toEqual(['until 06:00 Nights'])
  expect(texts('2026-12-22')).toEqual(['06:00–14:00 Pick', '14:00–18:00 Pack'])
  expect(texts('2026-12-24')).toEqual(['from 12:00 Leave'])
  expect(texts('2026-12-25')).toEqual(['Leave'])
  expect(texts('2026-12-26')).toEqual(['Leave'])
  expect(texts('2026-12-27')).toEqual([])
  await act(async () => day('2026-12-27').click())
  expect(openOverlay.mock.calls[0][0].page).toBe('new_shift')
  expect(lastParams()).toMatchObject({ who: '7', start: '2026-12-27T08:00', end: '2026-12-27T16:00' })
})

it('keeps the date and view in the address and accepts day from dashboards', async () => {
  await render('day=2026-12-24&team=2', [], { default_view: 'week' })
  const range = new URLSearchParams(get.mock.calls[0][0].split('?')[1])
  expect(range.get('range_start')).toBe('2026-12-21T00:00:00.000Z')
  await act(async () => button('Day').click())
  expect(Object.fromEntries(hashParams())).toMatchObject({ day: '2026-12-24', view: 'day', team: '2' })
  await act(async () => host.querySelector<HTMLButtonElement>('[title="Next week"]')!.click())
  expect(hashParams().get('date')).toBe('2026-12-31')
  expect(hashParams().get('day')).toBeNull()
})

it('opens today when no date was chosen, and gives buttons the date and week', async () => {
  vi.setSystemTime(new Date('2026-12-22T09:00:00Z'))
  try {
    await render('', [], { default_view: 'week' })
    await act(async () => button('Copy week').click())
    expect(lastParams()).toMatchObject({ d: '2026-12-22', w: '2026-12-21' })
    await act(async () => button('Day').click())
    expect(hashParams().get('date')).toBe('2026-12-22')
  } finally {
    vi.useRealTimers()
  }
})

it('gives hour headings and the summary the same scale as the bars', async () => {
  await render('date=2026-12-22&view=day', [], { day_start: '06:30', day_end: '09:00', summary: { title: 'Spare' } }, {
    summary: [{ start_at: '2026-12-22T07:30:00Z', value: 3 }],
  })
  const hours = [...host.querySelectorAll<HTMLElement>('[data-hour]')]
  expect(hours.map(cell => [cell.dataset.hour, cell.style.flexGrow])).toEqual([['06:30', '60'], ['07:30', '60'], ['08:30', '30']])
  expect(host.textContent).toContain('Spare+3')
})

it('shows labelled parameters as filters, without repeating the date', async () => {
  const options = [{ value: '', label: 'All' }, { value: 'A', label: 'Team A' }]
  await render('date=2026-12-22', [], {}, {
    parameters: { team: { type: 'string', label: 'Team', options }, date: { type: 'date', label: 'Date' } },
  })
  expect(host.querySelectorAll('input[type="date"]')).toHaveLength(1)
  await act(async () => button('Team A').click())
  expect(Object.fromEntries(hashParams())).toMatchObject({ team: 'A', date: '2026-12-22' })
})
