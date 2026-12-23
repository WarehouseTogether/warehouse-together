import React, { useEffect, useMemo, useRef, useState } from 'react'
import { fetchLookupOptions, getMatrixData, saveMatrixCells, type MatrixCell, type PageConfig } from '../lib/api'
import { openLink, type LinkConfig } from '../lib/linkBuilder'
import { HttpError } from '../lib/http'
import { confirmLeave, useUnsavedChanges } from '../lib/unsavedChanges'
import { usePageSystem } from '../providers/PageSystemContext'
import { ErrorDisplay } from '../components/core/ErrorDisplay'
import { DelayedLoading } from '../components/core/DelayedLoading'
import PageParameterBar, { shownParameters } from '../components/PageParameterBar'
import { toolbarPrimaryStyle } from '../components/core/ToolbarControls'
import TableToolbar from './TableToolbar'

type CellValue = number | string | null
type Option = { value: string | number; label: string }
type CellSettings =
  | { type: 'number'; min?: number; max?: number; step?: number }
  | { type: 'select'; options: Option[]; lookup_source?: string }
type MatrixSettings = {
  buttons?: Record<string, { title: string; link: LinkConfig }>
  row_heading?: string
  cell?: CellSettings
  show_totals?: boolean
}
type Row = { key: string; title: string; parent: string | null; editable: boolean }

// Select cells are shaded by option position, lightest first.
const LEVEL_STYLES = [
  'bg-white text-slate-400',
  'bg-indigo-50',
  'bg-indigo-100',
  'bg-indigo-200',
  'bg-indigo-300 font-semibold',
]
const cellId = (row: string, col: string) => `${row}\u0000${col}`

function toNumber(value: CellValue) {
  const number = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(number) ? number : 0
}

/** Parses typed or pasted numbers: "1,200", " 35 ", "4.5". "1,5" is refused, as it could be 1.5 or 15. */
function parseNumber(text: string) {
  const cleaned = text.trim()
  if (cleaned === '') return null
  if (!/^[+-]?(\d+|\d{1,3}([,\s]\d{3})+)?(\.\d*)?$/.test(cleaned) || !/\d/.test(cleaned)) return undefined
  return Number(cleaned.replace(/[\s,]/g, ''))
}

