import React, { useState, useEffect } from 'react'
import { ArrowDown, ArrowUp, Trash2, Plus, GripVertical } from 'lucide-react'
import { listFoldersWithPages, type PageConfig, type PageSummary } from '../../../lib/api'
import { colors, kinds, spans, type Tile } from '../../DashboardPage'
import SqlEditor from '../components/SqlEditor'

const input = 'block w-full mt-1 rounded-md border bg-white px-2 py-1.5 text-sm text-slate-800'
const caption = 'text-xs font-medium text-slate-600'
const heights = ['Compact', 'Standard', 'Tall']
export default function DashboardTab({
  working,
  update,
}: {
  working: PageConfig
  update: (fn: (c: any) => void) => void
}) {
  const [pages, setPages] = useState<PageSummary[]>([])
  const [error, setError] = useState('')
  const [choice, setChoice] = useState('')
  const [drag, setDrag] = useState<number>()
  const dashboard = working.page.type.toLowerCase() === 'dashboard'
  const section = dashboard ? 'dashboard' : 'widget'
  const cfg = working.config[section] || {}
  const change = (key: string, value: unknown) =>
    update(c => {
      c[section] = { ...c[section], [key]: value }
    })
  const tiles: Tile[] = cfg.widgets || []
  useEffect(() => {
    let active = true
    listFoldersWithPages()
      .then(({ folders }) => {
        if (active)
          setPages(
            folders
              .flatMap(f => f.pages)
              .filter(p => p.active)
              .sort((a, b) => a.alias.localeCompare(b.alias))
          )
      })
      .catch(() => {
        if (active) setError('Could not load page choices.')
      })
    return () => {
      active = false
    }
  }, [])
  const widgets = pages.filter(p => p.type.toLowerCase() === 'widget')
  const alias = (name: string) => widgets.find(p => p.name === name)?.alias || name
  function move(i: number, j: number) {
    const next = [...tiles]
    next.splice(j, 0, ...next.splice(i, 1))
    change('widgets', next)
  }
  function resize(i: number, patch: Partial<Tile>) {
    change(
      'widgets',
      tiles.map((t, j) => (i === j ? { ...t, ...patch } : t))
    )
  }
  function field(key: string, label: string, placeholder = '', numeric = false) {
    return (
      <label className={caption}>
        {label}
        <input
          className={input}
          type={numeric ? 'number' : 'text'}
          step={numeric ? 'any' : undefined}
          placeholder={placeholder}
          value={cfg[key] ?? ''}
          onChange={e =>
            change(key, numeric ? (e.target.value === '' ? undefined : Number(e.target.value)) : e.target.value)
          }
        />
      </label>
    )
  }
  return (
    <div className="space-y-4 text-sm">
      {error && <div role="alert">{error}</div>}
      <div className="flex gap-4 items-end">
        {!dashboard && (
          <label className={caption}>
            Widget type
            <select className={input} value={cfg.kind} onChange={e => change('kind', e.target.value)}>
              {Object.entries(kinds).map(([value, name]) => (
                <option key={value} value={value}>
                  {name}
                </option>
              ))}
            </select>
          </label>
        )}
        {field('refresh', 'Refresh in seconds', '0', true)}
        <p className="text-xs text-slate-500 pb-2">
          0 turns off refresh. Minimum 15 seconds. Dashboards control refresh for all their widgets.
        </p>
      </div>
      {dashboard ? (
        <>
          <p>
            Choose live widget pages. Drag to reorder or use the arrows. Matching parameter names share dashboard
            filters.
          </p>
          <div className="flex items-end gap-2">
            <label className={caption + ' flex-1'}>
              Widget page
              <select className={input} value={choice} onChange={e => setChoice(e.target.value)}>
                <option value="">Select a widget…</option>
                {widgets.map(p => (
                  <option key={p.id} value={p.name}>
                    {p.alias} ({p.name})
                  </option>
                ))}
              </select>
            </label>
            <button
              className="flex items-center gap-1 py-2 px-3 rounded-md bg-indigo-600 text-white disabled:opacity-50"
              disabled={!choice || tiles.length >= 24}
              onClick={() => {
                change('widgets', [...tiles, { page: choice, width: 6, height: 2 }])
                setChoice('')
              }}
            >
              <Plus size={14} />
              Add widget
            </button>
          </div>
          {!tiles.length && (
            <p className="p-4 border rounded text-slate-500">
              Create a Widget in Page Manager first. Give viewers access to both the dashboard and each widget.
            </p>
          )}
          <div className="grid grid-cols-12 gap-2 auto-rows-[36px]">
            {tiles.map((t, i) => (
              <div
                key={i}
                draggable
                onDragStart={() => setDrag(i)}
                onDragOver={e => e.preventDefault()}
                onDragEnd={() => setDrag(undefined)}
                onDrop={() => {
                  if (drag !== undefined) move(drag, i)
                }}
                className={
                  spans[t.width || 6] +
                  ' col-span-12 bg-indigo-50 text-indigo-800 rounded border border-indigo-100 flex items-center gap-1 px-2 cursor-move'
                }
                style={{ gridRow: 'span ' + (t.height || 1) }}
              >
                <GripVertical size={14} />
                <span className="truncate">
                  {i + 1}. {alias(t.page)}
                </span>
              </div>
            ))}
          </div>
          {tiles.map((t, i) => (
            <div className="flex flex-wrap items-center gap-3 border-b pb-3" key={i}>
              <span>{i + 1}.</span>
              <a
                className="flex-1 text-indigo-700 hover:underline"
                href={'#/pages/' + encodeURIComponent(t.page)}
                target="_blank"
                rel="noreferrer"
              >
                {alias(t.page)}
              </a>
              <label className={caption}>
                Width
                <select
                  className={input}
                  value={t.width || 6}
                  onChange={e => resize(i, { width: Number(e.target.value) })}
                >
                  {Object.keys(spans).map(w => (
                    <option key={w} value={w}>
                      {w} / 12
                    </option>
                  ))}
                </select>
              </label>
              <label className={caption}>
                Height
                <select
                  className={input}
                  value={t.height || 1}
                  onChange={e => resize(i, { height: Number(e.target.value) })}
                >
                  {heights.map((v, j) => (
                    <option key={j} value={j + 1}>
                      {v}
                    </option>
                  ))}
                </select>
              </label>
              <button disabled={!i} aria-label={'Move up ' + t.page} onClick={() => move(i, i - 1)}>
                <ArrowUp size={16} />
              </button>
              <button
                disabled={i === tiles.length - 1}
                aria-label={'Move down ' + t.page}
                onClick={() => move(i, i + 1)}
              >
                <ArrowDown size={16} />
              </button>
              <button
                aria-label={'Remove ' + t.page}
                onClick={() =>
                  change(
                    'widgets',
                    tiles.filter((_, j) => i !== j)
                  )
                }
              >
                <Trash2 size={16} />
              </button>
            </div>
          ))}
        </>
      ) : (
        <>
          <div className="space-y-1">
            <strong>Data query</strong>
            <p className="text-xs text-slate-500">
              One read-only SELECT. Bind declared parameters with :name. The first 100 rows are shown. KPI and progress
              use the first row.
            </p>
            <SqlEditor value={cfg.sql || ''} onChange={v => change('sql', v)} />
          </div>
          {cfg.kind !== 'table' && (
            <>
              <div className="grid grid-cols-3 gap-3">
                {field('value', 'Value column', 'value')}
                {['line', 'bar', 'donut'].includes(cfg.kind) && field('label', 'Label column', 'label')}
                {cfg.kind === 'progress' && field('target', 'Target column', 'target')}
                {field('prefix', 'Prefix', '£')}
                {field('suffix', 'Suffix', 'units')}
                <label className={caption}>
                  Accent
                  <input
                    className="block h-9 w-full"
                    type="color"
                    value={cfg.color || colors[0]}
                    onChange={e => change('color', e.target.value)}
                  />
                </label>
              </div>
              {cfg.kind !== 'donut' && (
                <div className="grid grid-cols-3 gap-3">
                  {field('warning', 'Amber threshold', 'Optional', true)}
                  {field('critical', 'Red threshold', 'Optional', true)}
                  <label className={caption}>
                    Alert when
                    <select
                      className={input}
                      value={cfg.low ? 'low' : 'high'}
                      onChange={e => change('low', e.target.value === 'low')}
                    >
                      <option value="high">At or above</option>
                      <option value="low">At or below</option>
                    </select>
                  </label>
                </div>
              )}
            </>
          )}
          <div className="grid grid-cols-3 gap-3">
            <label className={caption}>
              Open page
              <select className={input} value={cfg.link || ''} onChange={e => change('link', e.target.value)}>
                <option value="">No drill-down</option>
                {pages.map(p => (
                  <option key={p.id} value={p.name}>
                    {p.alias} ({p.name})
                  </option>
                ))}
              </select>
            </label>
            {cfg.link && (
              <>
                {field('linkField', 'Row column', 'Optional')}
                {field('linkParam', 'Destination parameter', 'Optional')}
              </>
            )}
          </div>
        </>
      )}
    </div>
  )
}
