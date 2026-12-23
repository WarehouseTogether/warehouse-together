import React from 'react'
import { usePageGuidancePreferences } from '../../providers/PageGuidancePreferences'

/** The same configured instructions belong on full pages and embedded pages. */
export function PageGuidance({ config }: { config?: { header?: { header_text?: unknown } } | null }) {
  const { showDescriptions } = usePageGuidancePreferences()
  const text = config?.header?.header_text
  if (!showDescriptions || typeof text !== 'string' || !text.trim()) return null

  return (
    <div className="mb-3 flex-shrink-0 rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm leading-relaxed text-slate-600 whitespace-pre-line">
      {text.trim()}
    </div>
  )
}
