import React, { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { AppDialogs } from '../../../gui/src/components/core/AppDialogs'
import { dialogStore } from '../../../gui/src/lib/dialogs'
import { useHashRoute } from '../../../gui/src/lib/router'
import { useUnsavedChanges } from '../../../gui/src/lib/unsavedChanges'
;(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true

let root: Root
let host: HTMLDivElement
let setRoute: ReturnType<typeof useHashRoute>['setRoute']
const discard = vi.fn()

function Page() {
  useUnsavedChanges('Discard 1 unsaved change?', discard)
  return <b>editing</b>
}
function App() {
  const current = useHashRoute()
  setRoute = current.setRoute
  const name = current.route.type === 'dynamic' ? current.route.pageName : ''
  return name === 'matrix' ? <Page /> : <i>{name}</i>
}
const settle = () => act(async () => void (await new Promise(resolve => setTimeout(resolve, 20))))
const answer = (value: boolean) => act(async () => dialogStore.finish(dialogStore.getSnapshot()!, value))
const go = (pageName: string) => act(async () => setRoute({ type: 'dynamic', pageName, params: new URLSearchParams() }))

beforeEach(async () => {
  discard.mockClear()
  window.history.replaceState(null, '', '#/pages/matrix')
  host = document.createElement('div')
  root = createRoot(host)
  // The real dialog host closes open dialogs whenever the address changes.
  await act(async () =>
    root.render(
      <>
        <App />
        <AppDialogs />
      </>
    )
  )
})
afterEach(async () => {
  await act(async () => root.unmount())
  dialogStore.cancel()
  await settle()
})

it('asks before a menu click leaves, and stays or goes as answered', async () => {
  await go('other')
  expect(dialogStore.getSnapshot()?.message).toBe('Discard 1 unsaved change?')
  expect(host.textContent).toBe('editing')
  await answer(false)
  expect(host.textContent).toBe('editing')
  await go('other')
  await answer(true)
  await settle()
  expect(discard).toHaveBeenCalledTimes(1)
  expect(host.textContent).toBe('other')
  expect(window.location.hash).toBe('#/pages/other')
  expect(dialogStore.getSnapshot()).toBeNull()
})

it('puts the address back when a link or Back is declined, asking once', async () => {
  window.location.hash = '#/pages/other'
  await settle()
  expect(dialogStore.getSnapshot()?.message).toBe('Discard 1 unsaved change?')
  await answer(false)
  await settle()
  expect(window.location.hash).toBe('#/pages/matrix')
  expect(host.textContent).toBe('editing')
  expect(dialogStore.getSnapshot()).toBeNull()
})

it('warns on closing the tab only while there are edits', async () => {
  const leave = () => {
    const event = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(event)
    return event.defaultPrevented
  }
  expect(leave()).toBe(true)
  await go('other')
  await answer(true)
  expect(leave()).toBe(false)
})
