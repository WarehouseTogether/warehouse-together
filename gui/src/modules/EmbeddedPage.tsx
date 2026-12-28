import { DelayedLoading } from '../components/core/DelayedLoading'
import React, { useEffect, useState, useRef } from 'react'
import { getPageConfig, type PageConfig } from '../lib/api'
import { HttpError } from '../lib/http'
import { preparePageParams } from '../lib/linkBuilder'
import { usePageSystem } from '../providers/PageSystemContext'
import { ErrorDisplay } from '../components/core/ErrorDisplay'
import { PageGuidance } from '../components/core/PageGuidance'

// Keep lazy component identities stable across overlay stack and animation updates.
const BuiltInScreen = React.lazy(() => import('./BuiltInScreen'))
const Warehouse3DPage = React.lazy(() => import('./Warehouse3DPage'))
const InspectionPage = React.lazy(() => import('./InspectionPage'))
const WorkbenchPage = React.lazy(() => import('./WorkbenchPage'))
const DynamicForm = React.lazy(() => import('./DynamicForm'))
const DashboardPage = React.lazy(() => import('./DashboardPage'))
const ReportPage = React.lazy(() => import('./ReportPage'))
const LabelPage = React.lazy(() => import('./LabelPage'))
const DynamicTable = React.lazy(() => import('./DynamicTable'))
const RecordPage = React.lazy(() => import('./RecordPage'))

type EmbeddedPageProps = {
  onLayoutDraft?: (draft: PageConfig | null) => void
  pageName: string
  params: URLSearchParams
  onResize?: (size: { height: number; width: number; type: 'form' | 'table'; uiMinWidth?: number | null }) => void
  onReady?: (ready: boolean) => void
  overlayId?: string // ID of the overlay hosting this page
}

