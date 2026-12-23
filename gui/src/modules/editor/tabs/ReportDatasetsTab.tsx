import React, { useMemo, useState } from 'react'
import { Loader2, Plus, Play, Trash2 } from 'lucide-react'
import type { ReportDatasetPreviewResponse } from '../../../lib/api'
import ParametersHelper from '../components/ParametersHelper'
import SqlEditor from '../components/SqlEditor'

type DatasetMode = 'many' | 'one' | 'scalar'
type DatasetConfig = {
  sql?: string
  mode?: DatasetMode
  preview?: {
    generated_at?: string
    headers?: string[]
    sample_data?: any
    shape?: any
    parameters?: Record<string, any>
  }
}

type ReportDatasetsTabProps = {
  datasets: Record<string, DatasetConfig>
  parameters?: Record<string, { description?: string; default?: any; type?: string }>
  previewParams?: Record<string, string>
  onChangePreviewParam: (name: string, value: string) => void
  onChangeDataset: (name: string, updates: DatasetConfig) => void
  onAddDataset: (name: string) => void
  onDeleteDataset: (name: string) => void
  onPreviewDataset: (name: string) => Promise<ReportDatasetPreviewResponse>
}

function datasetNamesFromMap(datasets: Record<string, DatasetConfig>): string[] {
  return Object.keys(datasets || {}).sort()
}

