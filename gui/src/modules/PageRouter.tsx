import { DelayedLoading } from '../components/core/DelayedLoading'
import React, { useEffect, useState } from 'react'
import { Loader2 } from 'lucide-react'
import { getPageConfig, type PageConfig } from '../lib/api'
import { HttpError } from '../lib/http'
import type { Route } from '../lib/router'
import { ErrorDisplay } from '../components/core/ErrorDisplay'
import { PageGuidance } from '../components/core/PageGuidance'
import type { HandsetHandoffStep } from './HandsetProcessHandoff'

// Keep page components stable while URL parameters and page configuration update.
const DynamicTable = React.lazy(() => import('./DynamicTable'))
const Warehouse3DPage = React.lazy(() => import('./Warehouse3DPage'))
const InspectionPage = React.lazy(() => import('./InspectionPage'))
const WaveOrderSelection = React.lazy(() => import('./WaveOrderSelection'))
const ProcessFlowViewer = React.lazy(() => import('./ProcessFlowViewer'))
const WorkbenchPage = React.lazy(() => import('./WorkbenchPage'))
const DynamicForm = React.lazy(() => import('./DynamicForm'))
const PackingBench = React.lazy(() => import('./PackingBench'))
const InboundSchedulePage = React.lazy(() => import('./InboundSchedulePage'))
const TimelinePage = React.lazy(() => import('./TimelinePage'))
const MatrixPage = React.lazy(() => import('./MatrixPage'))
const RecordPage = React.lazy(() => import('./RecordPage'))
const AgentPage = React.lazy(() => import('./AgentPage'))
const DashboardPage = React.lazy(() => import('./DashboardPage'))
const ReportPage = React.lazy(() => import('./ReportPage'))
const ZplPreview = React.lazy(() => import('./ZplPreview'))
const LabelPage = React.lazy(() => import('./LabelPage'))
const BuiltInScreen = React.lazy(() => import('./BuiltInScreen'))

