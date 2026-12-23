import { afterEach, describe, expect, it } from 'vitest'
import {
  buildLinkHref,
  buildPageHash,
  isAppRoute,
  openLink,
  openNavigation,
  resolveLinkPage,
} from '../../../gui/src/lib/linkBuilder'
import { renderMessageTemplate } from '../../../gui/src/lib/actionMessage'
import { safeImageUrl } from '../../../gui/src/lib/safeUrl'
import messageCases from '../../fixtures/page_system/message_templates.json'

afterEach(() => window.history.replaceState(null, '', '/'))

describe('link targets from values and app routes', () => {
  it.each([
    ['#/admin/pages?type=label', true],
    ['#/pages/users?view=none', true],
    ['javascript:alert(1)', false],
    ['#javascript:alert(1)', false],
    ['#//evil.example', false],
    ['#/a/../../x', false],
    ['https://evil.example', false],
  ])('isAppRoute(%s) is %s', (value, ok) => expect(isAppRoute(value)).toBe(ok))

  it('resolves the target page from a row, URL parameter or form value', () => {
    const row = { page_name: 'edit_label', nested: { page: 'x' } }
    expect(resolveLinkPage({ type: 'table_column', value: 'page_name' }, { row })).toBe('edit_label')
    expect(resolveLinkPage({ type: 'table_column', value: 'nested.page' }, { row })).toBe('x')
    expect(resolveLinkPage({ type: 'url_param', value: 'p' }, { urlParams: new URLSearchParams('p=users') })).toBe('users')
    expect(resolveLinkPage({ type: 'form_field', value: 'f' }, { form: { f: 'orders' } })).toBe('orders')
    expect(resolveLinkPage({ type: 'table_column', value: 'missing' }, { row })).toBe('')
    expect(resolveLinkPage('users')).toBe('users')
  })

  it('builds links whose page comes from the row', () => {
    const link = { link_page: { type: 'table_column', value: 'page_name' }, parameters: { id: { type: 'table_column', value: 'id' } } }
    expect(buildLinkHref(link, { page_name: 'edit_label', id: 4 }, undefined)).toBe('#/pages/edit_label?id=4&view=none')
    expect(buildLinkHref(link, { id: 4 }, undefined)).toBe('#')
  })

  it('links to app routes inside the app and refuses anything else', () => {
    expect(buildPageHash('#/admin/pages?type=label')).toBe('#/admin/pages?type=label')
    expect(buildPageHash('#/admin/pages', new URLSearchParams('type=report'))).toBe('#/admin/pages?type=report')
    expect(buildPageHash('#javascript:alert(1)')).toBe('#')
    const row = { route: 'javascript:alert(1)' }
    expect(buildLinkHref({ link_page: { type: 'table_column', value: 'route' } }, row, undefined)).toBe(
      '#/pages/javascript%3Aalert(1)?view=none'
    )
    expect(buildLinkHref({ link_page: { type: 'table_column', value: 'route' } }, { route: '#//evil' }, undefined)).toBe('#')
  })

  it('opens app routes directly even when a popover was configured', () => {
    let overlay = false
    openLink({ link: { link_page: '#/admin/printing', open_mode: 'modal' }, setOverlay: () => (overlay = true) })
    expect(overlay).toBe(false)
    expect(window.location.hash).toBe('#/admin/printing')
    openNavigation({ navigate: { page: '#/admin/pages', params: { type: 'label' }, open_mode: 'side' }, setOverlay: () => (overlay = true) })
    expect(overlay).toBe(false)
    expect(window.location.hash).toBe('#/admin/pages?type=label')
    window.location.hash = '#/start'
    openNavigation({ navigate: { page: '#bad' } })
    expect(window.location.hash).toBe('#/start')
  })
})

describe('confirm text placeholders', () => {
  it.each(messageCases)('$template', ({ template, values, expected }) =>
    expect(renderMessageTemplate(template, values as Record<string, unknown>)).toBe(expected)
  )
})

describe('image preview URLs', () => {
  it.each([
    ['https://cdn.example/logo.png', 'https://cdn.example/logo.png'],
    ['http://cdn.example/logo.png', 'http://cdn.example/logo.png'],
    ['/static/logo.png', '/static/logo.png'],
    ['images/logo.png', 'images/logo.png'],
    ['javascript:alert(1)', null],
    ['data:image/png;base64,AAAA', null],
    ['//evil.example/x.png', null],
    [' JaVaScRiPt:alert(1)', null],
    ['', null],
    [42, null],
  ])('safeImageUrl(%s)', (value, expected) => expect(safeImageUrl(value)).toBe(expected))
})
