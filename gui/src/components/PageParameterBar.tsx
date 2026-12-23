import React, { useEffect, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { fetchLookupOptions, type ModelOption } from '../lib/api'
import { addIsoDays, resolveDateWord } from '../lib/dateWords'
import { buildPageHash, VIEW_NONE_VALUE } from '../lib/linkBuilder'
import { SegmentedControl, ToolbarSelect, toolbarButtonClass, toolbarFieldClass } from './core/ToolbarControls'

export type FilterParameter = {
  type?: string
  default?: unknown
  label?: string
  required?: boolean
  sort_order?: number
  options?: Array<{ value: string | number | boolean; label: string }>
  lookup_source?: string
}

/**
 * Page parameters that have a label show as filters, by sort_order. Saved
 * configs are jsonb, which does not keep object key order, so sort_order is
 * the only reliable order.
 */
export function filterParameters(parameters: Record<string, FilterParameter> | undefined) {
  return Object.entries(parameters || {})
    .filter(([, spec]) => spec && typeof spec.label === 'string' && spec.label)
    .sort(([, a], [, b]) => (a.sort_order ?? 999) - (b.sort_order ?? 999))
}

export function parameterValue(name: string, spec: FilterParameter, urlParams: URLSearchParams) {
  const value = urlParams.get(name) ?? String(spec.default ?? '')
  return spec.type === 'date' ? resolveDateWord(value) : value
}

/**
 * The URL parameters with each filter's shown value filled in, so the page's
 * data, links and actions all use what the user sees.
 */
export function shownParameters(parameters: Record<string, FilterParameter> | undefined, urlParams?: URLSearchParams) {
  const params = new URLSearchParams(urlParams)
  filterParameters(parameters).forEach(([name, spec]) => {
    const value = parameterValue(name, spec, params)
    if (value) params.set(name, value)
  })
  return params
}

/** Opens the same page with other parameters, as a new history entry unless `replace`. */
export function changePageParameters(pageName: string, params: URLSearchParams, replace = false) {
  const hash = buildPageHash(pageName, params, { defaultView: VIEW_NONE_VALUE })
  if (!replace) {
    window.location.hash = hash
    return
  }
  window.history.replaceState(null, '', hash)
  window.dispatchEvent(new HashChangeEvent('hashchange'))
}

/** A date picker between previous and next buttons that move it by `step` days. */
export function DateStepper({
  label,
  value,
  step = 1,
  onChange,
}: {
  label: string
  value: string
  step?: number
  onChange: (value: string) => void
}) {
  const [draft, setDraft] = useState(value)
  const timer = useRef<number>()
  useEffect(() => {
    setDraft(value)
    return () => window.clearTimeout(timer.current)
  }, [value])
  const commit = (next: string) => {
    window.clearTimeout(timer.current)
    if (next !== value) onChange(next)
  }
  const unit = step === 1 ? 'day' : step === 7 ? 'week' : `${step} days`
  const move = (direction: number, title: string, Icon: typeof ChevronLeft) => (
    <button
      type="button"
      aria-label={`${title} (${label.toLowerCase()})`}
      title={title}
      className={`${toolbarButtonClass} h-10 !px-2.5`}
      onClick={() => commit(addIsoDays(draft, direction * step))}
    >
      <Icon className="h-4 w-4" aria-hidden="true" />
    </button>
  )
  return (
    <div className="flex items-center gap-1">
      {move(-1, `Previous ${unit}`, ChevronLeft)}
      <input
        aria-label={label}
        title={label}
        type="date"
        className={`${toolbarFieldClass} w-40`}
        value={draft}
        onChange={event => {
          const next = event.target.value
          setDraft(next)
          window.clearTimeout(timer.current)
          // Typing a date passes through part-typed ones, so wait for a pause.
          // An empty value may be a part-cleared date: that waits for leaving the field.
          if (next >= '1900') timer.current = window.setTimeout(() => commit(next), 600)
        }}
        onBlur={() => commit(draft)}
        onKeyDown={event => event.key === 'Enter' && commit(draft)}
      />
      {move(1, `Next ${unit}`, ChevronRight)}
    </div>
  )
}

function LookupSelect({
  label,
  source,
  value,
  required,
  onChange,
}: {
  label: string
  source: string
  value: string
  required?: boolean
  onChange: (value: string, replace?: boolean) => void
}) {
  const [options, setOptions] = useState<ModelOption[] | null>(null)
  useEffect(() => {
    let active = true
    fetchLookupOptions(source, { limit: 200 })
      .then(result => {
        if (!active) return
        setOptions(result.options)
        // A required filter with nothing chosen starts on the first option.
        if (required && !value && result.options.length) onChange(result.options[0].value, true)
      })
      .catch(() => active && setOptions([]))
    return () => {
      active = false
    }
  }, [source])
  return (
    <ToolbarSelect
      aria-label={label}
      title={label}
      value={value}
      onChange={event => onChange(event.target.value)}
      disabled={options === null}
    >
      {!required && <option value="">Any {label.toLowerCase()}</option>}
      {required && !value && <option value="">Choose {label.toLowerCase()}…</option>}
      {(options || []).map(option => (
        <option key={option.value} value={option.value}>
          {option.label}
        </option>
      ))}
    </ToolbarSelect>
  )
}

/**
 * Filter controls for page parameters that have a label, styled like the
 * table toolbar: a switch for two or three options, a select for more options
 * or a lookup_source, a date picker for date parameters, otherwise text. The
 * label is the control's tooltip and accessible name rather than a heading.
 * A change rewrites the page URL, which reloads the page's data.
 */
export default function PageParameterBar({
  pageName,
  parameters,
  urlParams,
  beforeChange,
  onChange,
}: {
  pageName: string
  parameters: Record<string, FilterParameter> | undefined
  urlParams: URLSearchParams
  beforeChange?: () => Promise<boolean>
  /** For pages shown inside another page, whose parameters are not in the address. */
  onChange?: (params: URLSearchParams) => void
}) {
  // Bumped when the user keeps their unsaved edits, to show the unchanged filter again.
  const [declined, setDeclined] = useState(0)
  const filters = filterParameters(parameters)
  if (!filters.length) return null

  const change = async (name: string, value: string, replace = false) => {
    if (!replace && beforeChange && !(await beforeChange())) return setDeclined(count => count + 1)
    const params = new URLSearchParams(urlParams)
    params.set(name, value)
    // Other rows start at the first page of a table.
    if (!parameters?.page) params.delete('page')
    if (onChange) onChange(params)
    else changePageParameters(pageName, params, replace)
  }

  return (
    <div key={declined} className="flex flex-wrap items-center gap-2">
      {filters.map(([name, spec]) => {
        const label = spec.label as string
        const value = parameterValue(name, spec, urlParams)
        if (spec.options && spec.options.length <= 3) {
          return (
            <SegmentedControl
              key={name}
              label={label}
              value={value}
              options={spec.options.map(option => ({ value: String(option.value), label: option.label }))}
              onChange={next => change(name, next)}
            />
          )
        }
        if (spec.options) {
          return (
            <ToolbarSelect
              key={name}
              aria-label={label}
              title={label}
              value={value}
              onChange={event => change(name, event.target.value)}
            >
              {spec.options.map(option => (
                <option key={String(option.value)} value={String(option.value)}>
                  {option.label}
                </option>
              ))}
            </ToolbarSelect>
          )
        }
        if (spec.lookup_source) {
          return (
            <LookupSelect
              key={name}
              label={label}
              source={spec.lookup_source}
              value={value}
              required={spec.required}
              onChange={(next, replace) => change(name, next, replace)}
            />
          )
        }
        if (spec.type === 'date') {
          return <DateStepper key={name} label={label} value={value} onChange={next => change(name, next)} />
        }
        return (
          <input
            key={`${name}:${value}`}
            aria-label={label}
            title={label}
            placeholder={label}
            type="text"
            className={`${toolbarFieldClass} w-48`}
            defaultValue={value}
            onBlur={event => event.target.value !== value && change(name, event.target.value)}
            onKeyDown={event => event.key === 'Enter' && (event.target as HTMLInputElement).blur()}
          />
        )
      })}
    </div>
  )
}
