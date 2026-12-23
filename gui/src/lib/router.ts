import React from 'react'

import type { DynamicMenuFolder, MenuItem, MenuResponse } from './api'
import { adminRedirectPage } from './adminRedirects'
import { buildPageHash, normalizePageName } from './linkBuilder'
import { confirmLeave, hasUnsavedChanges } from './unsavedChanges'

export type Route =
  | { type: 'dynamic'; pageName: string; params: URLSearchParams }
  | { type: 'static'; route: string; params: URLSearchParams }

const URI_SCHEME = /^[a-z][a-z\d+.-]*:/i

const hasInvalidRouteCharacter = (value: string): boolean => {
  return Array.from(value).some(character => {
    const codePoint = character.codePointAt(0) || 0
    return codePoint <= 31 || codePoint === 127
  })
}

const decodeRoutePath = (value: string): string | null => {
  try {
    return decodeURIComponent(value)
  } catch {
    return null
  }
}

/**
 * Parse the SPA-shaped values supported by the user default-page setting.
 * This deliberately accepts only internal dynamic pages and admin routes;
 * menu access is checked separately by resolveDefaultPage.
 */
export const parseDefaultPage = (value: string | null | undefined): Route | null => {
  const raw = value?.trim() || ''
  if (!raw || hasInvalidRouteCharacter(raw) || raw.startsWith('//') || URI_SCHEME.test(raw)) return null

  let internal = raw
  if (internal.startsWith('/ui#')) internal = internal.slice('/ui#'.length)
  else if (internal.startsWith('#')) internal = internal.slice(1)
  else if (internal.startsWith('/ui/')) internal = internal.slice('/ui'.length)
  else if (internal === '/ui') return null

  if (!internal.startsWith('/') || internal.includes('#')) return null

  const queryIndex = internal.indexOf('?')
  const encodedPath = queryIndex === -1 ? internal : internal.slice(0, queryIndex)
  const query = queryIndex === -1 ? '' : internal.slice(queryIndex + 1)
  const path = decodeRoutePath(encodedPath)
  if (!path) return null

  if (path.startsWith('/pages/')) {
    const pageName = normalizePageName(path.slice('/pages/'.length))
    if (!pageName) return null
    return { type: 'dynamic', pageName, params: new URLSearchParams(query) }
  }

  if (path === '/admin' || path.startsWith('/admin/')) {
    if (path.includes('//') || path.split('/').some(segment => segment === '.' || segment === '..')) return null
    return { type: 'static', route: path, params: new URLSearchParams(query) }
  }

  return null
}

/** An admin route whose screen is now a page becomes that page, keeping its parameters. */
export const currentRoute = (route: Route | null): Route | null => {
  const pageName = route?.type === 'static' ? adminRedirectPage(route.route) : null
  return route && pageName ? { type: 'dynamic', pageName, params: route.params } : route
}

const collectDynamicPageNames = (folders: DynamicMenuFolder[], pageNames: Set<string>) => {
  folders.forEach(folder => {
    folder.pages.forEach(page => pageNames.add(page.name))
    collectDynamicPageNames(folder.children || [], pageNames)
  })
}

const collectStaticMenu = (items: MenuItem[], routes: Set<string>, pageNames: Set<string>) => {
  items.forEach(item => {
    if (item.children?.length) {
      collectStaticMenu(item.children, routes, pageNames)
      return
    }

    const parsed = currentRoute(parseDefaultPage(item.url))
    if (parsed?.type === 'dynamic') pageNames.add(parsed.pageName)
    if (parsed?.type === 'static') routes.add(parsed.route.replace(/^\//, ''))
  })
}

/** Resolve a configured default only when the role-filtered menu proves it is accessible. */
export const resolveDefaultPage = (value: string | null | undefined, menu: MenuResponse): Route | null => {
  const parsed = currentRoute(parseDefaultPage(value))
  if (!parsed) return null

  const staticRoutes = new Set<string>()
  const pageNames = new Set<string>()
  collectStaticMenu(menu.static_menu, staticRoutes, pageNames)

  if (parsed.type === 'dynamic') {
    collectDynamicPageNames(menu.dynamic_menu_tree?.length ? menu.dynamic_menu_tree : menu.dynamic_menu, pageNames)
    return pageNames.has(parsed.pageName) ? parsed : null
  }

  return staticRoutes.has(parsed.route.replace(/^\//, '')) ? parsed : null
}

export const parseHash = (): Route => {
  const raw = window.location.hash || ''
  const text = raw.startsWith('#') ? raw.slice(1) : raw
  const [path, query] = text.split('?')
  const params = new URLSearchParams(query || '')
  if (path && path.startsWith('/pages/')) {
    return { type: 'dynamic', pageName: normalizePageName(decodeURIComponent(path.slice('/pages/'.length))), params }
  }
  return { type: 'static', route: decodeURIComponent(path || 'inventory'), params }
}

export const navigate = (route: Route) => {
  const base =
    route.type === 'dynamic'
      ? buildPageHash(route.pageName, route.params)
      : `#${encodeURIComponent(route.route).replace(/%2F/g, '/')}`
  const qs = route.params.toString()
  const nextHash = route.type === 'static' && qs ? `${base}?${qs}` : base
  if (window.location.hash !== nextHash) {
    window.location.hash = nextHash
  }
}

const sameRoute = (a: Route, b: Route) =>
  (a.type === 'dynamic' && b.type === 'dynamic'
    ? a.pageName === b.pageName
    : a.type === 'static' && b.type === 'static' && a.route === b.route) && a.params.toString() === b.params.toString()

export function useHashRoute() {
  const [route, setRouteState] = React.useState<Route>(() => parseHash())
  const routeRef = React.useRef(route)
  routeRef.current = route
  const updateRoute = React.useCallback((next: Route) => {
    if (next.type === 'dynamic') next = { ...next, pageName: normalizePageName(next.pageName) }
    setRouteState(current => (sameRoute(current, next) ? current : next))
  }, [])
  React.useEffect(() => {
    let asking = false
    const onChange = async (event: Event) => {
      if (asking) return
      if (hasUnsavedChanges() && !sameRoute(routeRef.current, parseHash())) {
        // The address has already changed (Back, or a link): put it back to stay.
        // Ask once the change is over (hashchange follows popstate), as it closes open dialogs.
        if (event.type === 'popstate') return
        asking = true
        await new Promise(resolve => setTimeout(resolve))
        const leave = await confirmLeave()
        asking = false
        if (!leave) return navigate(routeRef.current)
      }
      updateRoute(parseHash())
    }
    window.addEventListener('popstate', onChange)
    window.addEventListener('hashchange', onChange)
    return () => {
      window.removeEventListener('popstate', onChange)
      window.removeEventListener('hashchange', onChange)
    }
  }, [updateRoute])
  const setRoute = React.useCallback(
    (r: Route) => {
      const go = () => {
        updateRoute(r)
        navigate(r)
      }
      if (hasUnsavedChanges()) void confirmLeave().then(leave => leave && go())
      else go()
    },
    [updateRoute]
  )
  return { route, setRoute }
}
