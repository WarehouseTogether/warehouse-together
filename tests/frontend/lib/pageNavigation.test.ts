import { afterEach, describe, expect, it } from 'vitest'
import { buildPageHash, openLink } from '../../../gui/src/lib/linkBuilder'
import { navigate, parseDefaultPage, parseHash } from '../../../gui/src/lib/router'

afterEach(() => window.history.replaceState(null, '', '/'))

describe('legacy page names with leading slashes', () => {
  it.each(['/create_po', '//create_po', 'create_po'])('builds a canonical hash for %s', name => {
    expect(buildPageHash(name, new URLSearchParams('view=none&show_views=false')))
      .toBe('#/pages/create_po?view=none&show_views=false')
    navigate({ type: 'dynamic', pageName: name, params: new URLSearchParams('po_number=PO1') })
    expect(window.location.hash).toBe('#/pages/create_po?po_number=PO1')
  })

  it('accepts existing bookmarked hashes and default pages without losing parameters', () => {
    window.history.replaceState(null, '', '/ui#/pages//create_po?view=none&show_views=false')
    expect(parseHash()).toEqual({ type: 'dynamic', pageName: 'create_po', params: new URLSearchParams('view=none&show_views=false') })
    expect(parseDefaultPage('/ui#/pages//create_po')?.type).toBe('dynamic')
    expect(parseDefaultPage('/ui#/pages//create_po')).toMatchObject({ pageName: 'create_po' })
  })

  it.each(['create_po', '/create_po'])('opens modal links to %s using the canonical page name', name => {
    let overlay: any
    openLink({ link: { link_page: name, open_mode: 'modal' }, setOverlay: value => { overlay = value } })
    expect(overlay.page).toBe('create_po')
    expect(overlay.params.toString()).toBe('view=none&show_views=false')
  })
})