const PageRouter = React.memo<{
  pageName: string
  onOpenHandset?: (step: HandsetHandoffStep) => void
  onStartProcessInVirtualHandset?: (installId: number) => void
  onDashboardBusyChange?: (busy: boolean) => void
  urlParams: URLSearchParams
  onConfigLoaded: (cfg: any) => void
  refreshToken: number
  designMode: boolean
  assistantOpen?: boolean
  assistantPage?: PageConfig | null
  onLayoutDraft: (draft: PageConfig | null) => void
  setRoute: (route: Route) => void
  setPageTitleOverride: (title: string | null) => void
}>(
  ({
    pageName,
    onOpenHandset,
    onStartProcessInVirtualHandset,
    onDashboardBusyChange,
    urlParams: routeParams,
    onConfigLoaded,
    refreshToken,
    designMode: pageDesignMode,
    assistantOpen,
    assistantPage,
    onLayoutDraft,
    setRoute,
    setPageTitleOverride,
  }) => {
    const [pageType, setPageType] = useState<string | null>(null)
    const [loadedPage, setPageConfig] = useState<PageConfig | null>(null)
    const preview = assistantOpen && assistantPage?.page.name === pageName
    const pageConfig = preview ? assistantPage : loadedPage
    type PageError = { message: string; status?: number; data?: unknown }
    const [error, setError] = useState<PageError | null>(null)

    useEffect(() => {
      let mounted = true
      const loadConfig = async () => {
        try {
          setError(null)
          const config = await getPageConfig(pageName, routeParams)
          if (!mounted) return
          setPageType(config.page?.type || null)
          // URL normalization for a saved view need not replace identical config
          // and start the table's data request again.
          setPageConfig(current => (JSON.stringify(current) === JSON.stringify(config) ? current : config))
          onConfigLoaded(config)
        } catch (e: any) {
          if (!mounted) return
          if (e instanceof HttpError) {
            setError({ message: e.message, status: e.status, data: e.data })
          } else {
            setError({ message: e?.message || 'Failed to load page configuration' })
          }
        }
      }
      loadConfig()
      return () => {
        mounted = false
      }
    }, [pageName, routeParams.toString(), refreshToken]) // Re-run when page, params OR config refresh token change

    if (error) {
      return (
        <ErrorDisplay
          title="Error loading page"
          message={error.message}
          details={
            error.status != null || error.data !== undefined ? { status: error.status, data: error.data } : undefined
          }
        />
      )
    }

    if (!pageType) {
      return (
        <DelayedLoading>
          <div className="p-4">
            <div className="animate-pulse">
              <div className="h-8 bg-slate-200 rounded mb-4"></div>
              <div className="space-y-3">
                {[...Array(4)].map((_, i) => (
                  <div key={i} className="h-12 bg-slate-100 rounded"></div>
                ))}
              </div>
            </div>
          </div>
        </DelayedLoading>
      )
    }

    const layoutEditing = pageDesignMode
      ? {
          paused: assistantOpen,
          onDraft: onLayoutDraft,
          onSaved: (cfg: PageConfig) => {
            setPageConfig(cfg)
            onConfigLoaded(cfg)
          },
        }
      : undefined
    const renderPage = () => {
      const typeStr = String(pageType).toLowerCase()
      if (typeStr === 'inspection') {
        return (
          <React.Suspense
            fallback={
              <DelayedLoading>
                <div className="p-4">Loading inspection…</div>
              </DelayedLoading>
            }
          >
            <InspectionPage pageName={pageName} urlParams={routeParams} pageConfig={pageConfig} />
          </React.Suspense>
        )
      }

      // Wave Order Selection - Custom page type for adding orders to a wave
      if (typeStr === 'wave_order_selection') {
        return (
          <React.Suspense
            fallback={
              <DelayedLoading>
                <div className="p-4 text-slate-600">Loading wave order selection…</div>
              </DelayedLoading>
            }
          >
            <WaveOrderSelection
              pageName={pageName}
              urlParams={routeParams}
              pageConfig={pageConfig as any}
              refreshToken={refreshToken}
            />
          </React.Suspense>
        )
      }

      // Process Flow Viewer - Visual flowchart navigation for business processes
      if (typeStr === 'process_flow') {
        return (
          <React.Suspense
            fallback={
              <DelayedLoading>
                <div className="p-4 text-slate-600">Loading process flow…</div>
              </DelayedLoading>
            }
          >
            <ProcessFlowViewer
              pageName={pageName}
              urlParams={routeParams}
              pageConfig={pageConfig as any}
              designMode={pageDesignMode && !assistantOpen}
              onOpenHandset={onOpenHandset}
            />
          </React.Suspense>
        )
      }

      // Screens written in code, placed and permissioned as pages
      if (typeStr === 'builtin') {
        return (
          <React.Suspense
            fallback={
              <DelayedLoading>
                <div className="p-4 text-sm text-slate-600">Loading…</div>
              </DelayedLoading>
            }
          >
            <BuiltInScreen
              pageConfig={pageConfig}
              urlParams={routeParams}
              onStartProcessInVirtualHandset={onStartProcessInVirtualHandset}
            />
          </React.Suspense>
        )
      }

      if (typeStr === 'warehouse_3d') {
        return (
          <React.Suspense
            fallback={
              <DelayedLoading>
                <div className="p-4 text-sm text-slate-600">Loading warehouse…</div>
              </DelayedLoading>
            }
          >
            <Warehouse3DPage
              pageName={pageName}
              urlParams={routeParams}
              pageConfig={pageConfig as PageConfig}
              refreshToken={refreshToken}
            />
          </React.Suspense>
        )
      }
      if (typeStr === 'workbench') {
        return (
          <React.Suspense
            fallback={
              <DelayedLoading>
                <div className="p-4 text-sm text-slate-600">Loading workbench…</div>
              </DelayedLoading>
            }
          >
            <WorkbenchPage pageName={pageName} urlParams={routeParams} pageConfig={pageConfig as PageConfig} />
          </React.Suspense>
        )
      }

      if (typeStr === 'form' || typeStr === 'newform') {
        return (
          <React.Suspense
            fallback={
              <DelayedLoading>
                <div className="p-4 text-slate-600 text-sm">Loading form…</div>
              </DelayedLoading>
            }
          >
            <DynamicForm
              key={pageConfig?.previewDraftId ?? 'live'}
              pageName={pageName}
              urlParams={routeParams}
              onParamsChange={(newParams: URLSearchParams) => {
                setRoute({ type: 'dynamic', pageName, params: newParams })
              }}
              onConfigLoaded={() => {}} // No-op since we already loaded it
              resolvedConfig={pageConfig}
              layoutEditing={layoutEditing}
              refreshToken={refreshToken}
            />
          </React.Suspense>
        )
      }

      if (typeStr === 'packing_bench') {
        return (
          <React.Suspense
            fallback={
              <DelayedLoading>
                <div className="flex items-center justify-center h-64">
                  <Loader2 className="w-8 h-8 animate-spin text-indigo-600" />
                </div>
              </DelayedLoading>
            }
          >
            <PackingBench
              pageName={pageName}
              urlParams={Object.fromEntries(routeParams.entries())}
              pageConfig={pageConfig as any}
              setTopTitle={setPageTitleOverride}
            />
          </React.Suspense>
        )
      }

      if (typeStr === 'inbound_schedule') {
        return (
          <React.Suspense
            fallback={
              <DelayedLoading>
                <div className="p-4 text-slate-600 text-sm">Loading inbound schedule...</div>
              </DelayedLoading>
            }
          >
            <InboundSchedulePage pageName={pageName} urlParams={routeParams} pageConfig={pageConfig as any} />
          </React.Suspense>
        )
      }

      if (typeStr === 'agent') {
        return (
          <React.Suspense
            fallback={
              <DelayedLoading>
                <div className="p-4 text-slate-600 text-sm">Loading agent…</div>
              </DelayedLoading>
            }
          >
            <AgentPage
              pageName={pageName}
              urlParams={routeParams}
              pageConfig={pageConfig as PageConfig}
              onStartProcess={onStartProcessInVirtualHandset}
            />
          </React.Suspense>
        )
      }

      if (typeStr === 'matrix') {
        return (
          <React.Suspense
            fallback={
              <DelayedLoading>
                <div className="p-4 text-slate-600 text-sm">Loading matrix…</div>
              </DelayedLoading>
            }
          >
            <MatrixPage pageName={pageName} urlParams={routeParams} pageConfig={pageConfig as PageConfig} />
          </React.Suspense>
        )
      }

      if (typeStr === 'record') {
        return (
          <React.Suspense
            fallback={
              <DelayedLoading>
                <div className="p-4 text-slate-600 text-sm">Loading…</div>
              </DelayedLoading>
            }
          >
            <RecordPage
              pageName={pageName}
              urlParams={routeParams}
              pageConfig={pageConfig as PageConfig}
              onParamsChange={params => setRoute({ type: 'dynamic', pageName, params })}
              refreshToken={refreshToken}
            />
          </React.Suspense>
        )
      }

      if (typeStr === 'timeline') {
        return (
          <React.Suspense
            fallback={
              <DelayedLoading>
                <div className="p-4 text-slate-600 text-sm">Loading timeline…</div>
              </DelayedLoading>
            }
          >
            <TimelinePage pageName={pageName} urlParams={routeParams} pageConfig={pageConfig as PageConfig} />
          </React.Suspense>
        )
      }

      if (typeStr === 'dashboard' || typeStr === 'widget')
        return (
          <React.Suspense fallback={<div className="p-4">Loading…</div>}>
            <DashboardPage
              showHeader={false}
              layoutEditing={layoutEditing}
              onBusyChange={onDashboardBusyChange}
              preview={preview}
              designMode={pageDesignMode && !assistantOpen}
              key={pageName}
              pageConfig={pageConfig as PageConfig}
              urlParams={routeParams}
              onParamsChange={params => setRoute({ type: 'dynamic', pageName, params })}
              refreshToken={refreshToken}
            />
          </React.Suspense>
        )
      if (preview && typeStr === 'report') {
        const report = pageConfig?.config?.report || {}
        const html = `<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:"><style>${report.styles_css || ''}</style>${report.template_html || ''}`
        return (
          <>
            <p className="text-sm text-slate-500">
              Draft template · Dataset values and template expressions are not evaluated.
            </p>
            <iframe sandbox="" title="Draft report" className="w-full h-full bg-white" srcDoc={html} />
          </>
        )
      }
      if (preview && typeStr === 'label') {
        const label = pageConfig?.config?.label || {}
        return (
          <React.Suspense fallback="Loading label…">
            <p className="text-sm text-slate-500">
              Draft ZPL · Dataset values and template expressions are not evaluated.
            </p>
            <ZplPreview
              zpl={String(label.template_zpl || '^XA^XZ')}
              media={{ width_mm: 100, height_mm: 150, dpmm: 8, ...label.media }}
            />
          </React.Suspense>
        )
      }
      if (typeStr === 'report') {
        return (
          <React.Suspense
            fallback={
              <DelayedLoading>
                <div className="p-4 text-slate-600 text-sm">Loading report…</div>
              </DelayedLoading>
            }
          >
            <ReportPage
              pageName={pageName}
              urlParams={routeParams}
              pageConfig={pageConfig as any}
              refreshToken={refreshToken}
            />
          </React.Suspense>
        )
      }

      if (typeStr === 'label') {
        return (
          <React.Suspense
            fallback={
              <DelayedLoading>
                <div className="p-4 text-slate-600 text-sm">Loading label…</div>
              </DelayedLoading>
            }
          >
            <LabelPage
              pageName={pageName}
              urlParams={routeParams}
              pageConfig={pageConfig as any}
              refreshToken={refreshToken}
            />
          </React.Suspense>
        )
      }

      // Default to table for Table pages and unknown types
      return (
        <React.Suspense
          fallback={
            <DelayedLoading>
              <div className="p-4 text-slate-600 text-sm">Loading table…</div>
            </DelayedLoading>
          }
        >
          <DynamicTable
            layoutEditing={layoutEditing}
            fitContainer
            resolvedConfig={pageConfig}
            pageName={pageName}
            urlParams={routeParams}
            onParamsChange={(newParams: URLSearchParams) => {
              setRoute({ type: 'dynamic', pageName, params: newParams })
            }}
            onConfigLoaded={() => {}} // No-op since we already loaded it
            refreshToken={refreshToken}
          />
        </React.Suspense>
      )
    }

    return (
      <div className="flex h-full min-h-0 flex-col">
        <PageGuidance config={pageConfig?.config} />
        <div
          key={
            preview && !['table', 'form', 'newform', 'classic', 'widget', 'dashboard'].includes(pageType.toLowerCase())
              ? JSON.stringify(pageConfig?.config)
              : 'live'
          }
          className="min-h-0 flex-1"
        >
          {renderPage()}
        </div>
      </div>
    )
  }
)

export default PageRouter
