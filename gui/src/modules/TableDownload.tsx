import React, { useEffect, useRef, useState } from 'react'
import { Download } from 'lucide-react'
import { getTableExportLayouts, tableExportUrl, type DataTableParams, type TableExportLayout } from '../lib/api'
import { downloadFrom } from '../lib/download'

/** Download a table's rows as a file, with the filters, search and sorting on screen. */
export default function TableDownload({
  pageName,
  getParams,
  getColumns,
  onError,
}: {
  pageName: string
  /** What the table last asked the server for. */
  getParams: () => DataTableParams
  /** The columns on screen, in order. */
  getColumns: () => string[]
  onError: (message: string) => void
}) {
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [layouts, setLayouts] = useState<TableExportLayout[]>([])
  const rootRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    let current = true
    // Layouts are extra: Excel and CSV still work if they cannot be fetched.
    getTableExportLayouts(pageName)
      .then(found => current && setLayouts(found))
      .catch(() => current && setLayouts([]))
    const dismiss = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('pointerdown', dismiss)
    return () => {
      current = false
      document.removeEventListener('pointerdown', dismiss)
    }
  }, [open, pageName])

  const download = async (choice: { format: 'xlsx' | 'csv' } | { layout: number }) => {
    setOpen(false)
    setBusy(true)
    try {
      await downloadFrom(tableExportUrl(pageName, getParams(), { ...choice, columns: getColumns() }))
    } catch (error) {
      onError(error instanceof Error ? error.message : 'The download failed')
    } finally {
      setBusy(false)
    }
  }

  const itemClass =
    'flex w-full items-center rounded-lg px-3 py-2 text-left text-sm text-slate-700 transition hover:bg-slate-50'

  return (
    <div
      ref={rootRef}
      className="relative"
      onKeyDown={event => {
        if (event.key === 'Escape' && open) {
          event.stopPropagation()
          setOpen(false)
        }
      }}
    >
      <button
        type="button"
        className="inline-flex h-10 w-10 items-center justify-center rounded-xl border border-slate-200 bg-white text-slate-600 shadow-sm transition-all hover:bg-slate-50 hover:text-slate-800 focus:border-indigo-500 focus:outline-none focus:ring-4 focus:ring-indigo-500/10 disabled:opacity-50"
        title={busy ? 'Preparing the file…' : 'Download'}
        aria-label={busy ? 'Preparing the file' : 'Download'}
        aria-expanded={open}
        disabled={busy}
        onClick={() => setOpen(value => !value)}
      >
        <Download className={`h-4 w-4 ${busy ? 'animate-pulse' : ''}`} aria-hidden="true" />
      </button>
      {open && (
        <div className="absolute left-0 top-[calc(100%+8px)] z-30 w-[240px] rounded-xl border bg-white p-2 shadow-lg">
          <button type="button" className={itemClass} onClick={() => void download({ format: 'xlsx' })}>
            Excel
          </button>
          <button type="button" className={itemClass} onClick={() => void download({ format: 'csv' })}>
            CSV
          </button>
          {layouts.length > 0 && (
            <div className="mt-1 border-t border-slate-100 pt-1">
              {layouts.map(layout => (
                <button
                  key={layout.id}
                  type="button"
                  className={itemClass}
                  onClick={() => void download({ layout: layout.id })}
                >
                  {layout.name}
                </button>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
