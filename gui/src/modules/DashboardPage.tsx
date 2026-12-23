import { spans, type CardSize } from '../components/DashboardResize'
export { spans }
import React, { useEffect, useState } from 'react'
import { ArrowUpRight, RefreshCw, LayoutDashboard, AlertCircle, Pencil } from 'lucide-react'
import { getPageConfig, type PageConfig } from '../lib/api'
import LayoutDesigner, { type LayoutEditing } from '../components/LayoutDesigner'
import { http } from '../lib/http'
import PageParameterBar, { parameterValue } from '../components/PageParameterBar'

export const kinds = {
  kpi: 'KPI',
  progress: 'Progress',
  bar: 'Bar chart',
  line: 'Line chart',
  donut: 'Doughnut',
  table: 'Table',
}
export const colors = ['#4f46e5', '#0d9488', '#0284c7', '#db2777', '#d97706', '#7c3aed', '#475569']
export type Tile = { page: string; width: number; height: number }
type Widget = {
  kind: keyof typeof kinds
  sql: string
  value?: string
  label?: string
  target?: string
  color?: string
  prefix?: string
  suffix?: string
  warning?: number
  critical?: number
  low?: boolean
  link?: string
  linkParam?: string
  linkField?: string
  refresh?: number
}
type Row = Record<string, unknown>
type Result = { title: string; widget: Widget; columns: string[]; rows: Row[]; truncated: boolean }
type Data = { widgets: Record<string, Result | { error: string }> }
const number = new Intl.NumberFormat('en-GB', { maximumFractionDigits: 2 })
const describe = (v: unknown) =>
  v == null ? '—' : typeof v === 'object' ? JSON.stringify(v) : typeof v === 'number' ? number.format(v) : String(v)
function destination(w: Widget, params: URLSearchParams, row?: Row) {
  if (!w.link) return undefined
  const query = new URLSearchParams(params)
  if (w.linkParam && w.linkField) {
    if (row?.[w.linkField] == null) return undefined
    query.set(w.linkParam, String(row[w.linkField]))
  }
  return '#/pages/' + encodeURIComponent(w.link) + (query.size ? '?' + query.toString() : '')
}

