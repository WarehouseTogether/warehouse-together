export type LinkParamMapping = { type: 'table_column' | 'url_param' | 'record_field' | 'literal'; value: string }
/** A target page: a page name, an app route such as "#/admin/pages", or a value source. */
export type LinkPage = string | { type: string; value: string }
export type LinkConfig = { link_page?: LinkPage; parameters?: Record<string, any> }
export type NavigateConfig = { page?: string; params?: Record<string, any>; open_mode?: 'direct' | 'modal' | 'side' }

// Mirrors APP_ROUTE in Web/page_system/config_validator.py.
const APP_ROUTE = /^#\/[A-Za-z0-9_\-./]*(\?[A-Za-z0-9_\-.~%=&+,:]*)?$/

/** True for a hash route inside this app ("#/admin/pages?type=label"); never javascript: or external URLs. */
export function isAppRoute(value: unknown): value is string {
  return typeof value === 'string' && APP_ROUTE.test(value) && !value.includes('//') && !value.includes('..')
}

/** A short label for a link target, for editors. */
export function describeLinkPage(page: LinkPage | undefined | null): string {
  if (!page) return ''
  if (typeof page === 'string') return page
  return page.value ? `${page.type.replace(/_/g, ' ')}: ${page.value}` : ''
}

/**
 * Resolve a link target. A string is a page name or app route; an object takes
 * the target from a value, with the same sources as link parameters.
 */
export function resolveLinkPage(
  page: LinkPage | undefined | null,
  sources: { row?: any; urlParams?: URLSearchParams; form?: Record<string, any>; record?: Record<string, unknown> } = {}
): string {
  if (!page) return ''
  if (typeof page === 'string') return page
  const key = String(page.value || '')
  let value: unknown
  if (page.type === 'table_column' || page.type === 'column') value = getNestedValue(sources.row, key)
  else if (page.type === 'url_param') value = sources.urlParams?.get(key)
  else if (page.type === 'form_field') value = sources.form?.[key]
  else if (page.type === 'record_field') value = sources.record?.[key]
  else if (page.type === 'literal') value = key
  return value == null ? '' : String(value).trim()
}

export const VIEW_NONE_VALUE = 'none'
export const VIEW_DEFAULT_VALUE = 'default'
const LEGACY_VIEW_NONE_VALUE = '__none__'
const HIDE_VIEWS_FALSE_VALUES = new Set(['0', 'false', 'no', 'off'])

// Legacy page links may include a leading slash; it is not part of the page name.
export const normalizePageName = (pageName: string): string => pageName.replace(/^\/+/, '')

function getNestedValue(source: any, path: string): string {
  if (!path) return ''
  return String(path.split('.').reduce((acc: any, part: string) => (acc ? acc[part] : undefined), source) ?? '')
}

export function preparePageParams(
  params?: URLSearchParams,
  options?: {
    defaultView?: typeof VIEW_NONE_VALUE | typeof VIEW_DEFAULT_VALUE | null
    showViews?: boolean | null
  }
): URLSearchParams {
  const next = new URLSearchParams(params ? params.toString() : '')

  if (next.get('view') === LEGACY_VIEW_NONE_VALUE) {
    next.set('view', VIEW_NONE_VALUE)
  }

  if (options?.defaultView && !next.has('view')) {
    next.set('view', options.defaultView)
  }

  if (options?.showViews != null && !next.has('show_views')) {
    next.set('show_views', options.showViews ? 'true' : 'false')
  }

  return next
}

export function buildPageHash(
  pageName: string,
  params?: URLSearchParams,
  options?: {
    defaultView?: typeof VIEW_NONE_VALUE | typeof VIEW_DEFAULT_VALUE | null
    showViews?: boolean | null
  }
): string {
  if (pageName.startsWith('#')) {
    // An app route keeps its own path; mapped parameters join its query.
    if (!isAppRoute(pageName)) return '#'
    const [path, query = ''] = pageName.split('?')
    const merged = new URLSearchParams(query)
    params?.forEach((value, key) => merged.set(key, value))
    const qs = merged.toString()
    return `${path}${qs ? `?${qs}` : ''}`
  }
  const queryIndex = pageName.indexOf('?')
  const page = queryIndex < 0 ? pageName : pageName.slice(0, queryIndex)
  const combined = new URLSearchParams(queryIndex < 0 ? '' : pageName.slice(queryIndex + 1))
  params?.forEach((value, key) => combined.set(key, value))
  const normalized = preparePageParams(combined, options)
  const encodedPage = encodeURIComponent(normalizePageName(page)).replace(/%2F/g, '/')
  const qs = normalized.toString()
  return `#/pages/${encodedPage}${qs ? `?${qs}` : ''}`
}

export function shouldShowViews(params?: URLSearchParams): boolean {
  const raw = params?.get('show_views')
  if (raw == null) return true
  return !HIDE_VIEWS_FALSE_VALUES.has(String(raw).trim().toLowerCase())
}

