import React, { useMemo, useState } from 'react'

type Param = { description?: string; default?: string; type?: string }

type ParametersTabProps = {
  parameters: Record<string, Param>
  onChangeParam: (paramName: string, next: Param) => void
  onAddParam?: (name: string, initial?: Param) => void
  onDeleteParam?: (name: string) => void
}

export default function ParametersTab({ parameters, onChangeParam, onAddParam, onDeleteParam }: ParametersTabProps) {
  const entries = useMemo(() => Object.entries(parameters || {}), [parameters])
  const [newName, setNewName] = useState('')
  const [error, setError] = useState<string | null>(null)

  const addDisabled = !newName.trim()
  const handleAdd = () => {
    const name = newName.trim()
    if (!name) return
    const valid = /^[A-Za-z_][A-Za-z0-9_]*$/.test(name)
    if (!valid) {
      setError('Use letters, numbers, and underscore; must not start with a number')
      return
    }
    if ((parameters || {})[name] !== undefined) {
      setError('A parameter with that name already exists')
      return
    }
    setError(null)
    if (onAddParam) onAddParam(name, { type: 'string' })
    setNewName('')
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2">
        <input
          className="border rounded px-2 py-1 text-sm flex-1"
          placeholder="New parameter name (e.g. customer_id)"
          value={newName}
          onChange={e => {
            setNewName(e.target.value)
            setError(null)
          }}
        />
        <button
          className="text-white bg-indigo-600 hover:bg-indigo-700 text-sm rounded px-3 py-1.5 disabled:opacity-50"
          disabled={addDisabled}
          onClick={handleAdd}
        >
          Add parameter
        </button>
      </div>
      {error && <div className="text-xs text-red-600">{error}</div>}

      {entries.length === 0 && <div className="text-sm text-slate-500">No parameters defined.</div>}

      {entries.map(([name, p]) => (
        <div
          key={name}
          className="border rounded-xl p-3 bg-white grid grid-cols-1 md:grid-cols-[1fr_1fr_1fr_auto] gap-2 items-center"
        >
          <div>
            <div className="text-[11px] text-slate-500">Name</div>
            <div className="font-mono text-sm">{name}</div>
          </div>
          <div>
            <label className="block text-[11px] text-slate-500 mb-1">Description</label>
            <input
              className="border rounded px-2 py-1 w-full"
              value={p.description || ''}
              onChange={e => onChangeParam(name, { ...p, description: e.target.value })}
            />
          </div>
          <div>
            <label className="block text-[11px] text-slate-500 mb-1">Default</label>
            <input
              className="border rounded px-2 py-1 w-full"
              value={p.default || ''}
              onChange={e => onChangeParam(name, { ...p, default: e.target.value })}
            />
          </div>
          <div className="flex items-center gap-2">
            <div className="flex-1">
              <label className="block text-[11px] text-slate-500 mb-1">Type</label>
              <select
                className="border rounded px-2 py-1 w-full"
                value={p.type || 'string'}
                onChange={e => onChangeParam(name, { ...p, type: e.target.value })}
              >
                <option value="string">string</option>
                <option value="number">number</option>
                <option value="date">date</option>
              </select>
            </div>
            {onDeleteParam && (
              <button className="text-red-600 border rounded px-2 py-1 text-xs" onClick={() => onDeleteParam(name)}>
                Delete
              </button>
            )}
          </div>
        </div>
      ))}
    </div>
  )
}
