import React, { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'

import ActionMenu from '../../../gui/src/modules/editor/components/ActionMenu'

;(globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
let container: HTMLDivElement | null = null

function click(element: Element | null) {
  if (!element) throw new Error('Expected element to exist')
  act(() => element.dispatchEvent(new MouseEvent('click', { bubbles: true })))
}

function renderMenu() {
  container = document.createElement('div')
  container.style.overflow = 'hidden'
  document.body.appendChild(container)
  root = createRoot(container)
  act(() => {
    root?.render(
      <ActionMenu
        groups={[
          {
            label: 'Quick actions',
            items: [
              { label: 'First action', onClick: vi.fn() },
              { label: 'Second action', onClick: vi.fn() },
            ],
          },
        ]}
      />
    )
  })
  return container
}

afterEach(() => {
  act(() => root?.unmount())
  container?.remove()
  document.querySelector('[role="menu"]')?.remove()
  root = null
  container = null
  vi.restoreAllMocks()
})

describe('ActionMenu', () => {
  it('uses a compact accessible trigger and renders the menu outside its container', () => {
    const rendered = renderMenu()

    const trigger = rendered.querySelector('button[aria-label="Actions"]')
    click(trigger)

    expect(trigger?.className).toContain('w-8')
    expect(document.body.querySelector('[role="menu"]')?.parentElement).toBe(document.body)
  })

  it('places the menu above a trigger near the bottom of the viewport', () => {
    const rendered = renderMenu()
    const trigger = rendered.querySelector('button[aria-label="Actions"]')
    if (!trigger) throw new Error('Expected action trigger to exist')

    vi.spyOn(trigger, 'getBoundingClientRect').mockReturnValue({
      top: 650,
      bottom: 682,
      left: 500,
      right: 532,
      width: 32,
      height: 32,
      x: 500,
      y: 650,
      toJSON: () => ({}),
    })
    Object.defineProperty(window, 'innerHeight', {
      configurable: true,
      value: 768,
    })

    click(trigger)
    const menu = document.body.querySelector('[role="menu"]')
    if (!menu) throw new Error('Expected menu to exist')
    vi.spyOn(menu, 'getBoundingClientRect').mockReturnValue({
      top: 0,
      bottom: 300,
      left: 0,
      right: 200,
      width: 200,
      height: 300,
      x: 0,
      y: 0,
      toJSON: () => ({}),
    })

    act(() => window.dispatchEvent(new Event('resize')))

    expect(Number.parseFloat(menu.getAttribute('style')?.match(/top: ([^;]+)/)?.[1] || '0')).toBe(346)
  })
})
