import { DelayedLoading } from '../components/core/DelayedLoading'
import React, { useEffect, useRef, useState } from 'react'
import { Printer, RotateCw } from 'lucide-react'
import { renderReportPage, type PageConfig, type ReportRenderResponse } from '../lib/api'
import { HttpError } from '../lib/http'
import { ErrorDisplay } from '../components/core/ErrorDisplay'

type ReportPageProps = {
  pageName: string
  urlParams: URLSearchParams
  pageConfig: PageConfig
  refreshToken?: number
}

export default function ReportPage({
  pageName,
  urlParams,
  pageConfig,
  refreshToken = 0,
}: ReportPageProps): JSX.Element {
  type ReportError = { message: string; status?: number; data?: unknown }

  const iframeRef = useRef<HTMLIFrameElement | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<ReportError | null>(null)
  const [report, setReport] = useState<ReportRenderResponse | null>(null)
  const [frameHeight, setFrameHeight] = useState(1200)
  const [reloadToken, setReloadToken] = useState(0)
  const pageTitle = report?.title || pageConfig?.config?.header?.title || pageConfig?.page?.alias || pageName

  const resizeFrame = () => {
    try {
      const frame = iframeRef.current
      const doc = frame?.contentDocument
      if (!doc) return
      const height = Math.max(doc.body?.scrollHeight || 0, doc.documentElement?.scrollHeight || 0, 1123)
      setFrameHeight(height + 8)
    } catch {
      // Ignore preview sizing errors; printing still works.
    }
  }

  useEffect(() => {
    let mounted = true

    const load = async () => {
      try {
        setLoading(true)
        setError(null)
        setFrameHeight(1200)
        const response = await renderReportPage(pageName, urlParams)
        if (!mounted) return
        setReport(response)
      } catch (e: any) {
        if (!mounted) return
        if (e instanceof HttpError) {
          setError({ message: e.message, status: e.status, data: e.data })
        } else {
          setError({ message: e?.message || 'Failed to render report' })
        }
      } finally {
        if (mounted) setLoading(false)
      }
    }

    load()
    return () => {
      mounted = false
    }
  }, [pageName, refreshToken, reloadToken, urlParams.toString()])

  if (error) {
    return (
      <ErrorDisplay
        title="Error loading report"
        message={error.message}
        details={
          error.status != null || error.data !== undefined ? { status: error.status, data: error.data } : undefined
        }
      />
    )
  }

  if (loading || !report) {
    return (
      <DelayedLoading>
        <div className="p-4 text-sm text-slate-600">Loading report…</div>
      </DelayedLoading>
    )
  }

  return (
    <div className="min-h-full bg-slate-50">
      <div className="overflow-auto p-4">
        <div className="mb-3 flex justify-end">
          <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50/95 p-2 shadow-sm backdrop-blur-sm">
            <button
              type="button"
              onClick={() => setReloadToken(v => v + 1)}
              className="inline-flex items-center gap-2 rounded border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700 hover:bg-slate-50"
            >
              <RotateCw className="h-4 w-4" />
              Refresh
            </button>
            <button
              type="button"
              onClick={() => iframeRef.current?.contentWindow?.print()}
              className="inline-flex items-center gap-2 rounded border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700 hover:bg-slate-50"
            >
              <Printer className="h-4 w-4" />
              Print
            </button>
          </div>
        </div>
        <div className="mx-auto w-[210mm] max-w-full">
          <iframe
            ref={iframeRef}
            title={pageTitle}
            srcDoc={report.html}
            onLoad={() => {
              resizeFrame()
              window.setTimeout(resizeFrame, 50)
              window.setTimeout(resizeFrame, 200)
            }}
            style={{ height: `${frameHeight}px` }}
            className="block w-full rounded border border-slate-200 bg-white shadow-sm"
          />
        </div>
      </div>
    </div>
  )
}
