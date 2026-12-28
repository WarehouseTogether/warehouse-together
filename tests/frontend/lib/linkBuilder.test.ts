import { afterEach, describe, expect, it, vi } from 'vitest'
import { buildLinkHref, buildPageHash, openLink, openNavigation } from '../../../gui/src/lib/linkBuilder'
import { navigate, parseHash } from '../../../gui/src/lib/router'
import orderFlow from '../../../Web/page_system/catalog/pages/orders/order_flo.json'
import receiptLines from '../../../Web/page_system/catalog/pages/receiving/inventory_receipt_lines.json'

afterEach(() => window.history.replaceState(null, '', '/'))

describe('configured page links preserve their destination and record identity', () => {
  it.each(orderFlow.nodes.filter(node => node.link_page?.includes('?')))(
    'keeps the configured wave filter separate from the page name ($id)', node => {
      window.location.hash = buildPageHash(node.link_page!, undefined, { defaultView: 'none' })
      const route = parseHash()
      expect(route).toMatchObject({ type: 'dynamic', pageName: 'view_waves' })
      const expected = new URLSearchParams(node.link_page!.split('?')[1])
      expect(route.params.get('filters')).toBe(expected.get('filters'))
      expect(JSON.parse(route.params.get('filters')!).wave_profile_name.value).toMatch(/^(eCom Singles|eCom Multi Line|Store Picks|Transfer Orders)$/)
      expect(route.params.get('view')).toBe('none')
    }
  )

  it('merges explicit parameters over embedded values without losing other filters', () => {
    const explicit = new URLSearchParams('id=42&view=default')
    window.location.hash = buildPageHash('/orders?id=old&keep=a%2Bb', explicit, { defaultView: 'none' })
    expect(parseHash()).toEqual({ type: 'dynamic', pageName: 'orders', params: new URLSearchParams('id=42&keep=a%2Bb&view=default') })
    expect(explicit.toString()).toBe('id=42&view=default')
  })

  it('resolves the legacy receipt shipment column mapping', () => {
    const link = receiptLines.elements.table.columns.inbound_shipment_reference.link
    window.location.hash = buildLinkHref(link, { inbound_shipment_reference: 'Inbound / 01' }, undefined)
    expect(parseHash().params.get('reference')).toBe('Inbound / 01')
  })

  it('preserves zero and false literal values', () => {
    window.location.hash = buildLinkHref({ link_page: 'records', parameters: {
      zero: { type: 'literal', value: 0 }, flag: { 'mapping-type': 'string', value: false }
    } }, {}, undefined)
    expect(parseHash().params.get('zero')).toBe('0')
    expect(parseHash().params.get('flag')).toBe('false')
  })

  it.each(['modal', 'side'] as const)('preserves query parameters when opening a %s overlay', mode => {
    const setOverlay = vi.fn()
    openLink({ link: { link_page: 'records?id=7', open_mode: mode }, setOverlay })
    expect(setOverlay.mock.calls[0][0].page).toBe('records')
    expect(setOverlay.mock.calls[0][0].params.get('id')).toBe('7')
    openNavigation({ navigate: { page: 'records?id=7', open_mode: mode, params: { receipt_id: 12 } }, setOverlay })
    const result = setOverlay.mock.calls[1][0]
    expect(result.page).toBe('records')
    expect(result.params.get('id')).toBe('7')
    expect(result.params.get('receipt_id')).toBe('12')
    expect(result.params.get('show_views')).toBe('false')
  })

  it('takes values from the record a list is shown in', () => {
    const link = { link_page: 'add_orders', parameters: {
      wave_id: { type: 'record_field', value: 'id' }, line: { type: 'table_column', value: 'id' }, none: { type: 'record_field', value: 'x' }
    } } as any
    window.location.hash = buildLinkHref(link, { id: 'L1' }, undefined, { id: 0 })
    expect(Object.fromEntries(parseHash().params)).toMatchObject({ wave_id: '0', line: 'L1', none: '' })
  })

  it('navigates with both embedded and explicit query parameters', () => {
    navigate({ type: 'dynamic', pageName: 'records?id=7', params: new URLSearchParams('receipt_id=12') })
    expect(parseHash()).toEqual({ type: 'dynamic', pageName: 'records', params: new URLSearchParams('id=7&receipt_id=12') })
  })
})
