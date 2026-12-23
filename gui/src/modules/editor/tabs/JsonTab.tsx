import React from 'react'

type JsonTabProps = {
  jsonText: string
  error: string | null
  onChangeText: (value: string) => void
  onReset: () => void
  onApply: () => void
  onCopy: () => void
}

export default function JsonTab({ jsonText, error, onChangeText, onReset, onApply, onCopy }: JsonTabProps) {
  return (
    <div className="space-y-2">
      <div className="text-sm text-slate-700">Configuration JSON</div>
      <textarea
        className="border rounded w-full h-72 p-2 font-mono text-xs"
        value={jsonText}
        onChange={e => onChangeText(e.target.value)}
      />
      {error && <div className="text-sm text-red-600">{error}</div>}
      <div className="flex items-center gap-2">
        <button className="text-sm border rounded px-3 py-1.5" onClick={onReset}>
          Reset
        </button>
        <button className="text-sm border rounded px-3 py-1.5" onClick={onApply}>
          Apply JSON
        </button>
        <button className="text-sm border rounded px-3 py-1.5" onClick={onCopy}>
          Copy
        </button>
      </div>
    </div>
  )
}
