import { DelayedLoading } from '../components/core/DelayedLoading'
import React, { useEffect, useState } from 'react'
import { RotateCw, Printer as PrinterIcon } from 'lucide-react'
import {
  listPrinters,
  queuePrintJob,
  renderLabelPage,
  type LabelRenderResponse,
  type PageConfig,
  type Printer,
} from '../lib/api'
import { HttpError } from '../lib/http'
import { ErrorDisplay } from '../components/core/ErrorDisplay'
import ZplPreview from './ZplPreview'

type LabelPageProps = {
  pageName: string
  urlParams: URLSearchParams
  pageConfig: PageConfig
  refreshToken?: number
}

export default function LabelPage({ pageName, urlParams, pageConfig, refreshToken = 0 }: LabelPageProps): JSX.Element {
  type LabelError = { message: string; status?: number; data?: unknown }

  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<LabelError | null>(null)
  const [label, setLabel] = useState<LabelRenderResponse | null>(null)
  const [reloadToken, setReloadToken] = useState(0)
  const [printers, setPrinters] = useState<Printer[]>([])
  const [printersLoading, setPrintersLoading] = useState(true)
  const [selectedPrinterId, setSelectedPrinterId] = useState<number | null>(null)
  const [copies, setCopies] = useState(1)
  const [printing, setPrinting] = useState(false)
  const [printStatus, setPrintStatus] = useState<{ tone: 'success' | 'error'; message: string } | null>(null)

  const printingConfig = ((pageConfig?.config as any)?.label?.printing || {}) as {
    printer_code?: string
    copies?: number
  }
  const printerStorageKey = `label-page-printer:${pageName}`
  const selectedPrinter = printers.find(printer => printer.id === selectedPrinterId) || null
  const apiEndpointUrl = typeof window !== 'undefined' ? `${window.location.origin}/api/print-jobs` : '/api/print-jobs'
  const apiExampleBody = JSON.stringify(
    {
      page_name: pageName,
      params: label?.parameters || {},
      ...(selectedPrinter?.code ? { printer_code: selectedPrinter.code } : { printer_id: 1 }),
      copies: copies > 0 ? copies : 1,
      priority: 0,
    },
    null,
    2
  )

  useEffect(() => {
    let mounted = true

    const load = async () => {
      try {
        setLoading(true)
        setError(null)
        const response = await renderLabelPage(pageName, urlParams)
        if (!mounted) return
        setLabel(response)
      } catch (e: any) {
        if (!mounted) return
        if (e instanceof HttpError) {
          setError({ message: e.message, status: e.status, data: e.data })
        } else {
          setError({ message: e?.message || 'Failed to render label' })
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

  useEffect(() => {
    const configuredCopies = Number(printingConfig?.copies)
    setCopies(configuredCopies > 0 ? configuredCopies : 1)
  }, [pageName, printingConfig?.copies])

  useEffect(() => {
    let mounted = true

    const loadPrinters = async () => {
      try {
        setPrintersLoading(true)
        const response = await listPrinters({ active_only: true, kind: 'label' })
        if (!mounted) return

        const nextPrinters = response.printers || []
        setPrinters(nextPrinters)

        let preferredCode = (printingConfig?.printer_code || '').trim()
        try {
          const storedCode = window.localStorage.getItem(printerStorageKey)
          if (storedCode) preferredCode = storedCode
        } catch {
          // Ignore localStorage issues.
        }

        const preferredPrinter = nextPrinters.find(printer => printer.code === preferredCode)
        setSelectedPrinterId(preferredPrinter?.id || nextPrinters[0]?.id || null)
      } catch {
        if (!mounted) return
        setPrinters([])
        setSelectedPrinterId(null)
      } finally {
        if (mounted) setPrintersLoading(false)
      }
    }

    loadPrinters()
    return () => {
      mounted = false
    }
  }, [pageName, printerStorageKey, printingConfig?.printer_code])

  const handleSelectPrinter = (printerId: number | null) => {
    setSelectedPrinterId(printerId)
    const printer = printers.find(item => item.id === printerId)
    try {
      if (printer?.code) window.localStorage.setItem(printerStorageKey, printer.code)
      else window.localStorage.removeItem(printerStorageKey)
    } catch {
      // Ignore localStorage issues.
    }
  }

  const handlePrint = async () => {
    if (!label?.zpl || !selectedPrinterId) return

    try {
      setPrinting(true)
      setPrintStatus(null)
      const response = await queuePrintJob({
        job_type: 'template',
        page_name: pageName,
        params: label.parameters,
        printer_id: selectedPrinterId,
        copies: copies > 0 ? copies : 1,
        metadata: {
          page_name: pageName,
          parameters: label.parameters,
          media: label.media,
        },
      })
      setPrintStatus({ tone: 'success', message: `Print job #${response.id} queued successfully.` })
    } catch (e: any) {
      if (e instanceof HttpError) {
        setPrintStatus({ tone: 'error', message: e.message })
      } else {
        setPrintStatus({ tone: 'error', message: e?.message || 'Failed to queue print job' })
      }
    } finally {
      setPrinting(false)
    }
  }

  if (error) {
    return (
      <ErrorDisplay
        title="Error loading label"
        message={error.message}
        details={
          error.status != null || error.data !== undefined ? { status: error.status, data: error.data } : undefined
        }
      />
    )
  }

  if (loading || !label) {
    return (
      <DelayedLoading>
        <div className="p-4 text-sm text-slate-600">Loading label…</div>
      </DelayedLoading>
    )
  }

  return (
    <div className="min-h-full bg-slate-50">
      <div className="overflow-auto p-4">
        <div className="mb-3 flex justify-end">
          <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50/95 p-2 shadow-sm backdrop-blur-sm">
            <select
              className="rounded border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700"
              value={selectedPrinterId ?? ''}
              onChange={e => handleSelectPrinter(e.target.value ? Number(e.target.value) : null)}
              disabled={printersLoading || printers.length === 0}
            >
              <option value="">
                <DelayedLoading blocksPage={false} active={printersLoading} fallback="Select printer">
                  Loading printers…
                </DelayedLoading>
              </option>
              {printers.map(printer => (
                <option key={printer.id} value={printer.id}>
                  {printer.name}
                </option>
              ))}
            </select>
            <input
              type="number"
              min="1"
              step="1"
              className="w-20 rounded border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700"
              value={copies}
              onChange={e => setCopies(Math.max(1, Number(e.target.value) || 1))}
              aria-label="Copies"
            />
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
              onClick={handlePrint}
              disabled={!selectedPrinterId || printing || !label.zpl}
              className="inline-flex items-center gap-2 rounded border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700 hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-60"
            >
              <PrinterIcon className="h-4 w-4" />
              {printing ? 'Printing...' : 'Print'}
            </button>
          </div>
        </div>

        <div className="mx-auto max-w-5xl space-y-4">
          {printStatus ? (
            <div
              className={`rounded-xl border px-4 py-3 text-sm ${
                printStatus.tone === 'success'
                  ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
                  : 'border-rose-200 bg-rose-50 text-rose-800'
              }`}
            >
              {printStatus.message}
            </div>
          ) : null}
          <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="mb-3 flex items-start justify-between gap-4">
              <div>
                <h2 className="text-sm font-semibold text-slate-900">API Example</h2>
                <p className="mt-1 text-sm text-slate-600">
                  Queue this label page directly with the printing API. Provide exactly one of
                  <code className="mx-1 rounded bg-slate-100 px-1 py-0.5 text-xs text-slate-700">printer_id</code>
                  or
                  <code className="mx-1 rounded bg-slate-100 px-1 py-0.5 text-xs text-slate-700">printer_code</code>.
                </p>
              </div>
            </div>
            <div className="space-y-3">
              <div>
                <div className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">Endpoint URL</div>
                <div className="overflow-auto rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-xs text-slate-800">
                  POST {apiEndpointUrl}
                </div>
              </div>
              <div>
                <div className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">POST Body</div>
                <pre className="overflow-auto rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs text-slate-800">
                  {apiExampleBody}
                </pre>
              </div>
              <p className="text-xs text-slate-500">
                Authenticate with your normal signed-in session or send an
                <code className="mx-1 rounded bg-slate-100 px-1 py-0.5 text-[11px] text-slate-700">X-API-Key</code>
                header.
              </p>
            </div>
          </div>
          <ZplPreview zpl={label.zpl} media={label.media} />
        </div>
      </div>
    </div>
  )
}
