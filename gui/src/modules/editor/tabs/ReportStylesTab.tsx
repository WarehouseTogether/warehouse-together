import React from 'react'

type ReportStylesTabProps = {
  stylesCss: string
  onChangeStylesCss: (value: string) => void
}

export default function ReportStylesTab({ stylesCss, onChangeStylesCss }: ReportStylesTabProps) {
  return (
    <div className="space-y-3">
      <div>
        <div className="text-sm font-semibold text-slate-800">Print Styles</div>
        <div className="text-xs text-slate-500">
          Optional CSS injected into the A4 wrapper. Leave blank to use the default report styles.
        </div>
      </div>
      <textarea
        className="border rounded w-full min-h-[360px] p-3 font-mono text-sm"
        value={stylesCss}
        onChange={e => onChangeStylesCss(e.target.value)}
        placeholder="@page { size: A4; margin: 12mm; }"
      />
    </div>
  )
}