function Chart({ data, params }: { data: Result; params: URLSearchParams }) {
  const { widget: w, rows, columns } = data
  if (!rows.length) return <p className="m-auto text-sm text-slate-500">No matching records</p>
  const link = (r: Row) => destination(w, params, r)
  if (w.kind === 'table')
    return (
      <div className="overflow-auto">
        <table className="w-full text-left text-sm tabular-nums">
          <thead className="sticky top-0 bg-slate-50 text-xs text-slate-500">
            <tr>
              {columns.map(c => (
                <th key={c} className="p-2 whitespace-nowrap font-medium first-letter:uppercase">
                  {c.replace(/_/g, ' ')}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i} className="border-b border-slate-100">
                {columns.map((c, j) => (
                  <td key={c} className="p-2 whitespace-nowrap">
                    {!j && link(r) ? (
                      <a className="text-indigo-700 hover:underline" href={link(r)}>
                        {describe(r[c])}
                      </a>
                    ) : (
                      describe(r[c])
                    )}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    )
  const field = w.value || 'value'
  const values = rows.map(row => (row[field] == null || row[field] === '' ? NaN : Number(row[field])))
  const label = (i: number) => describe(rows[i][w.label || 'label'])
  const format = (n: number) => (w.prefix || '') + number.format(n) + (w.suffix || '')
  const color = w.color || colors[0]
  const crossed = (n: number, bound?: number) => bound != null && (w.low ? n <= bound : n >= bound)
  const tone = (n: number) => (crossed(n, w.critical) ? '#dc2626' : crossed(n, w.warning) ? '#d97706' : color)
  const v = values[0]
  const error = (
    <p role="alert" className="m-auto text-sm text-amber-800">
      Check the widget’s column names and numeric values.
    </p>
  )
  if (!Number.isFinite(v)) return error
  if (w.kind === 'kpi' || w.kind === 'progress') {
    const target = Number(rows[0][w.target || 'target'])
    if (w.kind === 'progress' && !(target > 0 && Number.isFinite(target))) return error
    const pct = (v * 100) / target
    return (
      <div className="my-auto py-2">
        <a
          href={link(rows[0])}
          className="text-3xl font-semibold tabular-nums tracking-tight break-words"
          style={{ color: tone(v) }}
        >
          {format(v)}
        </a>
        {w.kind === 'progress' && (
          <>
            <span className="text-slate-500 text-sm"> / {format(target)}</span>
            <div className="rounded-full h-2 bg-slate-100 overflow-hidden mt-4">
              <div
                className="h-full rounded-full"
                style={{ width: Math.min(100, Math.max(0, pct)) + '%', background: tone(v) }}
              />
            </div>
            <p className="mt-2 text-xs text-slate-600">{number.format(pct)}% complete</p>
          </>
        )}
      </div>
    )
  }
  if (!columns.includes(w.label || 'label') || values.some(n => !Number.isFinite(n))) return error
  const min = Math.min(...values, 0),
    max = Math.max(...values, 0),
    range = max - min || 1
  const palette = [color, ...colors.filter(c => c !== color)]
  if (w.kind === 'line') {
    const points = values.map((n, i) => [
      values.length === 1 ? 150 : 6 + (i * 288) / (values.length - 1),
      6 + (78 * (max - n)) / range,
    ])
    return (
      <div className="my-auto">
        <div className="flex justify-between text-xs text-slate-500">
          <span>
            Range {format(Math.min(...values))} – {format(Math.max(...values))}
          </span>
          <strong style={{ color }}>Latest {format(values[values.length - 1])}</strong>
        </div>
        <svg
          viewBox="0 0 300 90"
          className="w-full max-h-40"
          role="img"
          aria-label={values.map((n, i) => label(i) + ' ' + format(n)).join(', ')}
        >
          {[6, 45, 84].map(y => (
            <path key={y} d={'M6 ' + y + 'H294'} stroke="#e2e8f0" />
          ))}
          <polyline
            points={points.map(p => p.join(',')).join(' ')}
            fill="none"
            stroke={color}
            strokeWidth="2"
            strokeLinejoin="round"
          />
          {points.map(([x, y], i) => (
            <a href={link(rows[i])} key={i}>
              <circle cx={x} cy={y} r={points.length > 36 ? 1.5 : 3} fill={tone(values[i])}>
                <title>
                  {label(i)} · {format(values[i])}
                </title>
              </circle>
            </a>
          ))}
        </svg>
        <div className="flex justify-between text-xs text-slate-500">
          <span>{label(0)}</span>
          <span>{label(rows.length - 1)}</span>
        </div>
      </div>
    )
  }
  const donut = w.kind === 'donut'
  const total = values.reduce((a, b) => a + b, 0)
  if (donut && min < 0) return error
  let start = 0
  const slices = values.map((n, i) => {
    const from = start
    start += (100 * n) / (total || 1)
    return palette[i % palette.length] + ' ' + from + '% ' + start + '%'
  })
  return (
    <div className="flex flex-wrap my-auto items-center gap-4">
      {donut && (
        <div
          className="shrink-0 mx-auto grid place-items-center w-28 h-28 rounded-full"
          style={{ background: total ? 'conic-gradient(' + slices.join(',') + ')' : '#e2e8f0' }}
        >
          <span className="grid place-items-center w-20 h-20 bg-white rounded-full font-semibold text-sm">
            {number.format(total)}
          </span>
        </div>
      )}
      <div className="flex-1 min-w-[8rem] space-y-3">
        {values.map((n, i) => (
          <a key={i} href={link(rows[i])} className="block text-sm">
            <div className="flex items-center gap-2">
              {donut && <i className="rounded-full w-2 h-2" style={{ background: palette[i % palette.length] }} />}
              <span className="truncate" title={label(i)}>
                {label(i)}
              </span>
              <strong className="ml-auto tabular-nums">{format(n)}</strong>
            </div>
            {!donut && (
              <div className="relative mt-1 h-2 rounded-full bg-slate-100">
                <div
                  className="absolute h-full rounded-full"
                  style={{
                    background: tone(n),
                    left: (100 * (Math.min(n, 0) - min)) / range + '%',
                    width: (100 * Math.abs(n)) / range + '%',
                  }}
                />
              </div>
            )}
          </a>
        ))}
      </div>
    </div>
  )
}

const tileClass = (tile: CardSize) =>
  spans[tile.width || 6] + ' ' + (tile.height === 3 ? 'row-span-3' : tile.height === 2 ? 'row-span-2' : '')
const WidgetEditor = React.lazy(() => import('./editor/ReportEditorPopover'))
type Props = {
  layoutEditing?: LayoutEditing
  showHeader?: boolean
  onBusyChange?: (busy: boolean) => void
  designMode?: boolean
  pageConfig: PageConfig
  urlParams: URLSearchParams
  onParamsChange?: (params: URLSearchParams) => void
  refreshToken?: number
  preview?: boolean
}
export default function DashboardPage({
  layoutEditing,
  showHeader = true,
  onBusyChange,
  designMode,
  pageConfig,
  urlParams,
  onParamsChange,
  refreshToken,
  preview,
}: Props) {
  const { config, page } = pageConfig
  const standalone = page.type.toLowerCase() === 'widget'
  const tiles: Tile[] = standalone ? [{ page: page.name, width: 12, height: 2 }] : config.dashboard?.widgets || []
  const canRearrange = designMode && layoutEditing && !standalone && !preview && tiles.length > 1
  const interval = preview ? 0 : Number((standalone ? config.widget : config.dashboard)?.refresh || 0)
  const defs = config.parameters || {}
  const defaults = Object.fromEntries(
    Object.keys(defs).map(k => [k, defs[k] ? parameterValue(k, defs[k], urlParams) : ''])
  )
  // Parameters with a label are filters that apply at once; the rest keep the form with Apply.
  const unlabelled = Object.keys(defs).filter(k => !defs[k]?.label)
  const initial = JSON.stringify(defaults)
  const [draft, setDraft] = useState(defaults)
  const [query, setQuery] = useState(new URLSearchParams(defaults).toString())
  const [reload, setReload] = useState(0)
  const [data, setData] = useState<Data>()
  const [error, setError] = useState('')
  const [editing, setEditing] = useState<PageConfig>()
  const [editError, setEditError] = useState('')
  useEffect(() => {
    if (!designMode) setEditing(undefined)
  }, [designMode])
  async function editWidget(name: string) {
    setEditError('')
    try {
      const widget = await getPageConfig(name)
      if (widget.page.type.toLowerCase() !== 'widget') throw new Error()
      setEditing(widget)
    } catch {
      setEditError('Unable to open this widget. Check the page and its permissions.')
    }
  }
  function editButton(name: string) {
    if (!designMode || standalone) return null
    return (
      <button
        type="button"
        className="ml-auto shrink-0 rounded-md p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800"
        aria-label={'Configure widget ' + name}
        title="Edit shared widget on all dashboards"
        onClick={() => editWidget(name)}
      >
        <Pencil size={14} />
      </button>
    )
  }
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (!busy || !onBusyChange) return
    onBusyChange(true)
    return () => onBusyChange(false)
  }, [busy, onBusyChange])
  const [updated, setUpdated] = useState('')
  useEffect(() => {
    const next = JSON.parse(initial)
    setDraft(next)
    setQuery(new URLSearchParams(next).toString())
  }, [initial])
  const url = '/gui/page/' + encodeURIComponent(page.name) + '/widgets?' + query
  const body = preview ? JSON.stringify(config) : ''
  const populated = tiles.length > 0
  useEffect(() => {
    setData(undefined)
    setUpdated('')
    setError('')
    if (!populated) {
      setBusy(false)
      return
    }
    const controller = new AbortController()
    const { signal } = controller
    let running = false
    async function load() {
      if (running || signal.aborted) return
      running = true
      setBusy(true)
      try {
        const res = await (body ? http.post<Data>(url, JSON.parse(body), { signal }) : http.get<Data>(url, { signal }))
        if (!signal.aborted) {
          setData(res)
          setError('')
          setUpdated(new Date().toLocaleTimeString('en-GB'))
        }
      } catch (e) {
        if (!signal.aborted) {
          setData(undefined)
          setError(e instanceof Error ? e.message : 'Unable to load dashboard')
        }
      } finally {
        running = false
        if (!signal.aborted) setBusy(false)
      }
    }
    void load()
    const tick = () => {
      if (!document.hidden) void load()
    }
    if (interval >= 15) document.addEventListener('visibilitychange', tick)
    const timer = interval >= 15 ? window.setInterval(tick, interval * 1000) : undefined
    return () => {
      controller.abort()
      clearInterval(timer)
      document.removeEventListener('visibilitychange', tick)
    }
  }, [url, body, interval, reload, refreshToken, populated, pageConfig.version?.id])
  const sample = preview && standalone ? data?.widgets[page.name] : undefined
  const params = new URLSearchParams(query)
  return (
    <div className="space-y-4 p-4 text-slate-800" aria-busy={busy}>
      {designMode && editing && (
        <React.Suspense fallback={<p>Loading widget editor…</p>}>
          <WidgetEditor
            initialConfig={editing}
            onClose={() => setEditing(undefined)}
            onDeployed={() => {
              setEditing(undefined)
              setReload(n => n + 1)
            }}
          />
        </React.Suspense>
      )}
      {editError && (
        <p role="alert" className="text-red-700">
          {editError}
        </p>
      )}
      {showHeader && (
        <div className="flex gap-3 items-center flex-wrap">
          <h2 className="font-semibold text-lg">{config.header?.title || page.alias}</h2>
          {populated && (
            <>
              <span className="ml-auto text-xs text-slate-500" aria-live="polite">
                {busy ? 'Updating…' : updated ? 'Updated ' + updated : ''}
                {interval >= 15 ? ' · Every ' + interval + 's' : ''}
              </span>
              <button
                className="flex gap-2 items-center border rounded-lg px-3 py-1.5 bg-white text-sm"
                onClick={() => setReload(n => n + 1)}
                disabled={busy}
              >
                <RefreshCw className={busy ? 'animate-spin' : ''} size={14} />
                Refresh
              </button>
            </>
          )}
        </div>
      )}
      <PageParameterBar
        pageName={page.name}
        parameters={defs}
        urlParams={params}
        onChange={next => {
          if (onParamsChange) {
            const merged = new URLSearchParams(urlParams)
            next.forEach((value, key) => merged.set(key, value))
            return onParamsChange(merged)
          }
          // The page editor's preview has no address of its own.
          setDraft(Object.fromEntries(next))
          setQuery(next.toString())
        }}
      />
      {unlabelled.length > 0 && (
        <form
          className="flex items-end flex-wrap gap-3 text-sm"
          onSubmit={e => {
            e.preventDefault()
            setQuery(new URLSearchParams(draft).toString())
          }}
        >
          {unlabelled.map(k => (
            <label key={k} className="text-xs text-slate-600">
              {defs[k]?.description || k}
              <input
                className="block rounded-md border mt-1 px-2 py-1.5 text-sm"
                type={defs[k]?.type === 'date' ? 'date' : 'text'}
                value={draft[k] ?? ''}
                onChange={e => setDraft({ ...draft, [k]: e.target.value })}
              />
            </label>
          ))}
          <button className="rounded-md px-3 py-1.5 bg-indigo-600 text-white">Apply</button>
          <button
            type="button"
            className="py-1.5"
            onClick={() => {
              setDraft(defaults)
              setQuery(new URLSearchParams(defaults).toString())
            }}
          >
            Reset
          </button>
        </form>
      )}
      {error && (
        <p role="alert" className="text-red-700">
          {error}
        </p>
      )}
      {!populated && (
        <div className="border border-dashed rounded-xl p-10 text-center text-slate-500">
          <LayoutDashboard className="mx-auto mb-3" />
          Open Configure Page and add widget pages under Layout.
        </div>
      )}
      <LayoutDesigner
        page={pageConfig}
        editing={designMode && !standalone && !preview ? layoutEditing : undefined}
        label={i => {
          const result = data?.widgets[tiles[i].page]
          return result && 'title' in result ? result.title : tiles[i].page
        }}
        placement={(i, size) => tileClass(size || tiles[i])}
      >
        <div
          className={
            'grid grid-cols-1 lg:grid-cols-12 gap-4 ' + (standalone ? 'auto-rows-[180px]' : 'auto-rows-[152px]')
          }
        >
          {tiles.map((tile, i) => {
            const result = data?.widgets[tile.page]
            if (!result || 'error' in result)
              return (
                <div
                  key={i}
                  className={
                    tileClass(tile) +
                    ' h-full bg-slate-50 rounded-xl border grid place-items-center text-sm text-slate-500'
                  }
                >
                  {result ? (
                    <span role="alert">
                      <AlertCircle size={16} className="inline mr-2" />
                      {result.error} {editButton(tile.page)}
                    </span>
                  ) : error ? (
                    'Unavailable'
                  ) : (
                    'Loading…'
                  )}
                </div>
              )
            const href = destination(result.widget, params)
            return (
              <section
                data-widget-tile
                key={i}
                className={tileClass(tile) + ' h-full flex flex-col min-w-0 bg-white rounded-xl border shadow-sm p-4'}
              >
                <h3 className="flex items-center text-sm font-semibold mb-2 gap-2 text-slate-700">
                  {canRearrange ? (
                    <span
                      data-drag-title
                      className="flex-1 touch-none cursor-grab select-none pl-5 active:cursor-grabbing"
                      title="Drag to move card"
                    >
                      {result.title}
                    </span>
                  ) : standalone ? (
                    'Result'
                  ) : (
                    result.title
                  )}
                  {editButton(tile.page)}
                  {href && (
                    <a
                      className={designMode && !standalone ? 'text-indigo-600' : 'ml-auto text-indigo-600'}
                      href={href}
                      aria-label={'Open ' + result.title}
                    >
                      <ArrowUpRight size={17} />
                    </a>
                  )}
                </h3>
                <div className="flex flex-col flex-1 overflow-auto">
                  <Chart data={result} params={params} />
                </div>
                {result.truncated && <span className="text-xs text-amber-700">First 100 rows only</span>}
              </section>
            )
          })}
        </div>
      </LayoutDesigner>
      {sample && !('error' in sample) && (
        <details open className="rounded-lg bg-white border p-3">
          <summary className="text-sm cursor-pointer font-semibold">Query preview · first 10 rows</summary>
          <p className="text-xs text-slate-500 my-2">Columns · {sample.columns.join(', ')}</p>
          <Chart
            params={params}
            data={{ ...sample, widget: { kind: 'table', sql: '' }, rows: sample.rows.slice(0, 10) }}
          />
        </details>
      )}
    </div>
  )
}
