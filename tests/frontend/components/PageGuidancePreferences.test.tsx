import React, { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it } from 'vitest'
import { PageGuidance } from '../../../gui/src/components/core/PageGuidance'
import {
  PageGuidancePreferencesProvider,
  usePageGuidancePreferences,
} from '../../../gui/src/providers/PageGuidancePreferences'

;(globalThis as any).IS_REACT_ACT_ENVIRONMENT = true

function Toggle() {
  const { showDescriptions, setShowDescriptions } = usePageGuidancePreferences()
  return <button onClick={() => setShowDescriptions(!showDescriptions)}>Toggle</button>
}

it('is hidden until turned on, updates all guidance and persists per user', () => {
  localStorage.clear()
  const container = document.createElement('div')
  const root = createRoot(container)
  const render = (userId: number) =>
    act(() =>
      root.render(
        <PageGuidancePreferencesProvider userId={userId}>
          <Toggle />
          <PageGuidance config={{ header: { header_text: 'Page instructions' } }} />
          <PageGuidance config={{ header: { header_text: 'Embedded instructions' } }} />
        </PageGuidancePreferencesProvider>
      )
    )
  const toggle = () => act(() => container.querySelector('button')!.click())
  render(1)
  expect(container.textContent).toBe('Toggle')
  toggle()
  expect(container.textContent).toContain('Page instructions')
  expect(container.textContent).toContain('Embedded instructions')
  expect(localStorage.getItem('wms:page-descriptions:1')).toBe('shown')
  render(2)
  expect(container.textContent).toBe('Toggle')
  render(1)
  expect(container.textContent).toContain('Page instructions')
  toggle()
  expect(container.textContent).toBe('Toggle')
  act(() => root.unmount())
  localStorage.clear()
})
