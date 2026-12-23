import React, { useState } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'

export type ErrorDetails = {
  status?: number
  data?: unknown
}

type ErrorDisplayProps = {
  /** Short user-facing title, e.g. "Error loading table" */
  title: string
  /** User-friendly message (e.g. from API or generic fallback) */
  message: string
  /** Optional HTTP/details for expandable debug section */
  details?: ErrorDetails
  /** Optional extra class for the wrapper */
  diagnostic?: string
  className?: string
}

export function ErrorDisplay({ title, message, details, diagnostic, className = '' }: ErrorDisplayProps) {
  const [expanded, setExpanded] = useState(false)
  const hasDetails = details && (details.status != null || details.data !== undefined)

  return (
    <div
      role="alert"
      data-page-error={diagnostic || title}
      data-status={details?.status}
      className={`p-4 ${className}`}
    >
      <div className="bg-red-50 border border-red-200 rounded-lg p-4">
        <p className="text-red-800 font-medium">{title}</p>
        <p data-error-message className="text-red-600 text-sm mt-1">
          {message}
        </p>
        {hasDetails && (
          <div className="mt-3">
            <button
              type="button"
              onClick={() => setExpanded(e => !e)}
              className="flex items-center gap-1 text-red-700 text-sm font-medium hover:underline focus:outline-none focus:ring-2 focus:ring-red-300 rounded"
            >
              {expanded ? <ChevronDown className="w-4 h-4 shrink-0" /> : <ChevronRight className="w-4 h-4 shrink-0" />}
              {expanded ? 'Hide details' : 'Show details'}
            </button>
            {expanded && (
              <pre className="mt-2 p-3 bg-red-100/60 border border-red-200 rounded text-xs text-red-900 overflow-x-auto overflow-y-auto max-h-64 whitespace-pre-wrap break-words font-mono">
                {details.status != null && `HTTP ${details.status}\n\n`}
                {details.data !== undefined && JSON.stringify(details.data, null, 2)}
              </pre>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
