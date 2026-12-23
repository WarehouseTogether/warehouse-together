import React, { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import DashboardPage from '../../../gui/src/modules/DashboardPage'
import DynamicForm from '../../../gui/src/modules/DynamicForm'
import type { PageConfig } from '../../../gui/src/lib/api'

const { getPageConfig, savePageConfig, loadFormData, showFlash, confirmDialog, get } = vi.hoisted(() => ({
  getPageConfig: vi.fn(), savePageConfig: vi.fn(), loadFormData: vi.fn(), showFlash: vi.fn(),
  confirmDialog: vi.fn(), get: vi.fn(),
}))
vi.mock('../../../gui/src/lib/api', () => ({ getPageConfig, savePageConfig, loadFormData }))
vi.mock('../../../gui/src/lib/http', () => ({ http: { get } }))
vi.mock('../../../gui/src/lib/dialogs', () => ({ confirmDialog }))
vi.mock('../../../gui/src/providers/PageSystemContext', () => ({ usePageSystem: () => ({ showFlash }) }))
;(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true

let root: Root, host: HTMLDivElement, page: PageConfig
const editing = { onSaved: vi.fn(), onDraft: vi.fn() }
const params = new URLSearchParams()
const tile = { page: 'orders', width: 4, height: 1 }
const other = { page: 'tasks', width: 6, height: 2 }
const repeated = { ...tile, height: 3 }
const handles = () => Array.from(host.querySelectorAll<HTMLButtonElement>('button[aria-label^="Move "]'))
const names = () => handles().map(b => b.getAttribute('aria-label'))
async function shift(index: number, key = 'ArrowRight') {
  await act(async () => {
    handles()[index].dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }))
  })
}
async function click(text: string) {
  const button = Array.from(host.querySelectorAll('button')).find(b => b.textContent?.trim() === text)
  await act(async () => button!.click())
}
async function dashboard(designMode = true) {
  await act(async () => root.render(
    <DashboardPage designMode={designMode} layoutEditing={editing} pageConfig={page} urlParams={params} />
  ))
}

beforeEach(() => {
  vi.clearAllMocks()
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  page = {
    page: { name: 'layout', alias: 'Layout', type: 'dashboard', id: 1, folder_id: 1 },
    version: { id: 7, version: 'v7' },
    config: { header: { title: 'Control' }, dashboard: { refresh: 45, widgets: [tile, other, repeated] } },
  }
  get.mockResolvedValue({ widgets: { orders: {error: 'Unavailable'}, tasks: {error: 'Unavailable'} } })
  getPageConfig.mockResolvedValue(page)
  loadFormData.mockResolvedValue({ values: {} })
  savePageConfig.mockResolvedValue({ status: 'ok', version: {id: 8, version: 'v8'} })
  confirmDialog.mockResolvedValue(true)
})
afterEach(() => { act(() => root.unmount()); host.remove() })

it('lets the dashboard title drag a card without turning the link or pencil into a handle', async () => {
  vi.useFakeTimers()
  const widget = (title: string) => ({
    title, widget: {kind: 'kpi', link: 'orders'}, rows: [{value: 5}], columns: ['value'],
  })
  get.mockResolvedValue({widgets: {orders: widget('Orders'), tasks: widget('Tasks')}})
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (this: HTMLElement) {
    const index = handles().findIndex(button => button.parentElement === this)
    return new DOMRect(index * 200, 0, 180, 120)
  })
  await dashboard(false)
  expect(host.querySelector('[data-drag-title]')).toBeNull()
  await dashboard()
  expect(host.textContent).not.toContain('Drag cards')
  expect(host.querySelector('[aria-label="Layout changes"]')).toBeNull()
  const title = host.querySelector('[data-drag-title]')!
  const header = title.closest('h3')!
  expect(header.querySelector('a')?.getAttribute('href')).toBe('#/pages/orders')
  expect(header.querySelector('[aria-label="Configure widget orders"]')).not.toBeNull()
  expect(title.querySelector('a,button')).toBeNull()
  async function pointer(target: EventTarget, type: string, clientX: number) {
    await act(async () => {
      const event = new MouseEvent(type, { bubbles: true, clientX, clientY: 30, button: 0 })
      Object.defineProperty(event, 'isPrimary', {value: true})
      target.dispatchEvent(event)
    })
  }
  await pointer(title, 'pointerdown', 60)
  await pointer(document, 'pointermove', 80)
  await pointer(document, 'pointermove', 250)
  expect(names()[0]).toBe('Move Tasks')
  expect(editing.onDraft).not.toHaveBeenCalled()
  await pointer(document, 'pointerup', 250)
  // dnd-kit briefly suppresses the click that follows a pointer drop.
  await act(async () => vi.advanceTimersByTimeAsync(50))
  expect(editing.onDraft.mock.lastCall?.[0].config.dashboard.widgets).toEqual([other,tile,repeated])
  expect(host.querySelector('[aria-label="Layout changes"]')).not.toBeNull()
  await click('Undo')
  expect(host.querySelector('[aria-label="Layout changes"]')).toBeNull()
})

