import { describe, expect, it } from 'vitest'

import type { MenuResponse } from '../../../gui/src/lib/api'
import { parseDefaultPage, resolveDefaultPage, type Route } from '../../../gui/src/lib/router'
import { buildLaunchpadSections } from '../../../gui/src/modules/OperationsLaunchpad'

const menu: MenuResponse = {
  dynamic_menu: [],
  dynamic_menu_tree: [
    {
      id: 10,
      name: 'Inbound',
      icon: 'truck',
      weight: 1,
      pages: [
        {
          id: 101,
          name: 'purchase_orders',
          alias: 'Purchase Orders',
          weight: 1,
        },
      ],
      children: [
        {
          id: 11,
          name: 'Receiving',
          icon: 'boxes',
          weight: 1,
          parent_id: 10,
          pages: [
            {
              id: 102,
              name: 'receive_stock',
              alias: 'Receive Stock',
              weight: 1,
            },
          ],
        },
      ],
    },
  ],
  static_menu: [
    {
      id: 'admin',
      name: 'Admin',
      children: [{ id: 'admin/users', name: 'Users', url: '#/admin/users' }],
    },
  ],
}

const routeShape = (route: Route | null) => {
  if (!route) return null
  return route.type === 'dynamic'
    ? {
        type: route.type,
        pageName: route.pageName,
        query: route.params.toString(),
      }
    : { type: route.type, route: route.route, query: route.params.toString() }
}

describe('default page routing', () => {
  it.each(['/ui#/pages/purchase_orders', '#/pages/purchase_orders', '/pages/purchase_orders'])(
    'parses the supported dynamic-page form %s',
    value => {
      expect(routeShape(parseDefaultPage(value))).toEqual({
        type: 'dynamic',
        pageName: 'purchase_orders',
        query: '',
      })
    }
  )

  it.each(['/ui#/admin/users', '#/admin/users', '/admin/users'])('parses the supported admin form %s', value => {
    expect(routeShape(parseDefaultPage(value))).toEqual({
      type: 'static',
      route: '/admin/users',
      query: '',
    })
  })

  it('preserves page parameters while resolving an accessible default', () => {
    expect(routeShape(resolveDefaultPage('/ui#/pages/purchase_orders?status=open', menu))).toEqual({
      type: 'dynamic',
      pageName: 'purchase_orders',
      query: 'status=open',
    })
  })

  it('allows only routes proven accessible by the role-filtered menu', () => {
    const admin = (id: string, url: string): MenuResponse => ({
      ...menu,
      static_menu: [{ id: 'admin', name: 'Admin', children: [{ id, name: id, url }] }],
    })
    expect(routeShape(resolveDefaultPage('#/admin/pages', admin('admin/pages', '#/admin/pages')))).toEqual({
      type: 'static',
      route: '/admin/pages',
      query: '',
    })
    const users = { type: 'dynamic', pageName: 'admin_users', query: 'a=1' }
    const usersMenu = admin('admin_users', '#/pages/admin_users')
    expect(routeShape(resolveDefaultPage('/ui#/admin/users?a=1', usersMenu))).toEqual(users)
    expect(routeShape(resolveDefaultPage('/ui#/pages/admin_users?a=1', usersMenu))).toEqual(users)
    expect(resolveDefaultPage('/ui#/pages/admin_users', { ...menu, static_menu: [] })).toBeNull()
    expect(resolveDefaultPage('/pages/not_assigned', menu)).toBeNull()
    expect(resolveDefaultPage('#/admin/logs', menu)).toBeNull()
  })

  it.each([
    '',
    '/ui',
    '/pages/',
    'https://example.com/ui#/pages/purchase_orders',
    'javascript:alert(1)',
    '#/admin/../users',
    '/pages/%E0%A4%A',
  ])('rejects malformed or non-SPA default %s', value => {
    expect(parseDefaultPage(value)).toBeNull()
  })
})

describe('operations launchpad', () => {
  it('builds ordered starting points solely from loaded menu entries', () => {
    const sections = buildLaunchpadSections(menu)

    expect(sections.map(section => section.label)).toEqual(['Inbound', 'Admin'])
    expect(sections[0].links.map(link => link.label)).toEqual(['Purchase Orders', 'Receive Stock'])
    expect(routeShape(sections[0].links[1].destination)).toEqual({
      type: 'dynamic',
      pageName: 'receive_stock',
      query: '',
    })
  })

  it('returns no launch targets when the loaded menu has no accessible pages', () => {
    expect(buildLaunchpadSections({ dynamic_menu: [], static_menu: [] })).toEqual([])
  })
})
