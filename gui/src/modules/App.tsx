import { DelayedLoading } from '../components/core/DelayedLoading'
import React, { useCallback, useMemo, useRef, useEffect, useState } from 'react'
import {
  LayoutDashboard,
  Boxes,
  Package,
  Truck,
  Link as LinkIcon,
  Users,
  ChevronRight,
  ChevronDown,
  RefreshCw,
  Smartphone,
  BookOpen,
  Loader2,
  Menu as MenuIcon,
  X,
} from 'lucide-react'
import { getIconForName } from '../lib/icons'
import { confirmDialog, confirmDiscardLayout } from '../lib/dialogs'
// import Inventory from './Inventory' // Temporarily disabled for URL routing implementation
import {
  getWhoAmI,
  getMenu,
  getBranding,
  searchGlobalSources,
  type CurrentUser,
  type GlobalSearchResult,
  type MenuItem,
  type MenuResponse,
  type DynamicMenuFolder,
  type PageConfig,
} from '../lib/api'
import PageEditorPopover from './PageEditorPopover'
import { ErrorBoundary } from '../components/core/ErrorBoundary'
import { PageTransition } from '../components/core/PageTransition'
import { DialogOverlay } from '../components/core/DialogOverlay'
import { useHashRoute, resolveDefaultPage } from '../lib/router'
import { confirmLeave } from '../lib/unsavedChanges'
import { PageSystemProvider } from '../providers/PageSystemProvider'
import { PageOverlayStack } from '../providers/PageOverlayStack'
import { usePageSystem } from '../providers/PageSystemContext'
import { getAdminSettings } from '../lib/api'
import Login from './Login'
import AdminApp from './AdminApp'
import { PageGuidancePreferencesProvider } from '../providers/PageGuidancePreferences'
import AccountMenu from '../components/AccountMenu'
import DemoGuide, { isDemoVisitor, rememberDemoGuideClosed, wasDemoGuideClosed } from '../components/DemoGuide'
import DemoTour from '../components/DemoTour'
import ChangePasswordModal from './ChangePasswordModal'
import ChooseOwnPassword from './ChooseOwnPassword'
import UserSettingsPage from './UserSettingsPage'
import OperationsLaunchpad from './OperationsLaunchpad'
import { canUseDesignMode, DEFAULT_DESIGN_MODE, resolveDesignMode } from '../lib/designMode'
import PageAssistant from '../components/PageAssistant'
import DesignModeActions from '../components/DesignModeActions'
import PageRouter from './PageRouter'
import { openChatsFor } from '../lib/agentChat'
import HandsetProcessHandoff, { type HandsetHandoffStep } from './HandsetProcessHandoff'

type NavItem = { key: string; label: string; icon: React.ReactNode; url?: string; name?: string }
type NavBranch = { key: string; label: string; icon: React.ReactNode; items: NavNode[] }
type NavNode = NavItem | NavBranch
type NavGroup = NavBranch

const PageManager = React.lazy(() => import('./PageManager'))
const HandsetTerminal = React.lazy(() => import('./HandsetTerminal'))
const VirtualHandset = React.lazy(() => import('./VirtualHandset'))

// getIconForName is imported from ../lib/icons and supports direct lucide names and common MDI fallbacks

// Convert Flask static admin menu items (supports nested folders, e.g. Global Settings).
const convertStaticMenuItems = (items: MenuItem[]): NavNode[] => {
  return items.map(item => {
    if (item.children && item.children.length > 0) {
      return {
        key: item.id,
        label: item.name,
        icon: getIconForName(item.icon),
        items: convertStaticMenuItems(item.children),
      }
    }
    return {
      key: item.id,
      label: item.name,
      icon: getIconForName(item.icon),
      url: item.url,
    }
  })
}

const isNavBranch = (node: NavNode): node is NavBranch => {
  return 'items' in node
}

/** Keys of the branches above a page, outermost first; null if the page is not below them. */
const findBranchPath = (nodes: NavNode[], key: string): string[] | null => {
  for (const node of nodes) {
    if (!isNavBranch(node)) {
      if (node.key === key) return []
      continue
    }
    const below = findBranchPath(node.items, key)
    if (below) return [node.key, ...below]
  }
  return null
}

const countNavItems = (nodes: NavNode[]): number => {
  return nodes.reduce((total, node) => total + (isNavBranch(node) ? countNavItems(node.items) : 1), 0)
}

const collectRouteLabels = (nodes: NavNode[], labels: Record<string, string>) => {
  nodes.forEach(node => {
    if (isNavBranch(node)) {
      collectRouteLabels(node.items, labels)
      return
    }
    labels[node.key] = node.label
  })
}

const filterNavNodes = (nodes: NavNode[], query: string, ancestorMatched = false): NavNode[] => {
  return nodes.flatMap(node => {
    const matched = ancestorMatched || node.label.toLowerCase().includes(query)
    if (isNavBranch(node)) {
      if (matched) return [{ ...node }]
      const filteredItems = filterNavNodes(node.items, query, matched)
      return filteredItems.length ? [{ ...node, items: filteredItems }] : []
    }
    return matched ? [node] : []
  })
}

const convertDynamicFolder = (folder: DynamicMenuFolder): NavGroup => ({
  key: `folder:${folder.id}`,
  label: folder.name,
  icon: getIconForName(folder.icon),
  items: [
    ...(folder.children || []).map(convertDynamicFolder),
    ...folder.pages.map(page => ({
      key: page.name,
      label: page.alias,
      icon: <Package className="h-4 w-4" />,
      name: page.name, // Use name for React routing instead of url
    })),
  ],
})