it('reorders repeated widgets by position, supports undo and discard, and only publishes on confirmation', async () => {
  await dashboard(false)
  expect(handles()).toHaveLength(0)
  await dashboard()
  await shift(0)
  expect(names()).toEqual(['Move tasks', 'Move orders', 'Move orders'])
  expect(editing.onDraft.mock.lastCall?.[0].config.dashboard.widgets).toEqual([other,tile,repeated])
  await shift(1)
  await click('Undo')
  expect(editing.onDraft.mock.lastCall?.[0].config.dashboard.widgets).toEqual([other,tile,repeated])
  await click('Discard')
  expect(editing.onDraft).toHaveBeenLastCalledWith(null)
  expect(names()).toEqual(['Move orders', 'Move tasks', 'Move orders'])
  await shift(2,'ArrowLeft')
  confirmDialog.mockResolvedValueOnce(false)
  await click('Save layout')
  expect(savePageConfig).not.toHaveBeenCalled()
  await click('Save layout')
  expect(savePageConfig).toHaveBeenCalledWith('layout', {
    ...page.config, dashboard: { refresh: 45, widgets: [tile,repeated,other] },
  })
  expect(editing.onSaved.mock.lastCall?.[0].version.id).toBe(8)
  expect(page.config.dashboard.widgets).toEqual([tile,other,repeated])
  expect(get).toHaveBeenCalledTimes(1)
})

it('leaves the draft available after a save failure and refuses to overwrite a newer page', async () => {
  await dashboard()
  await shift(0)
  getPageConfig.mockResolvedValueOnce({ ...page, version: { id: 9 } })
  await click('Save layout')
  expect(savePageConfig).not.toHaveBeenCalled()
  expect(showFlash).toHaveBeenCalledWith(expect.stringContaining('changed'), 'error')
  savePageConfig.mockRejectedValueOnce(new Error('Save failed'))
  await click('Save layout')
  expect(showFlash).toHaveBeenLastCalledWith('Save failed','error')
  expect(names()[0]).toBe('Move tasks')
  expect(editing.onSaved).not.toHaveBeenCalled()
})