export function buildLinkHref(
  link: LinkConfig | string | null | undefined,
  rowOriginal: any,
  urlParams: URLSearchParams | undefined,
  record?: Record<string, unknown>
): string {
  try {
    if (!link) return '#'
    if (typeof link === 'string') return buildPageHash(link, undefined, { defaultView: VIEW_NONE_VALUE })
    const page = resolveLinkPage(link.link_page, { row: rowOriginal, urlParams, record })
    if (!page) return '#'
    const params = new URLSearchParams()
    const mappings = link.parameters || {}
    Object.entries(mappings).forEach(([paramKey, mapping]) => {
      if (mapping === undefined || mapping === null) return
      // Support modern mapping shape
      if (typeof mapping === 'object' && 'type' in mapping) {
        const typed = mapping as LinkParamMapping
        if (typed.type === 'literal') params.set(paramKey, String(typed.value ?? ''))
        else if (typed.type === 'table_column') params.set(paramKey, String(rowOriginal?.[typed.value] ?? ''))
        else if (typed.type === 'url_param') params.set(paramKey, String(urlParams?.get(typed.value) ?? ''))
        else if (typed.type === 'record_field') params.set(paramKey, String(record?.[typed.value] ?? ''))
        return
      }
      // Legacy mapping: { 'mapping-type': 'string' | 'column' | 'default', value?: any, column?: string }
      if (typeof mapping === 'object') {
        const legacy: any = mapping
        let type: string | null = legacy.type || legacy['mapping-type'] || null
        const val: any = legacy.value
        if (type === 'default') return // skip
        if (type === 'string') type = 'literal'
        if (type === 'column') type = 'table_column'
        if (type === 'literal') params.set(paramKey, String(val ?? ''))
        else if (type === 'table_column') params.set(paramKey, getNestedValue(rowOriginal, val ?? legacy.column))
        else if (type === 'url_param') params.set(paramKey, String(urlParams?.get(val) ?? ''))
        else if ('column' in legacy) params.set(paramKey, getNestedValue(rowOriginal, legacy.column))
        else params.set(paramKey, String(val ?? ''))
        return
      }
      // String placeholder mapping like "{id}" or literal string
      const stringVal = String(mapping)
      const replaced = stringVal.replace(/\{([\w.]+)\}/g, (_, field) => getNestedValue(rowOriginal, field))
      params.set(paramKey, replaced)
    })
    return buildPageHash(page, params, { defaultView: VIEW_NONE_VALUE })
  } catch {
    return '#'
  }
}

export function resolveOpenMode(link: any): 'direct' | 'modal' | 'side' {
  try {
    if (link && typeof link === 'object') {
      const m = String((link as any).open_mode || 'direct').toLowerCase()
      if (m === 'modal' || m === 'side') return m as any
    }
  } catch {}
  return 'direct'
}

export function openLink(args: {
  link: any
  rowOriginal?: any
  record?: Record<string, unknown>
  urlParams?: URLSearchParams
  title?: string
  setOverlay?: (o: { mode: 'modal' | 'side'; title: string; page: string; params: URLSearchParams }) => void
  closeAllOverlays?: () => void
}) {
  const { link, rowOriginal, record, urlParams, title, setOverlay, closeAllOverlays } = args
  const href = buildLinkHref(link, rowOriginal, urlParams, record)
  const mode = resolveOpenMode(link)
  // App routes are other parts of the app, not pages, so they always open directly.
  if (!href || href === '#' || mode === 'direct' || !setOverlay || !href.startsWith('#/pages/')) {
    if (href && href !== '#') {
      // Ensure any overlays are dismissed so the new page is visible
      if (typeof closeAllOverlays === 'function') closeAllOverlays()
      window.location.hash = href
    }
    return
  }
  try {
    const url = new URL(href.slice(1), 'http://local')
    const targetPage = normalizePageName(decodeURIComponent(url.pathname.slice('/pages/'.length)))
    const params = preparePageParams(new URLSearchParams(url.searchParams as any), { showViews: false })
    setOverlay({ mode: mode === 'modal' ? 'modal' : 'side', title: title || targetPage, page: targetPage, params })
  } catch {
    if (typeof closeAllOverlays === 'function') closeAllOverlays()
    window.location.hash = href
  }
}

export function openNavigation(args: {
  navigate: NavigateConfig | null | undefined
  title?: string
  setOverlay?: (o: { mode: 'modal' | 'side'; title: string; page: string; params: URLSearchParams }) => void
  closeAllOverlays?: () => void
}) {
  const { navigate, title, setOverlay, closeAllOverlays } = args
  if (!navigate || !navigate.page) return

  const params = new URLSearchParams()
  Object.entries(navigate.params || {}).forEach(([key, value]) => {
    if (value === undefined || value === null) return
    if (typeof value === 'object') {
      params.set(key, JSON.stringify(value))
      return
    }
    params.set(key, String(value))
  })

  const openMode = resolveOpenMode({ open_mode: navigate.open_mode || 'direct' })
  const href = buildPageHash(navigate.page, params, { defaultView: VIEW_NONE_VALUE })
  if (href === '#') return
  if (openMode === 'direct' || !setOverlay || !href.startsWith('#/pages/')) {
    if (typeof closeAllOverlays === 'function') closeAllOverlays()
    window.location.hash = href
    return
  }

  const url = new URL(href.slice(1), 'http://local')
  setOverlay({
    mode: openMode === 'modal' ? 'modal' : 'side',
    title: title || navigate.page,
    page: normalizePageName(decodeURIComponent(url.pathname.slice('/pages/'.length))),
    params: preparePageParams(url.searchParams, { showViews: false }),
  })
}