export default function MatrixPage({
  pageName,
  urlParams: addressParams,
  pageConfig,
}: {
  pageName: string
  urlParams: URLSearchParams
  pageConfig: PageConfig
}) {
  const config = (pageConfig?.config as any) || {}
  const urlParams = shownParameters(config.parameters, addressParams)
  const settings: MatrixSettings = config.matrix || {}
  const cellSettings: CellSettings = settings.cell || { type: 'number' }
  const isNumber = cellSettings.type === 'number'
  const [lookupOptions, setLookupOptions] = useState<Option[]>([])
  const lookupSource = cellSettings.type === 'select' ? cellSettings.lookup_source : undefined
  const options = cellSettings.type === 'select' ? [...(cellSettings.options || []), ...lookupOptions] : []
  const decimals = isNumber && cellSettings.step && !Number.isInteger(cellSettings.step) ? 2 : 0
  const { openOverlay, closeAllOverlays, refreshData, showFlash, refreshToken, dataRefreshToken } = usePageSystem()

  const [cells, setCells] = useState<MatrixCell[] | null>(null)
  const [truncated, setTruncated] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [edits, setEdits] = useState<Record<string, CellValue>>({})
  // text stays null until the user types, so focusing a cell never writes it back.
  const [editing, setEditingState] = useState<{ id: string; text: string | null } | null>(null)
  const editingRef = useRef(editing)
  const setEditing = (next: { id: string; text: string | null } | null) => {
    editingRef.current = next
    setEditingState(next)
  }
  const [saving, setSaving] = useState(false)
  const [reloadKey, setReloadKey] = useState(0)
  const tableRef = useRef<HTMLTableElement>(null)

  useEffect(() => {
    let active = true
    setError(null)
    Promise.all([
      getMatrixData(pageName, urlParams),
      lookupSource ? fetchLookupOptions(lookupSource, { limit: 1000 }) : null,
    ])
      .then(([result, lookup]) => {
        if (!active) return
        setLookupOptions(lookup?.options || [])
        setCells(result.cells)
        setTruncated(result.truncated)
        setEdits({})
        setEditing(null)
      })
      .catch(
        err => active && setError(err instanceof HttpError ? (err.data as any)?.error || err.message : String(err))
      )
    return () => {
      active = false
    }
  }, [pageName, urlParams.toString(), reloadKey, refreshToken, dataRefreshToken, lookupSource])

  // Rows and columns in the order they first occur; base values by cell.
  const { rows, cols, base, children } = useMemo(() => {
    const rowMap = new Map<string, Row>()
    const colMap = new Map<string, string>()
    const values: Record<string, CellValue> = {}
    ;(cells || []).forEach(cell => {
      const row = String(cell.row_key)
      const col = String(cell.col_key)
      if (!rowMap.has(row)) {
        rowMap.set(row, {
          key: row,
          title: String(cell.row_title ?? row),
          parent:
            cell.parent_key === null || cell.parent_key === undefined || cell.parent_key === ''
              ? null
              : String(cell.parent_key),
          editable: cell.editable !== false,
        })
      }
      if (!colMap.has(col)) colMap.set(col, String(cell.col_title ?? col))
      values[cellId(row, col)] = cell.value
    })
    const kids = new Map<string, string[]>()
    rowMap.forEach(row => {
      if (row.parent && rowMap.has(row.parent)) kids.set(row.parent, [...(kids.get(row.parent) || []), row.key])
    })
    return {
      rows: Array.from(rowMap.values()),
      cols: Array.from(colMap.entries()).map(([key, title]) => ({ key, title })),
      base: values,
      children: kids,
    }
  }, [cells])

  const depth = (row: Row) => {
    let level = 0
    let parent = row.parent
    const byKey = new Map(rows.map(entry => [entry.key, entry]))
    while (parent && byKey.has(parent) && level < 5) {
      level += 1
      parent = byKey.get(parent)!.parent
    }
    return level
  }

  const valueOf = (row: string, col: string, current = edits): number | CellValue => {
    const kids = children.get(row)
    if (kids) return kids.reduce((sum, kid) => sum + toNumber(valueOf(kid, col, current)), 0)
    const id = cellId(row, col)
    return id in current ? current[id] : base[id]
  }

  /** Spreads a typed total over the children in proportion to their current values. */
  const spread = (row: string, col: string, total: number, next: Record<string, CellValue>) => {
    const kids = children.get(row) || []
    const current = kids.map(kid => toNumber(valueOf(kid, col, next)))
    const sum = current.reduce((a, b) => a + b, 0)
    const factor = 10 ** decimals
    let remaining = total
    kids.forEach((kid, index) => {
      const share =
        index === kids.length - 1
          ? remaining
          : Math.round((sum ? (current[index] * total) / sum : total / kids.length) * factor) / factor
      remaining = Math.round((remaining - share) * factor) / factor
      if (children.has(kid)) spread(kid, col, share, next)
      else next[cellId(kid, col)] = share
    })
  }

  const setCell = (row: string, col: string, value: CellValue) => {
    setEdits(current => {
      const next = { ...current }
      if (children.has(row)) spread(row, col, toNumber(value), next)
      else next[cellId(row, col)] = value
      // Cells set back to their saved value are no longer changes.
      Object.keys(next).forEach(id => String(next[id] ?? '') === String(base[id] ?? '') && delete next[id])
      return next
    })
  }

  const changes = Object.keys(edits).map(id => {
    const [row_key, col_key] = id.split('\u0000')
    return { row_key, col_key, value: edits[id] }
  })

  const checkNumber = (number: number) => {
    if (cellSettings.type !== 'number') return null
    if (Number(number.toFixed(decimals)) !== number)
      return decimals ? `Enter at most ${decimals} decimal places` : 'Enter whole numbers only'
    if (cellSettings.min !== undefined && number < cellSettings.min)
      return `Values must be at least ${cellSettings.min}`
    if (cellSettings.max !== undefined && number > cellSettings.max) return `Values must be at most ${cellSettings.max}`
    return null
  }

  const commitText = (row: string, col: string, text: string) => {
    const number = parseNumber(text)
    if (number === undefined) return showFlash(`"${text}" is not a number`, 'error')
    if (number === null) return
    const problem = checkNumber(number)
    if (problem) return showFlash(problem, 'error')
    setCell(row, col, number)
  }

  const focusCell = (rowIndex: number, colIndex: number) => {
    const target = tableRef.current?.querySelector<HTMLElement>(`[data-cell="${rowIndex}:${colIndex}"]`)
    target?.focus()
  }

  /** Paste from a spreadsheet: tab-separated columns, one line per row, from the focused cell. */
  const paste = (event: React.ClipboardEvent, rowIndex: number, colIndex: number) => {
    const text = event.clipboardData.getData('text')
    if (!/[\t\n]/.test(text.trim())) return
    event.preventDefault()
    const lines = text.replace(/\r/g, '').replace(/\n$/, '').split('\n')
    const editable = rows.filter(row => row.editable)
    const start = editable.findIndex(row => row.key === rows[rowIndex].key)
    let skipped = 0
    setEditing(null)
    setEdits(current => {
      const next = { ...current }
      lines.forEach((line, lineIndex) => {
        const row = editable[start + lineIndex]
        line.split('\t').forEach((raw, offset) => {
          const col = cols[colIndex + offset]
          if (!row || !col) return void (skipped += 1)
          let value: CellValue
          if (isNumber) {
            const number = parseNumber(raw)
            if (number === undefined || number === null || checkNumber(number)) return void (skipped += 1)
            value = number
          } else {
            const option = options.find(o => String(o.value) === raw.trim() || o.label === raw.trim())
            if (!option) return void (skipped += 1)
            value = option.value
          }
          if (children.has(row.key)) spread(row.key, col.key, toNumber(value), next)
          else next[cellId(row.key, col.key)] = value
        })
      })
      Object.keys(next).forEach(id => String(next[id] ?? '') === String(base[id] ?? '') && delete next[id])
      return next
    })
    if (skipped) showFlash(`${skipped} pasted value${skipped === 1 ? ' was' : 's were'} skipped`, 'error')
  }

  const save = async () => {
    setSaving(true)
    try {
      const result = await saveMatrixCells(pageName, changes, urlParams)
      showFlash(result.message)
      refreshData()
      setReloadKey(key => key + 1)
    } catch (err: any) {
      showFlash(err instanceof HttpError ? (err.data as any)?.error || err.message : 'Save failed', 'error')
    } finally {
      setSaving(false)
    }
  }

  const discard = () => {
    setEdits({})
    setEditing(null)
  }
  useUnsavedChanges(
    changes.length ? `Discard ${changes.length} unsaved change${changes.length === 1 ? '' : 's'}?` : null,
    discard
  )

  const format = (value: CellValue) => {
    if (value === null || value === undefined || value === '') return ''
    if (!isNumber) return String(value)
    return toNumber(value).toLocaleString(undefined, { maximumFractionDigits: decimals })
  }

  if (error && !cells) return <ErrorDisplay title="Unable to load matrix" message={error} />

  // Select columns fit their longest option label (plus the dropdown arrow).
  const columnWidth = isNumber
    ? '5.5rem'
    : `${Math.max(5.5, Math.max(0, ...options.map(option => String(option.label).length)) * 0.5 + 2.5)}rem`
  const changeCount = `${changes.length} change${changes.length === 1 ? '' : 's'}`
  const busy = !changes.length || saving

  return (
    <div className="flex flex-col gap-3 p-4">
      <div className="relative overflow-visible rounded-2xl border bg-white shadow-sm">
        <TableToolbar
          actions={[
            ...Object.entries(settings.buttons || {}).map(([key, button]) => ({
              key,
              label: button.title,
              title: button.title,
              disabled: saving || changes.length > 0,
              style: {},
              onClick: () =>
                openLink({
                  link: button.link,
                  urlParams,
                  title: button.title,
                  setOverlay: openOverlay,
                  closeAllOverlays,
                }),
            })),
            {
              key: 'discard',
              label: 'Discard',
              title: changes.length ? `Discard ${changeCount}` : 'No changes',
              disabled: busy,
              style: {},
              onClick: discard,
            },
            {
              key: 'save',
              label: saving ? 'Saving…' : changes.length ? `Save ${changeCount}` : 'Save',
              title: changes.length ? `Save ${changeCount}` : 'No changes',
              disabled: busy,
              style: toolbarPrimaryStyle,
              onClick: save,
            },
          ]}
        >
          <PageParameterBar
            pageName={pageName}
            parameters={config.parameters}
            urlParams={addressParams}
            beforeChange={confirmLeave}
          />
        </TableToolbar>

        {error && <div className="border-b px-4 py-2 text-sm text-red-700">{error}</div>}
        {truncated && (
          <div className="border-b px-4 py-2 text-sm text-amber-800">
            Only the first 20,000 cells are shown. Narrow the filters.
          </div>
        )}

        {!cells ? (
          <DelayedLoading>
            <div className="p-6 text-sm text-slate-600">Loading…</div>
          </DelayedLoading>
        ) : rows.length === 0 ? (
          <div className="p-6 text-sm text-slate-600">Nothing to show for these filters.</div>
        ) : (
          <div className="overflow-auto rounded-b-2xl max-h-[calc(100vh-12rem)]">
            <table ref={tableRef} className="border-separate border-spacing-0 text-sm w-full">
              <thead>
                <tr>
                  <th
                    scope="col"
                    className="sticky top-0 left-0 z-30 min-w-[13rem] border-b border-r border-slate-200 bg-slate-50 px-4 py-2 text-left text-xs font-semibold text-slate-600"
                  >
                    {settings.row_heading || ''}
                  </th>
                  {cols.map(col => (
                    <th
                      key={col.key}
                      scope="col"
                      style={{ minWidth: columnWidth }}
                      className={`sticky top-0 z-20 border-b border-r border-slate-100 bg-slate-50 px-2.5 py-2 text-xs font-semibold text-slate-600 whitespace-nowrap ${
                        isNumber ? 'text-right' : 'text-center'
                      }`}
                    >
                      {col.title}
                    </th>
                  ))}
                  {settings.show_totals && isNumber && (
                    <th
                      scope="col"
                      className="sticky top-0 z-20 min-w-[6rem] border-b border-slate-200 bg-slate-100 px-2.5 py-2 text-right text-xs font-semibold text-slate-700"
                    >
                      Total
                    </th>
                  )}
                </tr>
              </thead>
              <tbody>
                {rows.map((row, rowIndex) => {
                  const parent = children.has(row.key)
                  const rowTone = parent
                    ? 'bg-indigo-50 font-bold'
                    : row.editable
                      ? 'bg-white'
                      : 'bg-slate-50 text-slate-500 italic'
                  const total = cols.reduce((sum, col) => sum + toNumber(valueOf(row.key, col.key)), 0)
                  return (
                    <tr key={row.key}>
                      <th
                        scope="row"
                        className={`sticky left-0 z-10 border-b border-r border-slate-200 px-4 py-0 h-9 text-left font-medium whitespace-nowrap ${rowTone}`}
                      >
                        <span style={{ paddingLeft: depth(row) * 18 }}>{row.title}</span>
                      </th>
                      {cols.map((col, colIndex) => {
                        const id = cellId(row.key, col.key)
                        const value = valueOf(row.key, col.key)
                        const changed = !parent && id in edits
                        const label = `${row.title} ${col.title}`
                        const tdBase = 'border-b border-r border-slate-100 p-0 h-9'
                        if (!row.editable) {
                          return (
                            <td key={col.key} className={`${tdBase} ${rowTone}`}>
                              <div className={`px-2.5 tabular-nums ${isNumber ? 'text-right' : 'text-center'}`}>
                                {isNumber
                                  ? format(value)
                                  : (options.find(o => String(o.value) === String(value))?.label ?? format(value))}
                              </div>
                            </td>
                          )
                        }
                        if (!isNumber) {
                          const level = Math.max(
                            0,
                            options.findIndex(o => String(o.value) === String(value))
                          )
                          return (
                            <td
                              key={col.key}
                              className={`${tdBase} ${changed ? 'bg-amber-100' : LEVEL_STYLES[Math.min(level, LEVEL_STYLES.length - 1)]}`}
                            >
                              <select
                                aria-label={label}
                                data-cell={`${rowIndex}:${colIndex}`}
                                className="h-9 w-full cursor-pointer border-0 bg-transparent px-2 text-center focus:outline focus:outline-2 focus:-outline-offset-2 focus:outline-indigo-600"
                                value={String(value ?? '')}
                                onChange={event => {
                                  const option = options.find(o => String(o.value) === event.target.value)
                                  if (option) setCell(row.key, col.key, option.value)
                                }}
                                onPaste={event => paste(event, rowIndex, colIndex)}
                              >
                                {options.map(option => (
                                  <option key={String(option.value)} value={String(option.value)}>
                                    {option.label}
                                  </option>
                                ))}
                              </select>
                            </td>
                          )
                        }
                        const isEditing = editing?.id === id
                        return (
                          <td
                            key={col.key}
                            className={`${tdBase} ${parent ? 'bg-indigo-50 font-bold' : changed ? 'bg-amber-100' : 'bg-white'}`}
                          >
                            <input
                              aria-label={label}
                              data-cell={`${rowIndex}:${colIndex}`}
                              inputMode="decimal"
                              title={parent ? 'Total: type a new figure to spread it across the rows below' : undefined}
                              className="h-9 w-full border-0 bg-transparent px-2.5 text-right tabular-nums focus:bg-white focus:outline focus:outline-2 focus:-outline-offset-2 focus:outline-indigo-600"
                              value={
                                isEditing && editing.text !== null
                                  ? editing.text
                                  : isEditing
                                    ? value === null || value === undefined
                                      ? ''
                                      : String(Math.round(toNumber(value) * 100) / 100)
                                    : format(value)
                              }
                              onFocus={event => {
                                setEditing({ id, text: null })
                                const input = event.target
                                // select() on a cell that has since lost focus would pull focus back to it.
                                requestAnimationFrame(() => document.activeElement === input && input.select())
                              }}
                              onChange={event => setEditing({ id, text: event.target.value })}
                              onBlur={() => {
                                // Read the ref: Enter and Escape change it before this blur runs.
                                const current = editingRef.current
                                if (current?.id === id && current.text !== null)
                                  commitText(row.key, col.key, current.text)
                                if (editingRef.current?.id === id) setEditing(null)
                              }}
                              onKeyDown={event => {
                                const input = event.target as HTMLInputElement
                                if (event.key === 'Escape') {
                                  setEditing(null)
                                  input.blur()
                                } else if (
                                  event.key === 'Enter' ||
                                  event.key === 'ArrowDown' ||
                                  event.key === 'ArrowUp'
                                ) {
                                  event.preventDefault()
                                  // Commit first, then move once the new values have rendered.
                                  const current = editingRef.current
                                  if (current?.id === id && current.text !== null)
                                    commitText(row.key, col.key, current.text)
                                  setEditing(null)
                                  input.blur()
                                  const step = event.key === 'ArrowUp' ? -1 : 1
                                  requestAnimationFrame(() => focusCell(rowIndex + step, colIndex))
                                }
                              }}
                              onPaste={event => paste(event, rowIndex, colIndex)}
                            />
                          </td>
                        )
                      })}
                      {settings.show_totals && isNumber && (
                        <td
                          className={`border-b border-slate-200 px-2.5 text-right font-bold tabular-nums ${parent ? 'bg-indigo-100' : 'bg-slate-50'}`}
                        >
                          {format(total)}
                        </td>
                      )}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}
