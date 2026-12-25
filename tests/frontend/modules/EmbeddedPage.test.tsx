import React, { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { PageSystemProvider } from '../../../gui/src/providers/PageSystemProvider'
import { PageOverlayStack } from '../../../gui/src/providers/PageOverlayStack'
import { PageGuidancePreferencesProvider } from '../../../gui/src/providers/PageGuidancePreferences'
import { usePageSystem } from '../../../gui/src/providers/PageSystemContext'

vi.mock('../../../gui/src/lib/api', () => ({
  getPageConfig: vi.fn(async (name: string) => ({
    page: { name, alias: name, type: 'NewForm' },
    config: { header: { header_text: `Guidance for ${name}` } },
  })),
}))
vi.mock('../../../gui/src/modules/PageEditorPopover', () => ({ default: () => null }))
vi.mock('../../../gui/src/modules/DynamicForm', () => ({
  default: function TestForm({ pageName }: { pageName: string }) {
    const { openOverlay } = usePageSystem()
    return (
      <form data-page={pageName}>
        <input aria-label="Draft" defaultValue="unsaved draft" />
        <button type="button" onClick={() => openOverlay({
          mode: 'modal', title: 'child', page: 'child', params: new URLSearchParams(),
        })}>Open child</button>
      </form>
    )
  },
}))

;(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | undefined
let container: HTMLDivElement
let observer: MutationObserver | undefined

function Launcher() {
  const { openOverlay } = usePageSystem()
  return <button onClick={() => openOverlay({
    mode: 'modal', title: 'parent', page: 'parent', params: new URLSearchParams(),
  })}>Open parent</button>
}

async function click(button: Element) {
  await act(async () => { (button as HTMLButtonElement).click() })
}

async function openParent() {
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  container = document.createElement('div')
  document.body.appendChild(container)
  localStorage.setItem('wms:page-descriptions:1', 'shown')
  root = createRoot(container)
  await act(async () => {
    root!.render(
      <PageGuidancePreferencesProvider userId={1}>
        <PageSystemProvider><Launcher /><PageOverlayStack /></PageSystemProvider>
      </PageGuidancePreferencesProvider>,
    )
  })
  await click(container.querySelector('button')!)
  // Let the actual lazy import resolve before observing subsequent stack updates.
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 30)) })
  const form = document.body.querySelector<HTMLFormElement>('[data-page="parent"]')!
  expect(form).not.toBeNull()
  return form
}

function recordSuspenseHides(form: HTMLElement) {
  const hides: string[] = []
  observer = new MutationObserver(records => {
    for (const record of records) {
      if (form.style.display === 'none' || record.oldValue?.includes('display: none')) {
        hides.push('loaded form hidden by Suspense')
      }
    }
  })
  observer.observe(form, { attributes: true, attributeFilter: ['style'], attributeOldValue: true })
  return hides
}

afterEach(async () => {
  observer?.disconnect()
  await act(async () => { root?.unmount() })
  container?.remove()
  localStorage.clear()
  vi.unstubAllGlobals()
})

describe('embedded page stability', () => {
  it('keeps the parent form visible when opening and closing a child modal', async () => {
    const form = await openParent()
    expect(document.body.textContent).toContain('Guidance for parent')
    const hides = recordSuspenseHides(form)
    await click(form.querySelector('button')!)
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 30)) })
    const child = document.body.querySelector('[data-page="child"]')!
    expect(child).not.toBeNull()
    expect(document.body.textContent).toContain('Guidance for child')
    const overlay = child.closest('[data-overlay-id]')!
    const close = Array.from(overlay.querySelectorAll('button')).find(button => button.textContent === 'Close')!
    await click(close)
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 350)) })
    expect(document.body.querySelector('[data-page="child"]')).toBeNull()
    expect(document.body.querySelector('[data-page="parent"]')).toBe(form)
    expect(form.querySelector('input')!.value).toBe('unsaved draft')
    expect(hides).toEqual([])
  })

  it('keeps a single modal form visible during its closing animation', async () => {
    const form = await openParent()
    const hides = recordSuspenseHides(form)
    const overlay = form.closest('[data-overlay-id]')!
    const close = Array.from(overlay.querySelectorAll('button')).find(button => button.textContent === 'Close')!
    await click(close)
    expect(document.body.querySelector('[data-page="parent"]')).toBe(form)
    expect(hides).toEqual([])
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 350)) })
    expect(document.body.querySelector('[data-page="parent"]')).toBeNull()
  })
})