it('keeps hidden fields, button IDs, rules and entered values intact when a form is rearranged and published', async () => {
  const name = { name: 'client', label: 'Client', type: 'text', required: true, layout: { md: { span: 2 } } }
  const hidden = { name: 'id', type: 'hidden' }
  const note = { name: 'note', label: 'Note', type: 'text' }
  const button = { id: 'submit', type: 'button', button_label: 'Create', action: { type: 'sql', sql: 'SELECT 1' } }
  page.page.type = 'NewForm'
  page.config = { form_structure: [name, hidden, note, button], form_layout: { columns: { md: 2 } } }
  async function renderForm(config: PageConfig, design = true) {
    await act(async () => root.render(<DynamicForm pageName="layout" resolvedConfig={config} layoutEditing={design ? editing : undefined} urlParams={params} />))
  }
  await renderForm(page, false)
  const input = host.querySelector<HTMLInputElement>('[name=client]')!
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, 'ABC')
    input.dispatchEvent(new Event('input', {bubbles: true}))
  })
  await renderForm(page)
  expect(host.textContent).not.toContain('Drag fields')
  expect(host.querySelector('[aria-label="Layout changes"]')).toBeNull()
  expect(names()).toEqual(['Move Client','Move Note','Move Create'])
  expect(host.querySelector<HTMLButtonElement>('form button[id]')!.disabled).toBe(true)
  await shift(0)
  expect(host.querySelector('[aria-label="Layout changes"]')).not.toBeNull()
  await click('Save layout')
  expect(savePageConfig).toHaveBeenCalledWith('layout', {...page.config, form_structure: [note, hidden, name, button]})
  await renderForm(editing.onSaved.mock.lastCall?.[0], false)
  expect(handles()).toHaveLength(0)
  expect(host.querySelector<HTMLInputElement>('[name=client]')!.value).toBe('ABC')
  expect(host.querySelector<HTMLButtonElement>('form button[id]')!.disabled).toBe(false)
  expect(loadFormData).toHaveBeenCalledTimes(1)
})

it('keeps sizes with individual dashboard cards across moves, undo and save', async () => {
  const controls = () => host.querySelectorAll<HTMLButtonElement>('button[aria-label^="Resize "]')
  async function resize(index: number, key: string) {
    await act(async () => {
      controls()[index].dispatchEvent(new KeyboardEvent('keydown', {key, bubbles:true}))
    })
  }
  await dashboard(false)
  expect(controls()).toHaveLength(0)
  await dashboard()
  await resize(0, 'ArrowRight')
  await resize(0, 'ArrowDown')
  await shift(0)
  expect(editing.onDraft.mock.lastCall?.[0].config.dashboard.widgets).toEqual([other, {...tile,width:6,height:2},repeated])
  await click('Undo')
  await click('Undo')
  await click('Save layout')
  expect(savePageConfig).toHaveBeenCalledWith('layout', {...page.config, dashboard: {refresh:45,widgets:[{...tile,width:6},other,repeated]}})
  expect(get).toHaveBeenCalledTimes(1)
})

it('previews a single-card resize, supports cancellation, and commits one undo step per drag', async () => {
  page.config.dashboard.widgets = [tile]
  await dashboard()
  expect(handles()).toHaveLength(0)
  const grip = host.querySelector<HTMLButtonElement>('[aria-label="Resize orders"]')!
  const card = grip.parentElement!
  const grid = card.parentElement!
  grid.style.gridTemplateColumns = Array(12).fill('84px').join(' ')
  grid.style.gridAutoRows = '152px'
  grid.style.columnGap = '16px'
  grid.style.rowGap = '16px'
  Object.defineProperty(grid, 'clientWidth', {value:1184})
  grip.setPointerCapture = vi.fn()
  async function pointer(type:string, clientX:number, clientY:number) {
    await act(async () => {
      const event = new MouseEvent(type,{bubbles:true,clientX,clientY})
      Object.defineProperty(event,'isPrimary',{value:true})
      grip.dispatchEvent(event)
    })
  }
  await pointer('pointerdown',400,152)
  await pointer('pointermove',600,320)
  expect(card.classList.contains('lg:col-span-6')).toBe(true)
  expect(card.classList.contains('row-span-2')).toBe(true)
  expect(editing.onDraft).not.toHaveBeenCalled()
  await pointer('pointercancel',600,320)
  expect(card.classList.contains('lg:col-span-4')).toBe(true)
  await pointer('pointerdown',400,152)
  await pointer('pointermove',620,340)
  await pointer('pointerup',1200,600)
  expect(editing.onDraft.mock.lastCall?.[0].config.dashboard.widgets).toEqual([{...tile,width:12,height:3}])
  await click('Undo')
  expect(editing.onDraft).toHaveBeenLastCalledWith(null)
  expect(card.classList.contains('lg:col-span-4')).toBe(true)
})