export default function ReportDatasetsTab({
  datasets,
  parameters,
  previewParams,
  onChangePreviewParam,
  onChangeDataset,
  onAddDataset,
  onDeleteDataset,
  onPreviewDataset,
}: ReportDatasetsTabProps) {
  const datasetNames = useMemo(() => datasetNamesFromMap(datasets), [datasets])
  const [selectedName, setSelectedName] = useState<string>(datasetNames[0] || '')
  const [newName, setNewName] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [previewError, setPreviewError] = useState<string | null>(null)
  const [previewBusy, setPreviewBusy] = useState(false)

  const effectiveSelectedName = datasetNames.includes(selectedName) ? selectedName : datasetNames[0] || ''
  const selectedDataset = (effectiveSelectedName ? datasets[effectiveSelectedName] : null) || null

  const handleAdd = () => {
    const name = newName.trim()
    if (!name) return
    if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(name)) {
      setError('Use letters, numbers, and underscore; must not start with a number')
      return
    }
    if ((datasets || {})[name]) {
      setError('A dataset with that name already exists')
      return
    }
    onAddDataset(name)
    setSelectedName(name)
    setNewName('')
    setError(null)
  }

  const handlePreview = async () => {
    if (!effectiveSelectedName) return
    try {
      setPreviewBusy(true)
      setPreviewError(null)
      await onPreviewDataset(effectiveSelectedName)
    } catch (e: any) {
      setPreviewError(e?.message || 'Preview failed')
    } finally {
      setPreviewBusy(false)
    }
  }

  return (
    <div className="grid grid-cols-[260px_1fr] gap-4 min-h-[520px]">
      <aside className="border rounded-xl bg-slate-50 p-3 space-y-3">
        <div className="text-sm font-semibold text-slate-800">Datasets</div>
        <div className="flex items-center gap-2">
          <input
            className="border rounded px-2 py-1 text-sm flex-1 bg-white"
            placeholder="header, lines, totals"
            value={newName}
            onChange={e => {
              setNewName(e.target.value)
              setError(null)
            }}
          />
          <button className="border rounded px-2 py-1 bg-white" onClick={handleAdd} title="Add dataset">
            <Plus className="h-4 w-4" />
          </button>
        </div>
        {error ? <div className="text-xs text-red-600">{error}</div> : null}
        <div className="space-y-1">
          {datasetNames.length === 0 ? (
            <div className="text-sm text-slate-500">No datasets yet.</div>
          ) : (
            datasetNames.map(name => {
              const item = datasets[name] || {}
              const isActive = name === effectiveSelectedName
              return (
                <button
                  key={name}
                  className={
                    isActive
                      ? 'w-full rounded-lg border border-indigo-600 bg-indigo-50 px-3 py-2 text-left'
                      : 'w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-left hover:border-slate-300'
                  }
                  onClick={() => setSelectedName(name)}
                >
                  <div className="text-sm font-medium text-slate-800">{name}</div>
                  <div className="text-xs text-slate-500">{item.mode || 'many'}</div>
                </button>
              )
            })
          )}
        </div>
      </aside>

      <section className="space-y-4">
        {selectedDataset && effectiveSelectedName ? (
          <>
            <div className="flex items-center justify-between gap-3">
              <div>
                <div className="text-sm font-semibold text-slate-800">{effectiveSelectedName}</div>
                <div className="text-xs text-slate-500">
                  Named SQL dataset exposed to Jinja as `data.{effectiveSelectedName}`.
                </div>
              </div>
              <div className="flex items-center gap-2">
                <button
                  className="inline-flex items-center gap-2 rounded border px-3 py-1.5 text-sm"
                  onClick={handlePreview}
                  disabled={previewBusy}
                >
                  {previewBusy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
                  Preview
                </button>
                <button
                  className="inline-flex items-center gap-2 rounded border border-red-200 px-3 py-1.5 text-sm text-red-700"
                  onClick={() => {
                    onDeleteDataset(effectiveSelectedName)
                    setSelectedName(datasetNames.filter(n => n !== effectiveSelectedName)[0] || '')
                  }}
                >
                  <Trash2 className="h-4 w-4" />
                  Delete
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-[140px_1fr] gap-3 items-start">
              <div>
                <label className="block text-[11px] text-slate-500 mb-1">Mode</label>
                <select
                  className="border rounded px-2 py-1 w-full"
                  value={selectedDataset.mode || 'many'}
                  onChange={e =>
                    onChangeDataset(effectiveSelectedName, { ...selectedDataset, mode: e.target.value as DatasetMode })
                  }
                >
                  <option value="many">many</option>
                  <option value="one">one</option>
                  <option value="scalar">scalar</option>
                </select>
              </div>
              <ParametersHelper parameters={parameters} title="Parameters" />
            </div>

            {parameters && Object.keys(parameters).length > 0 ? (
              <div className="space-y-2">
                <div className="text-sm font-semibold text-slate-800">Preview Parameters</div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                  {Object.entries(parameters).map(([name, spec]) => (
                    <label key={name} className="block">
                      <div className="mb-1 text-[11px] text-slate-500">{spec.description || name}</div>
                      <input
                        className="border rounded px-2 py-1 w-full text-sm"
                        type={spec.type === 'number' ? 'number' : spec.type === 'date' ? 'date' : 'text'}
                        value={previewParams?.[name] ?? ''}
                        onChange={e => onChangePreviewParam(name, e.target.value)}
                        placeholder={name}
                      />
                    </label>
                  ))}
                </div>
              </div>
            ) : null}

            <SqlEditor
              value={selectedDataset.sql || ''}
              onChange={next => onChangeDataset(effectiveSelectedName, { ...selectedDataset, sql: next })}
              placeholder="SELECT ... WHERE po_number = :po_number"
            />

            {previewError ? <div className="text-sm text-red-600">{previewError}</div> : null}

            <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
              <div className="space-y-2">
                <div className="text-sm font-semibold text-slate-800">Saved Preview Shape</div>
                <pre className="min-h-[220px] overflow-auto rounded-xl border bg-slate-50 p-3 text-xs">
                  {JSON.stringify(selectedDataset.preview?.shape || null, null, 2)}
                </pre>
              </div>
              <div className="space-y-2">
                <div className="text-sm font-semibold text-slate-800">Saved Sample Data</div>
                <pre className="min-h-[220px] overflow-auto rounded-xl border bg-slate-50 p-3 text-xs">
                  {JSON.stringify(selectedDataset.preview?.sample_data || null, null, 2)}
                </pre>
              </div>
            </div>

            {selectedDataset.preview?.headers && selectedDataset.preview.headers.length > 0 ? (
              <div className="border rounded-xl overflow-hidden">
                <div className="border-b bg-slate-50 px-3 py-2 text-sm font-semibold text-slate-800">Preview Table</div>
                <div className="overflow-auto">
                  <table className="w-full text-sm">
                    <thead className="bg-slate-50">
                      <tr>
                        {selectedDataset.preview.headers.map(header => (
                          <th key={header} className="border-b px-3 py-2 text-left">
                            {header}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {Array.isArray(selectedDataset.preview.sample_data) &&
                      selectedDataset.preview.sample_data.length > 0 ? (
                        selectedDataset.preview.sample_data.map((row: any, index: number) => (
                          <tr key={index} className={index % 2 ? 'bg-white' : 'bg-slate-50'}>
                            {selectedDataset.preview!.headers!.map(header => (
                              <td key={header} className="border-b px-3 py-2 text-xs">
                                {String(row?.[header] ?? '')}
                              </td>
                            ))}
                          </tr>
                        ))
                      ) : (
                        <tr>
                          <td
                            className="px-3 py-2 text-sm text-slate-500"
                            colSpan={selectedDataset.preview.headers.length}
                          >
                            No rows
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            ) : null}
          </>
        ) : (
          <div className="rounded-xl border border-dashed p-8 text-sm text-slate-500">
            Create a dataset to start writing report SQL and saving sample output into the page JSON.
          </div>
        )}
      </section>
    </div>
  )
}
