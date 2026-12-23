import React from 'react'

type ParameterDef = { description?: string; default?: any; type?: string }

export type ParametersHelperProps = {
  parameters?: Record<string, ParameterDef>
  title?: string
}

export default function ParametersHelper({ parameters, title }: ParametersHelperProps) {
  const urlParams = new URLSearchParams(window.location.hash.split('?')[1] || '')
  const urlEntries = Array.from(urlParams.entries())
  const paramEntries = Object.entries(parameters || {})

  const showConfigured = paramEntries.length > 0

  return (
    <div className="rounded-xl border bg-white p-2 text-xs text-slate-700">
      <div className="font-medium mb-1">{title || 'Parameters'}</div>
      {showConfigured ? (
        <div className="space-y-1">
          {paramEntries.map(([name, def]) => (
            <div key={name} className="flex items-center gap-2 flex-wrap">
              <code className="bg-slate-100 px-1 rounded">:{name}</code>
              {def?.type && <span className="text-slate-500">({String(def.type)})</span>}
              {def?.description && <span className="text-slate-500">{def.description}</span>}
              {def?.default !== undefined && (
                <span className="text-slate-400 ml-2">default “{String(def.default)}”</span>
              )}
              {urlParams.has(name) && (
                <span className="text-slate-400 ml-2">current “{String(urlParams.get(name))}”</span>
              )}
            </div>
          ))}
        </div>
      ) : (
        <div className="space-y-1">
          {urlEntries.length === 0 ? (
            <div className="text-slate-500">
              No parameters defined. Add them in the Parameters tab and reference with
              <code className="bg-slate-100 px-1 rounded ml-1">:param</code>.
            </div>
          ) : (
            urlEntries.map(([k, v]) => (
              <div key={k} className="flex items-center gap-2">
                <code className="bg-slate-100 px-1 rounded">:{k}</code>
                <span className="text-slate-500">e.g.</span>
                <code className="bg-slate-100 px-1 rounded">WHERE some_col = :{k}</code>
                <span className="ml-2 text-slate-400">(current “{v}”)</span>
              </div>
            ))
          )}
        </div>
      )}
    </div>
  )
}