export default function EmbeddedPage({
  pageName,
  params,
  onLayoutDraft,
  onResize,
  onReady,
  overlayId,
}: EmbeddedPageProps): JSX.Element {
  const { getOverlayRefreshToken, setOverlayTitle } = usePageSystem()
  const initialParams = overlayId
    ? preparePageParams(new URLSearchParams(params), { showViews: false })
    : new URLSearchParams(params)
  const paramsKey = params.toString()
  const [pageType, setPageType] = useState<string | null>(null)
  const [pageConfig, setPageConfig] = useState<PageConfig | null>(null)
  const layoutEditing = onLayoutDraft ? { onDraft: onLayoutDraft, onSaved: setPageConfig } : undefined
  const [loading, setLoading] = useState(true)
  type PageError = { message: string; status?: number; data?: unknown }
  const [error, setError] = useState<PageError | null>(null)
  const [localParams, setLocalParams] = useState(() => new URLSearchParams(initialParams))

  // Use overlay-specific refresh token for config reloads
  const refreshToken = overlayId ? getOverlayRefreshToken(overlayId) : 0
  const containerRef = useRef<HTMLDivElement | null>(null)
  const resizeObserverRef = useRef<ResizeObserver | null>(null)
  const lastReportedSize = useRef<{ height: number; width: number; type: 'form' | 'table' } | null>(null)
  const debounceTimer = useRef<number | null>(null)
  const initialTableWidth = useRef<number | null>(null)
  const [uiMinWidth, setUiMinWidth] = useState<number | null>(null)

  useEffect(() => {
    const nextParams = new URLSearchParams(params)
    setLocalParams(overlayId ? preparePageParams(nextParams, { showViews: false }) : nextParams)
  }, [overlayId, paramsKey])

  // Observe content size and report up to parent
  useEffect(() => {
    if (!onResize) return
    if (loading || !pageType) return
    const el = containerRef.current
    if (!el) return

    const reportSize = () => {
      try {
        const h = el.scrollHeight
        const w = el.scrollWidth
        const loweredType = String(pageType).toLowerCase()
        const type: 'form' | 'table' =
          loweredType === 'form' || loweredType === 'newform' || loweredType === 'report' || loweredType === 'label'
            ? 'form'
            : 'table'

        // For tables, capture initial width and cap future width growth
        let effectiveWidth = w
        if (type === 'table') {
          if (initialTableWidth.current === null) {
            initialTableWidth.current = w
          } else {
            // Don't let table width grow beyond initial + reasonable margin
            effectiveWidth = Math.min(w, initialTableWidth.current + 100)
          }
        }

        const newSize = { height: h, width: effectiveWidth, type, uiMinWidth }

        // Only report if meaningfully different
        const last = lastReportedSize.current
        const heightDiff = last ? Math.abs(newSize.height - last.height) : 999
        const widthDiff = last ? Math.abs(newSize.width - last.width) : 999

        if (!last || heightDiff > 8 || (type === 'form' && widthDiff > 20) || newSize.type !== last.type) {
          lastReportedSize.current = newSize
          onResize(newSize)
        }
      } catch {}
    }

    const ro = new ResizeObserver(() => {
      if (debounceTimer.current) window.clearTimeout(debounceTimer.current)
      debounceTimer.current = window.setTimeout(reportSize, 100)
    })
    ro.observe(el)
    resizeObserverRef.current = ro
    // Initial report
    window.setTimeout(reportSize, 50)
    return () => {
      try {
        ro.disconnect()
        if (debounceTimer.current) window.clearTimeout(debounceTimer.current)
        // Reset for next page load
        initialTableWidth.current = null
        lastReportedSize.current = null
      } catch {}
    }
  }, [onResize, pageName, pageType, loading, localParams.toString()])

  useEffect(() => {
    let mounted = true
    const load = async () => {
      try {
        setLoading(true)
        setPageType(null)
        setPageConfig(null)
        onReady?.(false)
        const cfg = await getPageConfig(pageName, localParams)
        if (!mounted) return
        setPageType(cfg?.page?.type || null)
        setPageConfig(cfg)
        try {
          // Update overlay title from page JSON header when available
          if (overlayId) {
            const jsonTitle = (cfg as any)?.config?.header?.title
            const aliasFallback = (cfg as any)?.page?.alias || (cfg as any)?.page?.name || pageName
            const nextTitle = typeof jsonTitle === 'string' && jsonTitle.trim() ? jsonTitle : aliasFallback
            if (typeof nextTitle === 'string' && nextTitle.trim()) {
              setOverlayTitle(overlayId, nextTitle)
            }
          }
        } catch {}
        try {
          const v = Number((cfg as any)?.config?.ui?.modal_min_width || 0)
          setUiMinWidth(v > 0 ? v : null)
        } catch {
          setUiMinWidth(null)
        }
      } catch (e: any) {
        if (!mounted) return
        if (e instanceof HttpError) {
          setError({ message: e.message, status: e.status, data: e.data })
        } else {
          setError({ message: e?.message || 'Failed to load page' })
        }
      } finally {
        if (mounted) {
          setLoading(false)
          onReady?.(true)
        }
      }
    }
    load()
    return () => {
      mounted = false
    }
  }, [pageName, localParams.toString(), refreshToken])

  if (error) {
    return (
      <div ref={containerRef}>
        <ErrorDisplay
          title="Error loading page"
          message={error.message}
          details={
            error.status != null || error.data !== undefined ? { status: error.status, data: error.data } : undefined
          }
        />
      </div>
    )
  }
  if (loading || !pageType) {
    return (
      <div ref={containerRef} className="p-4 text-slate-600 text-sm">
        <DelayedLoading>Loading…</DelayedLoading>
      </div>
    )
  }

  const typeStr = String(pageType).toLowerCase()
  if (typeStr === 'inspection') {
    return (
      <div ref={containerRef}>
        <PageGuidance config={pageConfig?.config} />
        <React.Suspense
          fallback={
            <DelayedLoading>
              <div className="p-4">Loading inspection…</div>
            </DelayedLoading>
          }
        >
          <InspectionPage pageName={pageName} urlParams={localParams} pageConfig={pageConfig} />
        </React.Suspense>
      </div>
    )
  }

  if (typeStr === 'builtin') {
    return (
      <div ref={containerRef}>
        <PageGuidance config={pageConfig?.config} />
        <React.Suspense
          fallback={
            <DelayedLoading>
              <div className="p-4 text-sm text-slate-600">Loading…</div>
            </DelayedLoading>
          }
        >
          <BuiltInScreen pageConfig={pageConfig} urlParams={localParams} />
        </React.Suspense>
      </div>
    )
  }

  if (typeStr === 'warehouse_3d') {
    return (
      <div ref={containerRef}>
        <PageGuidance config={pageConfig?.config} />
        <React.Suspense
          fallback={
            <DelayedLoading>
              <div className="p-4 text-sm text-slate-600">Loading warehouse…</div>
            </DelayedLoading>
          }
        >
          <Warehouse3DPage
            pageName={pageName}
            urlParams={localParams}
            pageConfig={pageConfig as PageConfig}
            refreshToken={refreshToken}
          />
        </React.Suspense>
      </div>
    )
  }
  if (typeStr === 'workbench') {
    return (
      <div ref={containerRef}>
        <PageGuidance config={pageConfig?.config} />
        <React.Suspense
          fallback={
            <DelayedLoading>
              <div className="p-4 text-sm text-slate-600">Loading workbench…</div>
            </DelayedLoading>
          }
        >
          <WorkbenchPage pageName={pageName} urlParams={localParams} pageConfig={pageConfig as PageConfig} />
        </React.Suspense>
      </div>
    )
  }
  if (typeStr === 'record') {
    return (
      <div ref={containerRef}>
        <PageGuidance config={pageConfig?.config} />
        <React.Suspense
          fallback={
            <DelayedLoading>
              <div className="p-4 text-sm text-slate-600">Loading…</div>
            </DelayedLoading>
          }
        >
          <RecordPage
            pageName={pageName}
            urlParams={localParams}
            pageConfig={pageConfig as PageConfig}
            onParamsChange={next => setLocalParams(new URLSearchParams(next))}
            refreshToken={refreshToken}
          />
        </React.Suspense>
      </div>
    )
  }
  if (typeStr === 'form' || typeStr === 'newform') {
    return (
      <div ref={containerRef}>
        <PageGuidance config={pageConfig?.config} />
        <React.Suspense
          fallback={
            <DelayedLoading>
              <div className="p-4 text-slate-600 text-sm">Loading form…</div>
            </DelayedLoading>
          }
        >
          <DynamicForm
            pageName={pageName}
            urlParams={localParams}
            onParamsChange={next => setLocalParams(new URLSearchParams(next))}
            onConfigLoaded={() => {}}
            resolvedConfig={pageConfig}
            layoutEditing={layoutEditing}
            refreshToken={refreshToken}
          />
        </React.Suspense>
      </div>
    )
  }

  if (typeStr === 'dashboard' || typeStr === 'widget')
    return (
      <div ref={containerRef}>
        <PageGuidance config={pageConfig?.config} />
        <React.Suspense fallback={<div className="p-4">Loading…</div>}>
          <DashboardPage
            layoutEditing={layoutEditing}
            designMode={!!layoutEditing}
            pageConfig={pageConfig as PageConfig}
            urlParams={localParams}
            onParamsChange={next => setLocalParams(new URLSearchParams(next))}
            refreshToken={refreshToken}
          />
        </React.Suspense>
      </div>
    )
  if (typeStr === 'report') {
    return (
      <div ref={containerRef}>
        <PageGuidance config={pageConfig?.config} />
        <React.Suspense
          fallback={
            <DelayedLoading>
              <div className="p-4 text-slate-600 text-sm">Loading report…</div>
            </DelayedLoading>
          }
        >
          <ReportPage
            pageName={pageName}
            urlParams={localParams}
            pageConfig={pageConfig as PageConfig}
            refreshToken={refreshToken}
          />
        </React.Suspense>
      </div>
    )
  }

  if (typeStr === 'label') {
    return (
      <div ref={containerRef}>
        <PageGuidance config={pageConfig?.config} />
        <React.Suspense
          fallback={
            <DelayedLoading>
              <div className="p-4 text-slate-600 text-sm">Loading label…</div>
            </DelayedLoading>
          }
        >
          <LabelPage
            pageName={pageName}
            urlParams={localParams}
            pageConfig={pageConfig as PageConfig}
            refreshToken={refreshToken}
          />
        </React.Suspense>
      </div>
    )
  }

  return (
    <div ref={containerRef}>
      <PageGuidance config={pageConfig?.config} />
      <React.Suspense
        fallback={
          <DelayedLoading>
            <div className="p-4 text-slate-600 text-sm">Loading table…</div>
          </DelayedLoading>
        }
      >
        <DynamicTable
          layoutEditing={layoutEditing}
          pageName={pageName}
          urlParams={localParams}
          onParamsChange={next => setLocalParams(new URLSearchParams(next))}
          onConfigLoaded={() => {}}
          resolvedConfig={pageConfig}
          refreshToken={refreshToken}
        />
      </React.Suspense>
    </div>
  )
}
