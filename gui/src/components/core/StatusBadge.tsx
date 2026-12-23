import React from 'react'
import { Check, Circle, Info, CircleCheck, TriangleAlert, CircleX } from 'lucide-react'

export const STATUS_SEVERITIES = ['neutral', 'info', 'success', 'warning', 'danger'] as const
export type StatusSeverity = (typeof STATUS_SEVERITIES)[number]
export type StatusMapping = Record<string, { label: string; severity: StatusSeverity; icon_only?: boolean }>

const styles = {
  neutral: { Icon: Circle, className: 'bg-slate-100 text-slate-700 ring-slate-200' },
  info: { Icon: Info, className: 'bg-sky-50 text-sky-800 ring-sky-200' },
  success: { Icon: CircleCheck, className: 'bg-emerald-50 text-emerald-800 ring-emerald-200' },
  warning: { Icon: TriangleAlert, className: 'bg-amber-50 text-amber-900 ring-amber-200' },
  danger: { Icon: CircleX, className: 'bg-red-50 text-red-800 ring-red-200' },
}

/** Exact raw-value mapping; unknown values remain visible and neutral. */
export function StatusBadge({ value, mapping }: { value: unknown; mapping?: StatusMapping }) {
  if (value === null || value === undefined || String(value).trim() === '') return <span>—</span>
  const raw = String(value)
  const entry = mapping && Object.prototype.hasOwnProperty.call(mapping, raw) ? mapping[raw] : undefined
  const severity = entry && STATUS_SEVERITIES.includes(entry.severity) ? entry.severity : 'neutral'
  const { Icon, className } = styles[severity]
  if (entry?.icon_only) {
    const CompactIcon = severity === 'success' ? Check : Icon
    return (
      <span title={entry.label} data-status-severity={severity} className="inline-flex items-center align-middle">
        <CompactIcon aria-hidden="true" className="h-[1em] w-[1em] shrink-0" />
        <span className="sr-only">{entry.label}</span>
      </span>
    )
  }
  return (
    <span
      title={raw}
      data-status-severity={severity}
      className={`inline-flex max-w-full items-center gap-1.5 rounded-full px-2 py-0.5 align-middle ring-1 ring-inset ${className}`}
    >
      <Icon aria-hidden="true" className="h-[1em] w-[1em] shrink-0" />
      <span className="break-words">{entry?.label || raw}</span>
    </span>
  )
}
