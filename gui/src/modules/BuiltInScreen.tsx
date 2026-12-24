import React from 'react'
import { DelayedLoading } from '../components/core/DelayedLoading'
import { ErrorDisplay } from '../components/core/ErrorDisplay'
import type { PageConfig } from '../lib/api'
import { buildPageHash } from '../lib/linkBuilder'

const Operations = React.lazy(() => import('./Operations'))
const SchedulerManager = React.lazy(() => import('./SchedulerManager'))
const LogViewer = React.lazy(() => import('./LogViewer'))
const HandsetSessions = React.lazy(() => import('./HandsetSessions'))
const HandsetProcessManager = React.lazy(() => import('./HandsetProcessManager'))
const UsageReports = React.lazy(() => import('./UsageReports'))
const PageManager = React.lazy(() => import('./PageManager'))

type BuiltInScreenProps = {
  pageConfig: PageConfig | null
  urlParams: URLSearchParams
  onStartProcessInVirtualHandset?: (installId: number) => void
}

const openPage = (name: string) => {
  window.location.hash = buildPageHash(name, new URLSearchParams())
}

/**
 * The code screen behind a `builtin` page. The page holds its place in the
 * Page Manager (folder, name, roles, menu); `builtin.screen` picks the screen.
 * Keep the names in step with BUILTIN_SCREENS in Web/page_system/operations.py.
 */
export default function BuiltInScreen({ pageConfig, urlParams, onStartProcessInVirtualHandset }: BuiltInScreenProps) {
  const name = String(pageConfig?.config?.builtin?.screen || '')
  const embed = (url: string) => (
    <iframe title={pageConfig?.page.alias || url} src={url} className="h-full w-full rounded border-0 bg-white" />
  )

  const screens: Record<string, () => React.ReactNode> = {
    operations: () => <Operations />,
    scheduler: () => <SchedulerManager />,
    logs: () => <LogViewer />,
    handset_sessions: () => <HandsetSessions />,
    handset_apps: () => <HandsetProcessManager onStartProcessInVirtualHandset={onStartProcessInVirtualHandset} />,
    page_manager: () => <PageManager onNavigateToPage={openPage} routeParams={urlParams} />,
    usage_reports: () => <UsageReports />,
    api_schema: () => embed('/api/swagger'),
    api_schema_engine: () => embed('/api/swagger-engine'),
  }
  const screen = Object.prototype.hasOwnProperty.call(screens, name) ? screens[name] : null

  if (!screen) {
    return <ErrorDisplay title="Unknown screen" message={`This page's builtin.screen setting is "${name}".`} />
  }
  return (
    <React.Suspense
      fallback={
        <DelayedLoading>
          <div className="p-4 text-sm text-slate-600">Loading…</div>
        </DelayedLoading>
      }
    >
      <div className="h-[calc(100vh-48px-2rem)]">{screen()}</div>
    </React.Suspense>
  )
}
