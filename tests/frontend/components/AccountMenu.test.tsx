import React, { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'

import AccountMenu from '../../../gui/src/components/AccountMenu'
import type { CurrentUser } from '../../../gui/src/lib/api'

;(globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const makeUser = (roles: string[]): CurrentUser => ({
  id: 1,
  email: 'operator@example.com',
  username: 'Operator',
  roles,
  default_page: null,
  handset_token: null,
  force_password_change: false,
})

let root: Root | null = null
let container: HTMLDivElement | null = null

function click(element: Element | null) {
  if (!element) throw new Error('Expected element to exist')
  act(() => element.dispatchEvent(new MouseEvent('click', { bubbles: true })))
}

function renderMenu(user: CurrentUser, designMode: boolean, onDesignModeChange = vi.fn()) {
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  act(() => {
    root?.render(
      <AccountMenu
        user={user}
        onChangePassword={vi.fn()}
        designMode={designMode}
        onDesignModeChange={onDesignModeChange}
      />
    )
  })
  click(container.querySelector('[aria-label="Account menu"]'))
  return { container, onDesignModeChange }
}

afterEach(() => {
  act(() => root?.unmount())
  container?.remove()
  root = null
  container = null
})

describe('AccountMenu design mode control', () => {
  it('does not expose authoring controls to non-admin users', () => {
    const rendered = renderMenu(makeUser(['receiver']), true)

    expect(rendered.container.textContent).not.toContain('Design mode')
    expect(rendered.container.textContent).not.toContain('Edit pages and process flows')
  })

  it('lets an admin deliberately enter Design mode', () => {
    const rendered = renderMenu(makeUser(['admin']), false)
    const enter = Array.from(rendered.container.querySelectorAll('button')).find(button =>
      button.textContent?.includes('Enter Design mode')
    )

    expect(enter?.getAttribute('aria-checked')).toBe('false')
    click(enter || null)
    expect(rendered.onDesignModeChange).toHaveBeenCalledWith(true)
  })

  it('offers an explicit return to operations while Design mode is active', () => {
    const rendered = renderMenu(makeUser(['admin']), true)
    const exit = Array.from(rendered.container.querySelectorAll('button')).find(button =>
      button.textContent?.includes('Exit Design mode')
    )

    expect(exit?.getAttribute('aria-checked')).toBe('true')
    click(exit || null)
    expect(rendered.onDesignModeChange).toHaveBeenCalledWith(false)
  })
})
