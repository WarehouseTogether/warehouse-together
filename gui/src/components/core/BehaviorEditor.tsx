import React from 'react'
import type { Condition, ConditionalBehavior } from '../../lib/pageConditions'

type Reference = { source: 'form' | 'params' | 'row' | 'selection'; field: string; label: string }
type Props = {
  value: ConditionalBehavior
  references: Reference[]
  onChange: (updates: Partial<ConditionalBehavior>) => void
  required?: boolean
}
const operators = {
  eq: 'Equals',
  ne: 'Does not equal',
  in: 'Is one of',
  not_in: 'Is not one of',
  gt: 'Greater than',
  gte: 'At least',
  lt: 'Less than',
  lte: 'At most',
  empty: 'Is empty',
  not_empty: 'Is not empty',
}
const control = 'w-full rounded border border-slate-300 px-2 py-1 text-sm font-normal'
export default function BehaviorEditor({ value, references, onChange, required = false }: Props) {
  const initial = (): Condition => ({
    source: references[0]?.source || 'form',
    field: references[0]?.field || '',
    op: 'eq',
    value: '',
  })
  const renderRule = (rule: Condition, update: (next: Condition) => void, depth = 0): React.ReactNode => {
    const mode = 'all' in rule ? 'all' : 'any' in rule ? 'any' : 'not' in rule ? 'not' : 'comparison'
    return (
      <div className="space-y-2 rounded border border-slate-200 p-2">
        <select
          aria-label="Match conditions"
          className={control}
          value={mode}
          onChange={e => {
            const next = e.target.value
            update(
              next === 'comparison'
                ? initial()
                : next === 'not'
                  ? { not: initial() }
                  : next === 'all'
                    ? { all: [initial()] }
                    : { any: [initial()] }
            )
          }}
        >
          <option value="comparison">Compare a value</option>
          {depth < 5 && (
            <>
              <option value="all">All conditions</option>
              <option value="any">Any condition</option>
              <option value="not">Not</option>
            </>
          )}
        </select>
        {'all' in rule || 'any' in rule ? (
          (() => {
            const key = 'all' in rule ? 'all' : 'any'
            const children = 'all' in rule ? rule.all : rule.any
            const replace = (next: Condition[]) => update(key === 'all' ? { all: next } : { any: next })
            return (
              <>
                {children.map((child, index) => (
                  <div key={index}>
                    {renderRule(child, next => replace(children.map((r, i) => (i === index ? next : r))), depth + 1)}
                    {children.length > 1 && (
                      <button
                        type="button"
                        className="text-xs text-slate-600"
                        onClick={() => replace(children.filter((_, i) => i !== index))}
                      >
                        Remove condition
                      </button>
                    )}
                  </div>
                ))}
                <button
                  type="button"
                  className="text-xs text-indigo-600"
                  onClick={() => replace([...children, initial()])}
                >
                  Add condition
                </button>
              </>
            )
          })()
        ) : 'not' in rule ? (
          renderRule(rule.not, next => update({ not: next }), depth + 1)
        ) : (
          <>
            <select
              aria-label="Condition value source"
              className={control}
              value={`${rule.source}.${rule.field}`}
              onChange={e => {
                const ref = references.find(r => `${r.source}.${r.field}` === e.target.value)
                if (ref) update({ ...rule, source: ref.source, field: ref.field })
              }}
            >
              {references.map(ref => (
                <option key={`${ref.source}.${ref.field}`} value={`${ref.source}.${ref.field}`}>
                  {ref.label}
                </option>
              ))}
            </select>
            <select
              aria-label="Comparison"
              className={control}
              value={rule.op}
              onChange={e => {
                const op = e.target.value as typeof rule.op
                const next = { ...rule, op }
                if (op === 'empty' || op === 'not_empty') delete next.value
                else
                  next.value = op === 'in' || op === 'not_in' ? [''] : ['gt', 'gte', 'lt', 'lte'].includes(op) ? 0 : ''
                update(next)
              }}
            >
              {Object.entries(operators).map(([op, label]) => (
                <option key={op} value={op}>
                  {label}
                </option>
              ))}
            </select>
            {rule.op !== 'empty' &&
              rule.op !== 'not_empty' &&
              (rule.op === 'in' || rule.op === 'not_in' ? (
                <label className="block text-xs text-slate-500">
                  One value per line
                  <textarea
                    aria-label="Comparison values"
                    className={control}
                    value={Array.isArray(rule.value) ? rule.value.join('\n') : ''}
                    onChange={e => update({ ...rule, value: e.target.value.split('\n') })}
                  />
                </label>
              ) : (
                <input
                  aria-label="Comparison value"
                  className={control}
                  type={['gt', 'gte', 'lt', 'lte'].includes(rule.op) ? 'number' : 'text'}
                  value={String(rule.value ?? '')}
                  onChange={e =>
                    update({
                      ...rule,
                      value: ['gt', 'gte', 'lt', 'lte'].includes(rule.op) ? Number(e.target.value) : e.target.value,
                    })
                  }
                />
              ))}
          </>
        )}
      </div>
    )
  }
  const settings = [
    ['visible_when', 'Show when'],
    ...(required ? [['required_when', 'Required when']] : []),
    ['disabled_when', 'Disable when'],
  ] as Array<['visible_when' | 'required_when' | 'disabled_when', string]>
  return (
    <details className="rounded border border-slate-200 p-3 text-sm">
      <summary className="cursor-pointer font-medium text-slate-700">Conditional behavior</summary>
      <div className="mt-3 space-y-3">
        <p className="text-xs text-slate-500">
          Rules use current values. Hidden fields retain their values. Row conditions need one selected row.
        </p>
        {settings.map(([key, label]) => (
          <div key={key} className="space-y-2">
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={!!value[key]}
                disabled={!value[key] && !references.length}
                onChange={e => onChange({ [key]: e.target.checked ? initial() : undefined })}
              />
              {label}
            </label>
            {value[key] && renderRule(value[key]!, next => onChange({ [key]: next }))}
          </div>
        ))}
        {value.disabled_when && (
          <label className="block text-xs text-slate-500">
            Explanation when disabled
            <input
              className={control}
              value={value.disabled_reason || ''}
              onChange={e => onChange({ disabled_reason: e.target.value || undefined })}
            />
          </label>
        )}
      </div>
    </details>
  )
}
