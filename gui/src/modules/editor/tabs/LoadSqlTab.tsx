import React, { useState } from 'react'
import type { LoadSqlPreview } from '../../../lib/api'
import SqlEditor from '../components/SqlEditor'
import ParametersHelper from '../components/ParametersHelper'

type LoadSqlTabProps = {
  loadSql: string
  pageName: string
  onUpdateLoadSql: (sql: string) => void
  onPreview?: (pageName: string, params: URLSearchParams) => Promise<Record<string, any>>
  parameters?: Record<string, { description?: string; default?: any; type?: string }>
  onRegenerateColumns?: (columns: string[]) => void
}

export default function LoadSqlTab({
  loadSql,
  pageName,
  onUpdateLoadSql,
  onPreview,
  parameters,
  onRegenerateColumns,
}: LoadSqlTabProps) {
  const [previewValues, setPreviewValues] = useState<Record<string, any> | null>(null)
  const [previewBusy, setPreviewBusy] = useState(false)
  const [previewTable, setPreviewTable] = useState<LoadSqlPreview | null>(null)
  const [regenBusy, setRegenBusy] = useState(false)

  const handlePreview = async () => {
    if (!onPreview) return

    try {
      setPreviewBusy(true)
      setPreviewValues(null)
      setPreviewTable(null)
      const params = new URLSearchParams(window.location.hash.split('?')[1] || '')
      const result = await onPreview(pageName, params)
      // Allow either value-only preview or table preview
      if ((result as any).headers && Array.isArray((result as any).rows)) {
        setPreviewTable(result as any)
      } else {
        setPreviewValues(result || {})
      }
    } catch (error: any) {
      setPreviewValues({ error: error?.message || 'Preview failed' })
    } finally {
      setPreviewBusy(false)
    }
  }

  const handleRegenerateColumns = async () => {
    if (!onPreview || !onRegenerateColumns) return
    try {
      setRegenBusy(true)
      const params = new URLSearchParams(window.location.hash.split('?')[1] || '')
      const result: any = await onPreview(pageName, params)
      let headers: string[] = []
      if (result && Array.isArray(result.headers)) {
        headers = result.headers as string[]
      } else if (result && typeof result === 'object') {
        headers = Object.keys(result)
      }
      onRegenerateColumns(headers)
      // Also show preview table if available for visual feedback
      if (result && Array.isArray(result.headers) && Array.isArray(result.rows)) {
        setPreviewTable(result as any)
        setPreviewValues(null)
      } else {
        setPreviewValues(result || {})
        setPreviewTable(null)
      }
    } catch (e) {
      // ignore for now; user can preview separately
    } finally {
      setRegenBusy(false)
    }
  }

  return (
    <div className="space-y-3">
      <div className="text-sm text-slate-700">Load SQL (executed on GET to prefill fields)</div>
      {/* Parameter helper (shared between forms and tables) */}
      <ParametersHelper parameters={parameters} title="Parameters" />
      {/* Toolbar */}
      <div className="flex items-center gap-2 text-xs">
        <div className="flex-1" />
        <button className="border rounded px-2 py-1" onClick={handlePreview} disabled={previewBusy || !onPreview}>
          Preview Prefill
        </button>
        {onRegenerateColumns && (
          <button
            className="border rounded px-2 py-1"
            onClick={handleRegenerateColumns}
            disabled={regenBusy}
            title="Run preview and capture column names for field auto-populate dropdowns"
          >
            Regenerate Columns
          </button>
        )}
        {previewBusy && <span className="text-xs text-slate-500">Running…</span>}
        {regenBusy && <span className="text-xs text-slate-500">Updating columns…</span>}
      </div>

      {/* SQL editor */}
      <SqlEditor
        value={loadSql}
        onChange={onUpdateLoadSql}
        placeholder="SELECT column1, column2 FROM table WHERE condition = :param"
      />
      {/* Preview results */}
      {previewValues && (
        <pre className="text-xs bg-slate-50 border rounded p-3 overflow-auto" style={{ maxHeight: 240 }}>
          {JSON.stringify(previewValues, null, 2)}
        </pre>
      )}
      {previewTable && (
        <div className="border rounded-xl overflow-hidden">
          {previewTable.error ? (
            <div className="text-sm text-red-600 p-3">{previewTable.error}</div>
          ) : (
            <table className="w-full text-sm">
              <thead className="bg-slate-50">
                <tr>
                  {previewTable.headers.map(h => (
                    <th key={h} className="text-left px-3 py-2 border-b">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {previewTable.rows.map((r, i) => (
                  <tr key={i} className={i % 2 ? 'bg-white' : 'bg-slate-50'}>
                    {r.map((c, j) => (
                      <td key={j} className="px-3 py-2 border-b text-xs">
                        {String(c)}
                      </td>
                    ))}
                  </tr>
                ))}
                {previewTable.rows.length === 0 && (
                  <tr>
                    <td className="px-3 py-2 text-sm text-slate-500">No rows</td>
                  </tr>
                )}
              </tbody>
            </table>
          )}
        </div>
      )}
      <div className="text-xs text-slate-500">
        Use :param syntax for URL parameters; map columns to fields using each field's{' '}
        <code className="bg-slate-100 px-1 rounded">autoPopulateColumn</code> in the JSON.
      </div>
    </div>
  )
}
