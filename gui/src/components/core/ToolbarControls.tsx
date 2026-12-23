import React from 'react'

/** Shared look for page toolbars (tables, matrices, timelines). */
export const toolbarButtonClass =
  'inline-flex shrink-0 items-center whitespace-nowrap rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-medium text-slate-700 shadow-sm transition-colors hover:border-slate-300 hover:bg-slate-50 hover:text-slate-900 disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500'

export const toolbarPrimaryStyle: React.CSSProperties = {
  backgroundColor: '#4f46e5',
  borderColor: '#4f46e5',
  color: '#ffffff',
}

export const toolbarFieldClass =
  'h-10 rounded-xl border border-slate-200 bg-white px-4 text-sm text-slate-800 shadow-sm outline-none transition-all focus:border-indigo-500 focus:ring-4 focus:ring-indigo-500/10 disabled:opacity-60'

/** A toolbar select with the same arrow as the table view picker. */
export function ToolbarSelect({ className = '', ...props }: React.SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <div className="relative min-w-0 max-w-full">
      <select
        {...props}
        className={`${toolbarFieldClass} w-full min-w-0 max-w-full appearance-none pr-10 ${className}`}
      />
      <span
        className="pointer-events-none absolute inset-y-0 right-3 flex items-center text-slate-500"
        aria-hidden="true"
      >
        ▾
      </span>
    </div>
  )
}

/** A small set of choices shown side by side, such as Day / Week. */
export function SegmentedControl<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string
  value: T
  options: Array<{ value: T; label: string }>
  onChange: (value: T) => void
}) {
  return (
    <div
      role="group"
      aria-label={label}
      title={label}
      className="inline-flex h-10 shrink-0 items-center rounded-xl border border-slate-200 bg-slate-100 p-1 shadow-sm"
    >
      {options.map(option => {
        const active = option.value === value
        return (
          <button
            key={option.value}
            type="button"
            aria-pressed={active}
            onClick={() => !active && onChange(option.value)}
            className={`h-full rounded-lg px-3 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500 ${
              active
                ? 'bg-white font-semibold text-slate-900 shadow-sm'
                : 'font-medium text-slate-600 hover:text-slate-900'
            }`}
          >
            {option.label}
          </button>
        )
      })}
    </div>
  )
}
