import React, { useMemo } from 'react'

type LabelTemplateTabProps = {
  templateZpl: string
  onChangeTemplateZpl: (value: string) => void
  layout?: { elements?: any[] } | null
  datasets?: Record<string, any>
  parameters?: Record<string, { description?: string; default?: any; type?: string }>
  media?: { width_mm?: number; height_mm?: number; dpmm?: number }
}

export default function LabelTemplateTab({
  templateZpl,
  onChangeTemplateZpl,
  layout,
  datasets,
  parameters,
  media,
}: LabelTemplateTabProps) {
  const names = Object.keys(datasets || {}).sort()
  const templateContext = useMemo(() => {
    const datasetSummary = Object.entries(datasets || {}).reduce<Record<string, any>>((acc, [name, dataset]) => {
      acc[name] = {
        mode: dataset?.mode || 'many',
        preview: dataset?.preview || null,
      }
      return acc
    }, {})
    return [
      'Available variables:',
      `Parameters:\n${JSON.stringify(parameters || {}, null, 2)}`,
      `Datasets:\n${JSON.stringify(datasetSummary, null, 2)}`,
      `Media:\n${JSON.stringify(media || {}, null, 2)}`,
      `Layout:\n${JSON.stringify(layout || {}, null, 2)}`,
    ].join('\n\n')
  }, [datasets, layout, media, parameters])

  return (
    <div className="space-y-3">
      <div>
        <div className="text-sm font-semibold text-slate-800">Template ZPL</div>
        <div className="text-xs text-slate-500">
          Rendered server-side with Jinja. Use datasets via <code>data.dataset_name</code> and page parameters via{' '}
          <code>params</code>.
        </div>
      </div>
      <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
        Design edits regenerate this template from <code>label.layout</code>. Manual changes here are still allowed, but
        they become an advanced override.
      </div>
      <div className="rounded-xl border bg-slate-50 p-3 text-xs text-slate-700">
        <div className="font-semibold text-slate-800 mb-2">Available helpers</div>
        <div>`page`, `params`, `parameters`, `data`, `datasets`, `generated_at`, `current_user`, `media`</div>
        <div className="mt-2">
          Preferred dataset access: <code>{'{{ data.dataset_name }}'}</code>
        </div>
        <div className="mt-2">
          Media example: <code>{'^PW{{ (media.width_mm * media.dpmm)|round|int }}'}</code>
        </div>
        <div className="mt-2">Datasets: {names.length ? names.join(', ') : 'none yet'}</div>
        <div className="mt-2">Layout elements: {layout?.elements?.length || 0}</div>
      </div>
      <textarea
        className="border rounded w-full min-h-[420px] p-3 font-mono text-sm"
        value={templateZpl}
        onChange={e => onChangeTemplateZpl(e.target.value)}
        placeholder="^XA&#10;^FO40,40^FD{{ params.code }}^FS&#10;^XZ"
      />
      <details className="rounded-xl border bg-white p-3 text-xs text-slate-600">
        <summary className="cursor-pointer font-semibold text-slate-800">Context Snapshot</summary>
        <pre className="mt-3 overflow-auto whitespace-pre-wrap">{templateContext}</pre>
      </details>
    </div>
  )
}
