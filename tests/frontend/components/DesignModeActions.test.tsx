import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'

import DesignModeActions from '../../../gui/src/components/DesignModeActions'

function renderActions(canConfigurePage: boolean) {
  document.body.innerHTML = renderToStaticMarkup(
    <DesignModeActions canConfigurePage={canConfigurePage} onConfigurePage={vi.fn()} onExit={vi.fn()} />
  )
}

describe('DesignModeActions responsive placement', () => {
  it('keeps compact configuration in the header and reserves floating placement for desktop', () => {
    renderActions(true)

    const compact = document.querySelector('[data-authoring-action="compact-configure-page"]')
    const desktop = document.querySelector('[data-authoring-action="desktop-configure-page"]')

    expect(compact?.classList.contains('lg:hidden')).toBe(true)
    expect(compact?.classList.contains('fixed')).toBe(false)
    expect(desktop?.classList.contains('hidden')).toBe(true)
    expect(desktop?.classList.contains('lg:grid')).toBe(true)
    expect(desktop?.classList.contains('fixed')).toBe(true)
    expect(desktop?.classList.contains('bottom-4')).toBe(true)
  })

  it('does not render either configuration action without an active dynamic page', () => {
    renderActions(false)

    expect(document.querySelectorAll('[data-authoring-action]').length).toBe(0)
    expect(document.querySelector('[aria-label="Exit Design mode"]')).toBeTruthy()
  })
})
