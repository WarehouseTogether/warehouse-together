import React, { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const { listJobs, getRegistry } = vi.hoisted(() => ({ listJobs: vi.fn(), getRegistry: vi.fn() }))
vi.mock('../../../gui/src/lib/api', () => ({
  listSchedulerJobs: listJobs,
  getSchedulerTaskRegistry: getRegistry,
  runSchedulerJob: vi.fn(), pauseSchedulerJob: vi.fn(), resumeSchedulerJob: vi.fn(),
  deleteSchedulerJob: vi.fn(), getSchedulerJobSettings: vi.fn(), updateSchedulerJobSettings: vi.fn(),
  discoverSchedulerTaskRegistry: vi.fn(), syncSchedulerLibrary: vi.fn(),
  addSchedulerJob: vi.fn(), updateSchedulerJob: vi.fn(),
}))
import SchedulerManager from '../../../gui/src/modules/SchedulerManager'
;(globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true
let root: Root
let container: HTMLDivElement
const job = { id: 'allocation-worker', func_ref: 'tasks.allocate', trigger: 'interval', seconds: 60, paused: true }
async function render() { await act(async () => root.render(<SchedulerManager />)) }
async function refresh() {
  const button = container.querySelector<HTMLButtonElement>('button[title="Refresh"]')!
  expect(button).toBeTruthy()
  await act(async () => button.click())
}
beforeEach(() => {
  vi.resetAllMocks()
  listJobs.mockResolvedValue([])
  getRegistry.mockResolvedValue({})
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
})
afterEach(() => { act(() => root.unmount()); container.remove() })

describe('SchedulerManager availability states', () => {
  it('shows an empty list only after a successful response', async () => {
    await render()
    expect(container.textContent).toContain('No scheduled jobs')
    expect(container.textContent).not.toContain('unavailable')
  })
  it('does not claim that an unavailable scheduler has no jobs', async () => {
    listJobs.mockRejectedValue(new Error('Connection refused'))
    await render()
    expect(container.textContent).toContain('Connection refused')
    expect(container.textContent).toContain('Scheduler data unavailable')
    expect(container.textContent).not.toContain('No scheduled jobs')
    expect(container.textContent).not.toContain('No matching jobs')
  })
  it('hides stale rows and operational actions after a failed refresh, then recovers', async () => {
    listJobs.mockResolvedValueOnce([job]).mockRejectedValueOnce(new Error('Refresh failed')).mockResolvedValueOnce([job])
    await render()
    expect(container.textContent).toContain(job.id)
    expect(container.querySelector('button[title="Run now"]')).not.toBeNull()
    await refresh()
    expect(container.textContent).toContain('Scheduler data unavailable')
    expect(container.textContent).not.toContain(job.id)
    expect(container.querySelector('button[title="Run now"]')).toBeNull()
    await refresh()
    expect(container.textContent).toContain(job.id)
    expect(container.textContent).not.toContain('Refresh failed')
    expect(container.textContent).not.toContain('unavailable')
  })
  it('distinguishes no matching jobs from an empty scheduler', async () => {
    listJobs.mockResolvedValue([job])
    await render()
    const input = container.querySelector<HTMLInputElement>('input[placeholder="Search jobs..."]')!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, 'missing-job')
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    expect(container.textContent).toContain('No matching jobs')
    expect(container.textContent).not.toContain('No scheduled jobs')
  })
  it('does not present an earlier empty response as current after failure', async () => {
    listJobs.mockResolvedValueOnce([]).mockRejectedValueOnce(new Error('Offline'))
    await render()
    await refresh()
    expect(container.textContent).toContain('Scheduler data unavailable')
    expect(container.textContent).not.toContain('No scheduled jobs')
  })
  it('treats registry failure as incomplete scheduler data', async () => {
    listJobs.mockResolvedValue([job])
    getRegistry.mockRejectedValue(new Error('Registry unavailable'))
    await render()
    expect(container.textContent).toContain('Scheduler data unavailable')
    expect(container.textContent).not.toContain('No scheduled jobs')
    expect(container.querySelector('button[title="Run now"]')).toBeNull()
  })
  it('shows loading and prevents duplicate refresh while data is pending', async () => {
    let resolve!: (value: typeof job[]) => void
    listJobs.mockReturnValue(new Promise(res => { resolve = res }))
    await render()
    expect(container.textContent).toContain('Loading scheduler jobs')
    expect(container.querySelector<HTMLButtonElement>('button[title="Refresh"]')!.disabled).toBe(true)
    expect(container.textContent).not.toContain('No scheduled jobs')
    await act(async () => resolve([job]))
    expect(container.textContent).toContain(job.id)
  })
})
