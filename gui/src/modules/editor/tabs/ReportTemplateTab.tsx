import React from 'react'

type ReportTemplateTabProps = {
  templateHtml: string
  onChangeTemplateHtml: (value: string) => void
  datasets?: Record<string, any>
  parameters?: Record<string, { description?: string; default?: any; type?: string }>
}

export default function ReportTemplateTab({ templateHtml, onChangeTemplateHtml, datasets }: ReportTemplateTabProps) {
  const names = Object.keys(datasets || {}).sort()
  return (
    <div className="space-y-3">
      <div>
        <div className="text-sm font-semibold text-slate-800">Template HTML</div>
        <div className="text-xs text-slate-500">
          Rendered server-side with Jinja. Use datasets via <code>data.dataset_name</code> and page parameters via{' '}
          <code>params</code>.
        </div>
      </div>
      <div className="rounded-xl border bg-slate-50 p-3 text-xs text-slate-700">
        <div className="font-semibold text-slate-800 mb-2">Available helpers</div>
        <div>
          `page`, `params`, `parameters`, `data`, `datasets`, `generated_at`, `current_user`, `barcode_svg`,
          `qrcode_svg`
        </div>
        <div className="mt-2">
          Preferred dataset access: <code>{'{{ data.dataset_name }}'}</code> or{' '}
          <code>{'{% for row in data.dataset_name %}...{% endfor %}'}</code>
        </div>
        <div className="mt-2">
          Barcode example: <code>{'{{ barcode_svg(params.po_number, width="70mm") }}'}</code>
        </div>
        <div className="mt-2">
          QR example: <code>{'{{ qrcode_svg(params.po_number, size="24mm") }}'}</code>
        </div>
        <div className="mt-2">Datasets: {names.length ? names.join(', ') : 'none yet'}</div>
      </div>
      <textarea
        className="border rounded w-full min-h-[420px] p-3 font-mono text-sm"
        value={templateHtml}
        onChange={e => onChangeTemplateHtml(e.target.value)}
        placeholder='<div class="report-page">...</div>'
      />
    </div>
  )
}