// Convert Flask dynamic menu to nav groups (tree when available, flat fallback otherwise)
const convertDynamicMenu = (dynamicMenu: DynamicMenuFolder[]): NavGroup[] => {
  return dynamicMenu.map(convertDynamicFolder)
}

// Fallback static nav groups for when menu hasn't loaded
const FALLBACK_NAV_GROUPS: NavGroup[] = [
  {
    key: 'fallback:operations',
    label: 'Operations',
    icon: <Boxes className="h-4 w-4" />,
    items: [{ key: 'inventory', label: 'Inventory', icon: <Boxes className="h-4 w-4" /> }],
  },
]

function cls(...a: Array<string | false | null | undefined>) {
  return a.filter(Boolean).join(' ')
}

function AppContent() {
  // Routing
  const { route, setRoute } = useHashRoute()
  const enteredWithExplicitRoute = useRef(Boolean(window.location.hash))
  const [defaultPageHandled, setDefaultPageHandled] = useState(false)
  const { refreshToken, refreshPages, overlays } = usePageSystem()
  const [pageRestart, setPageRestart] = useState(0)
  const [dashboardBusy, setDashboardBusy] = useState(false)
  const dynamicPageName = route.type === 'dynamic' ? route.pageName : null
  const urlParams = route.params
  const isOperationsLanding =
    route.type === 'static' && route.route.replace(/^\//, '') === 'inventory' && !window.location.hash
  const [openGroups, setOpenGroups] = useState<Set<string>>(new Set())
  const [menuQuery, setMenuQuery] = useState('')
  const [globalSearchResults, setGlobalSearchResults] = useState<GlobalSearchResult[]>([])
  const [globalSearchError, setGlobalSearchError] = useState<string | null>(null)
  const searchRef = useRef<HTMLInputElement>(null)
  const [user, setUser] = useState<CurrentUser | null>(null)
  openChatsFor(user?.id ?? null)
  const [authChecked, setAuthChecked] = useState(false)
  const [menuData, setMenuData] = useState<MenuResponse | null>(null)
  const [menuLoaded, setMenuLoaded] = useState(false)
  const [mobileNavigationOpen, setMobileNavigationOpen] = useState(false)
  const [designMode, setDesignMode] = useState(DEFAULT_DESIGN_MODE)
  const [assistantDraft, setAssistantDraft] = useState<PageConfig | null>(null)
  const [showAssistant, setShowAssistant] = useState(false)
  const [showEditor, setShowEditor] = useState(false)
  const [changePasswordOpen, setChangePasswordOpen] = useState(false)
  const [loadedPageConfig, setLoadedConfig] = useState<PageConfig | null>(null)
  const loadedConfig = loadedPageConfig?.page.name === dynamicPageName ? loadedPageConfig : null
  const [layoutDraft, setLayoutDraft] = useState<PageConfig | null>(null)
  const hasDraft = !!layoutDraft
  const draftId = Number(urlParams.get('draft_v')) || undefined
  function setDraftVersion(id?: number) {
    if (!dynamicPageName) return
    const params = new URLSearchParams(urlParams)
    if (id) params.set('draft_v', String(id))
    else params.delete('draft_v')
    setRoute({ type: 'dynamic', pageName: dynamicPageName, params })
  }
  const closeAssistant = () => {
    if (draftId) setDraftVersion()
    setShowAssistant(false)
    setAssistantDraft(null)
  }
  const requestedPage = useRef(dynamicPageName)
  requestedPage.current = dynamicPageName
  const handlePageConfigLoaded = useCallback((config: PageConfig) => {
    if (config.page.name === requestedPage.current) setLoadedConfig(config)
  }, [])
  const handlePageParamsChange = useCallback(
    (next: Parameters<typeof setRoute>[0]) => {
      if (next.type === 'dynamic' && next.pageName === requestedPage.current) setRoute(next)
    },
    [setRoute]
  )
  useEffect(() => {
    if (draftId && loadedConfig && canUseDesignMode(user)) {
      setDesignMode(true)
      setShowAssistant(true)
    }
  }, [draftId, loadedConfig, user])
  const [brandingLogoUrl, setBrandingLogoUrl] = useState<string | null>(null)
  const [passwordReset, setPasswordReset] = useState<boolean>()
  // Kept only until a temporary password has been replaced, so it is not asked for twice.
  const signInPassword = useRef<string | null>(null)
  const mobileSearchRef = useRef<HTMLInputElement>(null)
  const mobileNavigationCloseRef = useRef<HTMLButtonElement>(null)

  const handleDesignModeChange = async (enabled: boolean) => {
    if (!enabled && hasDraft && !(await confirmDiscardLayout())) return
    if (!enabled && draftId) setDraftVersion()
    setDesignMode(resolveDesignMode(user, enabled))
  }

  useEffect(() => {
    if (!canUseDesignMode(user)) setDesignMode(false)
  }, [user])

  useEffect(() => {
    if (designMode) return
    setShowEditor(false)
    setShowAssistant(false)
    setAssistantDraft(null)
    setLayoutDraft(null)
  }, [designMode])

  // Authoring state belongs to one page, even while its content is retained during navigation.
  useEffect(() => {
    setShowEditor(false)
    setShowAssistant(false)
    setAssistantDraft(null)
    setLayoutDraft(null)
    if (!dynamicPageName) {
      setLoadedConfig(null)
    }
  }, [dynamicPageName])

  // Public demo only: where a first-time visitor begins.
  const demoVisitor = isDemoVisitor(user)
  const [showDemoGuide, setShowDemoGuide] = useState(false)
  const [showDemoTour, setShowDemoTour] = useState(false)
  useEffect(() => {
    if (user && isDemoVisitor(user)) setShowDemoGuide(!wasDemoGuideClosed(user))
  }, [user])
  const closeDemoGuide = () => {
    if (user) rememberDemoGuideClosed(user)
    setShowDemoGuide(false)
  }

  // Virtual handset state
  const [showVirtualHandset, setShowVirtualHandset] = useState(false)
  const [handsetHandoff, setHandsetHandoff] = useState<HandsetHandoffStep | null>(null)

  // Handset endpoint mode. The Flask template sets IS_HANDSET_ENDPOINT,
  // while the Vite dev server only gives us the browser path.
  const isHandsetEndpoint =
    (window as any).IS_HANDSET_ENDPOINT === true || window.location.pathname.replace(/\/+$/, '') === '/handset'

  // Force handset route only on the dedicated full-screen handset endpoint.
  // `#/handset` is also a valid in-app GUI route, so leave it alone under `/ui`.
  useEffect(() => {
    if (isHandsetEndpoint) {
      if (route.type !== 'static' || route.route !== 'handset') {
        setRoute({ type: 'static', route: 'handset', params: new URLSearchParams() })
      }
    }
  }, [isHandsetEndpoint, route, setRoute])
  const [virtualHandsetPosition, setVirtualHandsetPosition] = useState({ x: 100, y: 100 })
  const [virtualHandsetMinimized, setVirtualHandsetMinimized] = useState(false)
  const [virtualHandsetSize, setVirtualHandsetSize] = useState({ width: 400, height: 500 })
  const [pendingInstallId, setPendingInstallId] = useState<number | null>(null)

  // Center the virtual handset on screen, shrinking it to fit a phone
  const centerVirtualHandset = useCallback(() => {
    const width = Math.min(virtualHandsetSize.width, window.innerWidth)
    const height = Math.min(virtualHandsetSize.height, window.innerHeight)
    setVirtualHandsetSize({ width, height })
    setVirtualHandsetPosition({
      x: (window.innerWidth - width) / 2,
      y: (window.innerHeight - height) / 2,
    })
  }, [virtualHandsetSize])

  // Handler to start a process in the virtual handset (reusable from anywhere in the app).
  // Stable, because PageRouter is memoised and receives it.
  const startProcessInVirtualHandset = useCallback(
    (installId: number) => {
      setPendingInstallId(installId)
      if (!showVirtualHandset) {
        centerVirtualHandset()
        setShowVirtualHandset(true)
      }
      // If minimized, restore it
      setVirtualHandsetMinimized(false)
    },
    [centerVirtualHandset, showVirtualHandset]
  )

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || (e as any).metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        if (window.matchMedia('(min-width: 1024px)').matches) {
          searchRef.current?.focus()
          return
        }
        setMobileNavigationOpen(true)
        window.setTimeout(() => mobileSearchRef.current?.focus(), 0)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  useEffect(() => {
    const desktopMedia = window.matchMedia('(min-width: 1024px)')
    const closeAtDesktopWidth = (event: MediaQueryListEvent) => {
      if (event.matches) setMobileNavigationOpen(false)
    }
    desktopMedia.addEventListener('change', closeAtDesktopWidth)
    return () => desktopMedia.removeEventListener('change', closeAtDesktopWidth)
  }, [])

  // Load branding from settings
  useEffect(() => {
    ;(async () => {
      try {
        const res = await getBranding()
        setBrandingLogoUrl(res.logo_url)
        setPasswordReset(res.password_reset)
      } catch {}
    })()
  }, [])

  useEffect(() => {
    ;(async () => {
      try {
        const res = await getWhoAmI()
        if (res.authenticated && res.user) setUser(res.user)
      } catch {}
      setAuthChecked(true)
    })()
  }, [])

  const loadMenu = useCallback(async () => {
    try {
      setMenuData(await getMenu())
    } catch (error) {
      console.error('Failed to load menu:', error)
    }
    setMenuLoaded(true)
  }, [])
  useEffect(() => {
    // Nothing can be loaded until a temporary password has been replaced.
    if (authChecked && user && !user.force_password_change) void loadMenu()
  }, [authChecked, user, loadMenu])

  // A saved landing page is applied only for an un-routed app entry, after the
  // role-filtered menu is available to prove that the destination is accessible.
  useEffect(() => {
    if (!menuLoaded || !user || defaultPageHandled) return

    if (!isHandsetEndpoint && !enteredWithExplicitRoute.current && menuData) {
      const defaultRoute = resolveDefaultPage(user.default_page, menuData)
      if (defaultRoute) setRoute(defaultRoute)
    }
    // Reveal the app in the same render as its resolved destination, including fallback.
    setDefaultPageHandled(true)
  }, [defaultPageHandled, isHandsetEndpoint, menuData, menuLoaded, setRoute, user])

  // Auto-expand sidebar branches that contain the active route
  useEffect(() => {
    if (route.type !== 'static') return
    const path = route.route.replace(/^\/?/, '')
    if (!path.startsWith('admin')) return
    const keysToOpen = new Set<string>(['static:admin', 'admin'])
    const segments = path.split('/')
    for (let i = 2; i < segments.length; i++) {
      keysToOpen.add(segments.slice(0, i).join('/'))
    }
    setOpenGroups(prev => new Set([...prev, ...keysToOpen]))
  }, [route])

  useEffect(() => {
    const term = menuQuery.trim()
    if (!term) {
      setGlobalSearchResults([])
      setGlobalSearchError(null)
      return
    }

    setGlobalSearchResults([])
    setGlobalSearchError(null)
    const controller = new AbortController()
    const timeoutId = window.setTimeout(() => {
      setGlobalSearchError(null)
      searchGlobalSources(term, { signal: controller.signal })
        .then(response => {
          setGlobalSearchResults(response.data || [])
        })
        .catch((error: any) => {
          if (error?.name === 'AbortError') return
          setGlobalSearchResults([])
          setGlobalSearchError(error?.message || 'Search failed')
        })
    }, 180)

    return () => {
      controller.abort()
      window.clearTimeout(timeoutId)
    }
  }, [menuQuery])

  // Build navigation groups from loaded menu data
  const navGroups = useMemo(() => {
    if (!menuLoaded || !menuData) {
      return FALLBACK_NAV_GROUPS
    }

    const groups: NavGroup[] = []

    // Add static menu items as groups (backend is the source of truth) - Admin at top
    menuData.static_menu.forEach(item => {
      if (item.children && item.children.length > 0) {
        // Item with children becomes a group
        groups.push({
          key: `static:${item.id}`,
          label: item.name,
          icon: getIconForName(item.icon),
          items: convertStaticMenuItems(item.children),
        })
      } else {
        // Single item becomes a group with one item
        groups.push({
          key: `static:${item.id}`,
          label: item.name,
          icon: getIconForName(item.icon),
          items: [
            {
              key: item.id,
              label: item.name,
              icon: getIconForName(item.icon),
              url: item.url,
            },
          ],
        })
      }
    })

    // Add dynamic menu groups (from page system)
    const dynamicGroups = convertDynamicMenu(
      menuData.dynamic_menu_tree?.length ? menuData.dynamic_menu_tree : menuData.dynamic_menu
    )
    groups.push(...dynamicGroups)

    return groups
  }, [menuData, menuLoaded, user])

  // Reveal the current page when following a bookmark or search result.
  useEffect(() => {
    if (!dynamicPageName) return
    const path = findBranchPath(navGroups, dynamicPageName)
    if (path) setOpenGroups(prev => new Set([...prev, ...path]))
  }, [dynamicPageName, navGroups])

  const filtered = useMemo(() => {
    if (!menuQuery.trim())
      return { groups: navGroups, count: navGroups.reduce((n, g) => n + countNavItems(g.items), 0) }
    const q = menuQuery.trim().toLowerCase()
    const groups = navGroups
      .map(g => {
        const groupMatched = g.label.toLowerCase().includes(q)
        return { ...g, items: groupMatched ? g.items : filterNavNodes(g.items, q, groupMatched) }
      })
      .filter(g => g.items.length > 0)
    const count = groups.reduce((n, g) => n + countNavItems(g.items), 0)
    return { groups, count }
  }, [menuQuery, navGroups])

  const pageTitle = useMemo(() => {
    if (isOperationsLanding) return 'Operations'

    // Prefer the page JSON header.title when available (only if we're actually on a dynamic page)
    if (route.type === 'dynamic') {
      const jsonTitle = loadedConfig?.config?.header?.title
      if (jsonTitle && typeof jsonTitle === 'string' && jsonTitle.trim()) return jsonTitle
    }

    // Build label map from menu items (includes admin routes)
    const routeLabels: Record<string, string> = {}
    navGroups.forEach(g => {
      collectRouteLabels(g.items, routeLabels)
    })

    // Handle static routes (like admin pages)
    if (route.type === 'static') {
      const staticPath = route.route
      if (/^\/?prototype\/inbound-diary$/.test(staticPath)) return 'Inbound Diary'
      if (/^\/?settings$/.test(staticPath)) return 'User Settings'
      if (/^\/?handset$/.test(staticPath)) return 'Virtual Handset'
      if (/^\/?admin\/pages$/.test(staticPath)) return 'Page Manager'
      // For admin routes, use the exact menu key (e.g., 'admin/scheduler')
      if (staticPath.startsWith('admin/') || staticPath.startsWith('/admin/')) {
        const adminKey = staticPath.replace(/^\/?(admin\/)/, 'admin/')
        if (routeLabels[adminKey]) return routeLabels[adminKey]

        // Try more specific paths for nested admin routes
        if (adminKey.includes('/')) {
          const parts = adminKey.split('/')
          for (let i = parts.length; i >= 2; i--) {
            const testKey = parts.slice(0, i).join('/')
            if (routeLabels[testKey]) return routeLabels[testKey]
          }
        }
      }

      // Try to find any matching route by key
      if (routeLabels[staticPath]) return routeLabels[staticPath]
      if (routeLabels[staticPath.replace(/^\//, '')]) return routeLabels[staticPath.replace(/^\//, '')]
    }

    // Handle dynamic pages
    if (dynamicPageName) return routeLabels[dynamicPageName] ?? dynamicPageName

    return 'Page'
  }, [route, dynamicPageName, navGroups, loadedConfig, isOperationsLanding])

  // Allow sub-pages (e.g. workflow designer) to override the top header title
  const [pageTitleOverride, setPageTitleOverride] = useState<string | null>(null)
  const effectivePageTitle = assistantDraft?.config.header?.title || pageTitleOverride || pageTitle

  // Update browser tab title whenever pageTitle changes
  useEffect(() => {
    document.title = user && effectivePageTitle ? `${effectivePageTitle} - Warehouse Together` : 'Warehouse Together'
  }, [user, effectivePageTitle])

  const staticPath = route.type === 'static' ? route.route : ''
  const staticKey = route.type === 'static' ? staticPath.replace(/^\/?/, '') : ''
  const refreshCurrentPage = async () => {
    if (!(await confirmLeave())) return
    if (isOperationsLanding) {
      void loadMenu()
      return
    }
    // These screens load their working state on mount and can contain unsaved input.
    const type = loadedConfig?.page.type.toLowerCase()
    if (
      route.type === 'static' ||
      ['form', 'newform', 'workbench', 'packing_bench', 'inspection', 'builtin'].includes(type || '') ||
      (type === 'process_flow' && designMode)
    ) {
      const currentHash = window.location.hash
      const confirmed = await confirmDialog('Any unsaved changes on this page will be lost.', {
        title: 'Refresh page?',
        confirmLabel: 'Refresh',
      })
      if (confirmed && currentHash === window.location.hash) setPageRestart(n => n + 1)
      return
    }
    refreshPages()
  }

  const currentPage = (() => {
    // Admin: React Page Manager route via hash '#/admin/pages' (match before generic admin/*)
    if (route.type === 'static' && /^\/?admin\/pages$/.test(staticPath)) {
      return (
        <React.Suspense
          fallback={
            <DelayedLoading>
              <div className="p-4 text-slate-600">Loading pages…</div>
            </DelayedLoading>
          }
        >
          <div className="h-[calc(100vh-48px-2rem)]">
            <PageManager
              onNavigateToPage={name => setRoute({ type: 'dynamic', pageName: name, params: new URLSearchParams() })}
              routeParams={route.params}
            />
          </div>
        </React.Suspense>
      )
    }
    // Per-user settings route '#/settings' (opened from the account menu)
    if (route.type === 'static' && /^\/?settings$/.test(staticPath) && user) {
      return (
        <UserSettingsPage
          user={user}
          menu={menuData}
          menuLoaded={menuLoaded}
          onUserUpdated={setUser}
          onChangePassword={() => setChangePasswordOpen(true)}
        />
      )
    }
    // Handset Terminal route '#/handset'
    if (route.type === 'static' && /^\/?handset$/.test(staticPath)) {
      return (
        <React.Suspense
          fallback={
            <DelayedLoading>
              <div className="p-4 text-slate-600">Loading handset terminal…</div>
            </DelayedLoading>
          }
        >
          <div className="h-[calc(100vh-48px-2rem)]">
            <HandsetTerminal key={user?.handset_token} />
          </div>
        </React.Suspense>
      )
    }
    // Admin React routes under '#/admin/*'
    if (
      route.type === 'static' &&
      (/^\/?admin\/?/.test(staticPath) || staticPath === 'admin' || staticPath === '/admin')
    ) {
      const sub = staticPath.replace(/^\/?admin\/?/, '')
      return (
        <div className="h-[calc(100vh-48px-2rem)]">
          <AdminApp route={sub} />
        </div>
      )
    }
    // Always render dynamic pages through the configured JSON page engine.
    if (dynamicPageName) {
      return (
        <PageRouter
          pageName={dynamicPageName}
          urlParams={urlParams}
          onConfigLoaded={handlePageConfigLoaded}
          onDashboardBusyChange={setDashboardBusy}
          refreshToken={refreshToken}
          designMode={designMode}
          onLayoutDraft={setLayoutDraft}
          assistantOpen={showAssistant}
          assistantPage={showAssistant ? assistantDraft || layoutDraft : null}
          setRoute={handlePageParamsChange}
          setPageTitleOverride={setPageTitleOverride}
          onOpenHandset={setHandsetHandoff}
          onStartProcessInVirtualHandset={startProcessInVirtualHandset}
        />
      )
    }
    if (isOperationsLanding && user) {
      return <OperationsLaunchpad menu={menuData} menuLoaded={menuLoaded} user={user} onNavigate={setRoute} />
    }
    return <div className="text-slate-600">Select a page from the left to begin</div>
  })()

  const navigateMenuItem = async (item: NavItem) => {
    if (hasDraft && item.name !== dynamicPageName && !(await confirmDiscardLayout())) return
    setMobileNavigationOpen(false)
    // Dynamic pages have a name property from the database
    if (item.name) {
      setRoute({ type: 'dynamic', pageName: item.name, params: new URLSearchParams() })
      return
    }
    if (item.url) {
      // Intercept React-internal admin page to avoid full reload
      if (item.url.startsWith('#/')) {
        window.location.hash = item.url
      } else if (item.url.includes('/handset')) {
        // Use React handset terminal instead of legacy URL
        setRoute({ type: 'static', route: 'handset', params: new URLSearchParams() })
      } else {
        // External/static routes
        window.location.href = item.url
      }
      return
    }

    // Fallback for unknown routes
    setRoute({ type: 'static', route: item.key, params: new URLSearchParams() })
  }

  const navigateToDashboard = async () => {
    if (hasDraft && !(await confirmDiscardLayout())) return
    setMobileNavigationOpen(false)
    // Return to the user's configured landing page when one is available.
    // Clearing the hash alone bypasses the one-time default-page resolver and
    // leaves the workspace on the empty shell after navigating from another
    // route.
    const defaultRoute = user && menuData ? resolveDefaultPage(user.default_page, menuData) : null
    if (defaultRoute) {
      setRoute(defaultRoute)
      return
    }
    // No configured default means the root operations dashboard.
    window.location.hash = ''
  }

  const navigateSearchResult = async (result: GlobalSearchResult) => {
    if (hasDraft && !(await confirmDiscardLayout())) return
    setMobileNavigationOpen(false)
    const params = new URLSearchParams()
    Object.entries(result.params || {}).forEach(([key, value]) => {
      if (value === undefined || value === null) return
      params.set(key, String(value))
    })
    setRoute({ type: 'dynamic', pageName: result.target_page, params })
    setMenuQuery('')
  }

  const renderNavBranch = (branch: NavBranch, level = 0) => {
    const forcedOpen = !!menuQuery
    const open = forcedOpen || openGroups.has(branch.key)
    const paddingLeft = 12 + level * 12
    return (
      <div key={branch.key} className="rounded-xl">
        <button
          className={cls(
            'w-full flex items-center justify-between py-1.5 pr-3 text-left text-slate-600 hover:bg-slate-50 rounded-xl',
            level === 0 ? 'font-medium' : 'text-sm'
          )}
          style={{ paddingLeft }}
          aria-expanded={open}
          onClick={() => {
            if (menuQuery) return
            setOpenGroups(prev => {
              if (level === 0) {
                const next = new Set<string>()
                if (!open) next.add(branch.key)
                return next
              }
              const next = new Set(prev)
              if (open) next.delete(branch.key)
              else next.add(branch.key)
              return next
            })
          }}
        >
          <div className="flex items-center gap-2 min-w-0">
            <span className="flex-shrink-0">{branch.icon}</span>
            <span className="truncate">{branch.label}</span>
          </div>
          {open ? (
            <ChevronDown className="h-4 w-4 flex-shrink-0" />
          ) : (
            <ChevronRight className="h-4 w-4 flex-shrink-0" />
          )}
        </button>
        {open && <div>{branch.items.map(item => renderNavNode(item, level + 1))}</div>}
      </div>
    )
  }

  const renderNavNode = (node: NavNode, level = 1): React.ReactNode => {
    if (isNavBranch(node)) return renderNavBranch(node, level)

    const isActive =
      dynamicPageName === node.key ||
      (route.type === 'static' && (staticKey === node.key || (!!node.url && window.location.hash === node.url)))
    return (
      <button
        key={node.key}
        className={cls(
          'w-full flex items-center gap-2 py-1.5 pr-3 rounded-xl text-sm text-left',
          isActive ? 'bg-indigo-600 text-white' : 'hover:bg-slate-50 text-slate-600'
        )}
        style={{ paddingLeft: 12 + level * 12 }}
        onClick={() => navigateMenuItem(node)}
      >
        <span className="flex-shrink-0">{node.icon}</span>
        <span className="truncate">{node.label}</span>
      </button>
    )
  }

  const renderSmartSearch = () => {
    const hasQuery = !!menuQuery.trim()
    if (!hasQuery || (!globalSearchError && globalSearchResults.length === 0)) return null

    return (
      <div className="border-t border-slate-100 pt-3">
        <div className="px-3 pb-1 text-[11px] font-semibold uppercase tracking-wide text-slate-400">Smart Search</div>
        {globalSearchError ? (
          <div className="px-3 py-2 text-xs text-red-600">{globalSearchError}</div>
        ) : (
          <div className="space-y-0.5">
            {globalSearchResults.map((result, index) => (
              <button
                key={`${result.source_code}:${index}:${result.title}`}
                type="button"
                className="w-full rounded-xl px-3 py-1.5 text-left text-slate-600 hover:bg-slate-50"
                onClick={() => navigateSearchResult(result)}
              >
                <div className="flex min-w-0 items-center gap-2 text-sm">
                  <span className="shrink-0 text-[11px] font-medium text-indigo-600">{result.result_type}</span>
                  <span className="min-w-0 truncate">{result.title}</span>
                </div>
                {(result.subtitle || result.badge) && (
                  <div className="mt-0.5 truncate pl-0 text-xs text-slate-400">
                    {[result.subtitle, result.badge].filter(Boolean).join(' · ')}
                  </div>
                )}
              </button>
            ))}
          </div>
        )}
      </div>
    )
  }

  const renderSidebarContent = (inputRef: React.RefObject<HTMLInputElement>, dismissible = false) => (
    <>
      <div className="relative flex-shrink-0 px-2 py-2">
        <button
          type="button"
          onClick={navigateToDashboard}
          className="mx-auto grid h-9 w-32 place-items-center rounded-xl hover:bg-slate-100 focus:outline-none focus:ring-2 focus:ring-indigo-500"
          aria-label="Go to dashboard"
        >
          {brandingLogoUrl ? (
            <img src={brandingLogoUrl} alt="Logo" className="max-h-9 max-w-[8rem] object-contain" />
          ) : (
            <div className="grid h-9 w-32 place-items-center rounded-xl bg-slate-200 text-[11px] text-slate-600">
              LOGO
            </div>
          )}
        </button>
        {dismissible && (
          <button
            ref={mobileNavigationCloseRef}
            type="button"
            onClick={() => setMobileNavigationOpen(false)}
            className="absolute right-0 top-2 grid h-9 w-9 place-items-center rounded-xl text-slate-500 hover:bg-slate-100 hover:text-slate-800 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            aria-label="Close navigation"
          >
            <X className="h-5 w-5" />
          </button>
        )}
      </div>
      <div className="flex-shrink-0 px-2 pb-1 pt-2">
        <input
          ref={inputRef}
          value={menuQuery}
          onChange={e => setMenuQuery(e.target.value)}
          placeholder="Search pages… (Ctrl+K)"
          aria-label="Search pages"
          className="w-full rounded-xl border px-3 py-2"
        />
        {menuQuery && (
          <div className="mt-1 flex items-center justify-end px-1 text-[11px] text-slate-500">
            <button className="text-indigo-600 hover:underline" onClick={() => setMenuQuery('')}>
              Clear
            </button>
          </div>
        )}
      </div>
      <nav aria-label="Primary navigation" className="mt-2 min-h-0 flex-1 space-y-0.5 overflow-y-auto">
        {filtered.groups.length === 0 && <div className="px-3 py-2 text-xs text-slate-500">No matching pages</div>}
        {filtered.groups.map(g => renderNavBranch(g))}
      </nav>
      <div className="mt-2 flex-shrink-0">{renderSmartSearch()}</div>
    </>
  )

  // Do not mount the dashboard (or retain it in PageTransition) while resolving a saved homepage.
  const resolvingInitialPage =
    user &&
    !user.force_password_change &&
    !isHandsetEndpoint &&
    !enteredWithExplicitRoute.current &&
    !defaultPageHandled
  if (!authChecked || resolvingInitialPage) {
    return (
      <div className="min-h-screen grid place-items-center bg-slate-50">
        <div className="flex items-center gap-3 text-sm text-slate-500">
          <Loader2 className="h-5 w-5 animate-spin text-indigo-600" />
          <span>Loading Warehouse Together…</span>
        </div>
      </div>
    )
  }

  if (authChecked && !user) {
    return (
      <Login
        onLoginSuccess={(signedIn, password) => {
          signInPassword.current = signedIn.force_password_change ? password : null
          setUser(signedIn)
        }}
        logoUrl={brandingLogoUrl}
        passwordReset={passwordReset}
        isHandsetMode={isHandsetEndpoint}
      />
    )
  }

  if (user?.force_password_change) {
    return (
      <ChooseOwnPassword
        email={user.email}
        logoUrl={brandingLogoUrl}
        signInPassword={signInPassword.current}
        onDone={async () => {
          const res = await getWhoAmI()
          signInPassword.current = null
          setUser(res.authenticated && res.user ? res.user : null)
        }}
      />
    )
  }

  if (isHandsetEndpoint) {
    return (
      <div className="h-screen w-full bg-slate-900 overflow-hidden">
        <React.Suspense
          fallback={
            <div className="h-full w-full flex items-center justify-center text-slate-400">
              <Loader2 className="h-8 w-8 animate-spin mr-2" />
              Loading Handset...
            </div>
          }
        >
          <HandsetTerminal key={user?.handset_token} />
        </React.Suspense>
      </div>
    )
  }

  return (
    <PageGuidancePreferencesProvider userId={user?.id}>
      <div className="relative flex h-screen w-full overflow-hidden lg:grid lg:grid-cols-[280px_minmax(0,1fr)]">
        <aside className="hidden h-screen flex-col border-r bg-white p-3 lg:flex">
          {renderSidebarContent(searchRef)}
        </aside>

        {mobileNavigationOpen && (
          <DialogOverlay
            label="Navigation"
            onClose={() => setMobileNavigationOpen(false)}
            placement="drawer"
            initialFocusRef={mobileNavigationCloseRef}
          >
            <aside
              id="mobile-navigation-drawer"
              aria-label="Navigation"
              className="fixed inset-y-0 left-0 z-50 flex h-screen w-[280px] max-w-[calc(100vw-3rem)] flex-col border-r bg-white p-3 shadow-2xl lg:hidden"
            >
              {renderSidebarContent(mobileSearchRef, true)}
            </aside>
          </DialogOverlay>
        )}

        <main className="flex h-screen min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-slate-50">
          <div className="flex h-12 flex-shrink-0 items-center gap-2 border-b bg-white px-3 sm:px-4">
            <button
              type="button"
              onClick={() => setMobileNavigationOpen(true)}
              className="grid h-9 w-9 flex-shrink-0 place-items-center rounded-xl text-slate-600 hover:bg-slate-100 hover:text-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-500 lg:hidden"
              aria-label="Open navigation"
              aria-controls="mobile-navigation-drawer"
              aria-expanded={mobileNavigationOpen}
            >
              <MenuIcon className="h-5 w-5" />
            </button>
            <h1 className="min-w-0 truncate text-lg font-semibold text-slate-800 sm:text-xl">{effectivePageTitle}</h1>
            <div className="ml-auto flex flex-shrink-0 items-center gap-1 text-sm sm:gap-3">
              {designMode && (
                <DesignModeActions
                  canConfigurePage={Boolean(loadedConfig) && !showAssistant}
                  onAssistant={loadedConfig && !showAssistant ? () => setShowAssistant(true) : undefined}
                  onConfigurePage={() => setShowEditor(true)}
                  onExit={() => handleDesignModeChange(false)}
                />
              )}
              <button
                type="button"
                title="Refresh page"
                aria-label="Refresh page"
                disabled={dashboardBusy || overlays.length > 0 || showEditor || showAssistant || hasDraft}
                onClick={refreshCurrentPage}
                className="rounded-lg p-2 text-slate-600 transition-colors hover:bg-slate-50 hover:text-indigo-600 disabled:opacity-50"
              >
                <RefreshCw className={cls('h-5 w-5', dashboardBusy && 'motion-safe:animate-spin')} />
              </button>
              {demoVisitor && (
                <button
                  type="button"
                  onClick={() => {
                    setShowDemoTour(false)
                    if (showDemoGuide) closeDemoGuide()
                    else setShowDemoGuide(true)
                  }}
                  aria-expanded={showDemoGuide}
                  aria-label="Getting started guide"
                  className="flex items-center gap-2 rounded-lg p-2 font-medium text-indigo-600 transition-colors hover:bg-indigo-50"
                >
                  <BookOpen className="h-5 w-5" />
                  <span className="hidden sm:inline">Guide</span>
                </button>
              )}
              {authChecked && user && (
                <button
                  onClick={() => {
                    if (showVirtualHandset) {
                      setShowVirtualHandset(false)
                    } else {
                      centerVirtualHandset()
                      setShowVirtualHandset(true)
                    }
                  }}
                  className={`p-2 rounded-lg transition-colors ${
                    showVirtualHandset
                      ? 'text-indigo-600 bg-indigo-50'
                      : 'text-slate-600 hover:text-indigo-600 hover:bg-slate-50'
                  }`}
                  title={showVirtualHandset ? 'Close Virtual Handset' : 'Open Virtual Handset'}
                >
                  <Smartphone className="h-5 w-5" />
                </button>
              )}
              {authChecked ? (
                user ? (
                  <AccountMenu
                    user={user}
                    onChangePassword={() => setChangePasswordOpen(true)}
                    onOpenSettings={() =>
                      setRoute({ type: 'static', route: '/settings', params: new URLSearchParams() })
                    }
                    designMode={designMode}
                    onDesignModeChange={handleDesignModeChange}
                  />
                ) : (
                  <a href="/login" className="text-indigo-600 hover:underline">
                    Login
                  </a>
                )
              ) : (
                <DelayedLoading>
                  <span className="text-slate-400">Loading…</span>
                </DelayedLoading>
              )}
            </div>
          </div>
          <div
            data-page-canvas
            data-preview-draft={assistantDraft?.previewDraftId}
            className={cls('min-h-0 flex-1', 'overflow-auto p-3 sm:p-4')}
          >
            <PageTransition pageKey={route.type === 'dynamic' ? `dynamic:${dynamicPageName}` : `static:${staticPath}`}>
              <ErrorBoundary
                resetKey={`${urlParams.toString()}:${refreshToken}:${assistantDraft?.previewDraftId || 0}`}
                key={
                  route.type === 'dynamic'
                    ? `dynamic:${dynamicPageName}:${pageRestart}`
                    : `static:${staticPath}:${urlParams.toString()}:${pageRestart}`
                }
              >
                {currentPage}
              </ErrorBoundary>
            </PageTransition>
          </div>
          {designMode && showAssistant && loadedConfig && (
            <PageAssistant
              page={layoutDraft?.page.name === loadedConfig.page.name ? layoutDraft : loadedConfig}
              draftId={draftId}
              setVersion={setDraftVersion}
              onPreview={setAssistantDraft}
              onClose={closeAssistant}
              onPublished={() => {
                closeAssistant()
                setLayoutDraft(null)
                refreshPages()
              }}
            />
          )}
          {designMode && showEditor && loadedConfig && (
            <PageEditorPopover
              initialConfig={layoutDraft && layoutDraft.page.name === dynamicPageName ? layoutDraft : loadedConfig}
              onClose={() => setShowEditor(false)}
              onDeployed={() => {
                setLayoutDraft(null)
                refreshPages()
              }}
            />
          )}
          <ChangePasswordModal
            isOpen={changePasswordOpen}
            userLabel={user?.username || user?.email}
            onClose={() => setChangePasswordOpen(false)}
            onPasswordChanged={async () => {
              const res = await getWhoAmI()
              setChangePasswordOpen(false)
              setUser(res.authenticated && res.user ? res.user : null)
            }}
          />
        </main>

        {handsetHandoff && (
          <HandsetProcessHandoff
            step={handsetHandoff}
            handsetToken={user?.handset_token}
            onClose={() => setHandsetHandoff(null)}
            onOpenHandset={installId => {
              setHandsetHandoff(null)
              if (installId != null) {
                startProcessInVirtualHandset(installId)
              } else {
                if (!showVirtualHandset) centerVirtualHandset()
                setShowVirtualHandset(true)
                setVirtualHandsetMinimized(false)
              }
            }}
          />
        )}
        {demoVisitor && showDemoGuide && (
          <DemoGuide
            onClose={closeDemoGuide}
            onStartTour={() => {
              closeDemoGuide()
              setShowDemoTour(true)
            }}
          />
        )}
        {demoVisitor && showDemoTour && <DemoTour onClose={() => setShowDemoTour(false)} />}
        {/* Virtual Handset */}
        {showVirtualHandset && (
          <React.Suspense fallback={null}>
            <VirtualHandset
              key={user?.handset_token}
              position={virtualHandsetPosition}
              onPositionChange={setVirtualHandsetPosition}
              size={virtualHandsetSize}
              onSizeChange={setVirtualHandsetSize}
              minimized={virtualHandsetMinimized}
              onMinimizedChange={setVirtualHandsetMinimized}
              onClose={() => setShowVirtualHandset(false)}
              pendingInstallId={pendingInstallId}
              onInstallStarted={() => setPendingInstallId(null)}
            />
          </React.Suspense>
        )}
        <PageOverlayStack designMode={designMode} />
      </div>
    </PageGuidancePreferencesProvider>
  )
}

export default function App() {
  return (
    <PageSystemProvider>
      <AppContent />
    </PageSystemProvider>
  )
}
