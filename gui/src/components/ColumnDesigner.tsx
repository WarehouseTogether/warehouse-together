import React, { useEffect, useState } from 'react'
import { GripVertical, Pencil } from 'lucide-react'
import { arrayMove } from '@dnd-kit/sortable'
import type { PageConfig } from '../lib/api'
import type { TableColumn } from '../modules/DynamicTable'
import { LayoutActions, type LayoutEditing } from './LayoutActions'

type Columns = [string, TableColumn][]
type Drag = { key: string; target: string; scroll: HTMLElement; starts: { key: string; left: number }[] }

export function useColumnLayout(
  page: PageConfig | null,
  editing: LayoutEditing | undefined,
  original: Columns,
  hidden: Set<string>
) {
  const [history, setHistory] = useState<Columns[]>([])
  const [drag, setDrag] = useState<Drag | null>(null)
  const [renaming, setRenaming] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const enabled = !!editing
  useEffect(() => {
    setHistory([])
    setRenaming(null)
    setDrag(null)
  }, [enabled, page?.page.name, page?.version?.id])

  const current = (enabled && !editing?.paused && history[history.length - 1]) || original
  const visible = ([key, col]: Columns[number]) => col.visible !== false && !hidden.has(key)
  const shown = current.filter(visible)
  function reorder(from: string, to: string) {
    const start = shown.findIndex(([key]) => key === from)
    const end = shown.findIndex(([key]) => key === to)
    if (start < 0 || end < 0 || start === end) return current
    const moved = arrayMove(shown, start, end)
    let index = 0
    return current.map(entry => (visible(entry) ? moved[index++] : entry))
  }
  // Only the display order and captions change. Keys still identify values, filters and actions.
  function draft(entries: Columns) {
    if (!page || !entries.length) return null
    const reordered = entries.some(([key], i) => original[i]?.[0] !== key)
    if (!reordered && entries.every(([, col], i) => original[i][1].title === col.title)) return null
    // The data endpoint interprets sorting by index in the original key order.
    const columns = {
      ...page.config.elements.table.columns,
      ...Object.fromEntries(entries.map(([key, col], i) => [key, reordered ? { ...col, sort_order: i + 1 } : col])),
    }
    const { config } = page
    return {
      ...page,
      config: { ...config, elements: { ...config.elements, table: { ...config.elements.table, columns } } },
    }
  }
  function update(next: Columns[]) {
    const config = draft(next[next.length - 1] || [])
    setHistory(config ? next : [])
    editing?.onDraft(config)
  }
  function move(key: string, target: string) {
    const next = reorder(key, target)
    if (next !== current) update([...history, next])
  }
  function rename(key: string, value: string) {
    setRenaming(null)
    const title = value.trim()
    if (!title || current.find(([id]) => id === key)?.[1].title === title) return
    const next: Columns = current.map(([id, col]) => [id, id === key ? { ...col, title } : col])
    update([...history, next])
  }
  function start(e: React.PointerEvent<HTMLButtonElement>, key: string) {
    if (!e.isPrimary || e.button !== 0) return
    const row = e.currentTarget.closest('tr')!
    const scroll = row.closest<HTMLElement>('[data-table-scroll]')!
    // Capture on the row so moving a header in the DOM doesn't interrupt the drag.
    const starts = Array.from(row.querySelectorAll<HTMLElement>('[data-layout-column]'), cell => ({
      key: cell.dataset.layoutColumn!,
      left: cell.getBoundingClientRect().left + scroll.scrollLeft,
    }))
    row.setPointerCapture(e.pointerId)
    setDrag({ key, target: key, scroll, starts })
  }
  const rowEvents = drag
    ? {
        onPointerMove(e: React.PointerEvent) {
          const { scroll, starts } = drag
          const bounds = scroll.getBoundingClientRect()
          if (e.clientX < bounds.left + 24) scroll.scrollLeft -= 20
          if (e.clientX > bounds.right - 24) scroll.scrollLeft += 20
          const x = e.clientX + scroll.scrollLeft
          const target = starts.reduce((prev, col) => (x >= col.left ? col : prev)).key
          if (target !== drag.target) setDrag({ ...drag, target })
        },
        onPointerUp() {
          move(drag.key, drag.target)
          setDrag(null)
        },
        onLostPointerCapture() {
          setDrag(null)
        },
        onPointerCancel() {
          setDrag(null)
        },
      }
    : undefined

  function header(key: string, title: string) {
    return (
      <div className="flex items-center gap-1 min-w-0">
        {shown.length > 1 && (
          <button
            type="button"
            aria-label={'Move column ' + title}
            title="Drag or use left and right arrows"
            className="-ml-2 shrink-0 touch-none cursor-grab rounded p-1 text-slate-400 hover:bg-slate-200 hover:text-slate-700 active:cursor-grabbing"
            disabled={saving}
            onPointerDown={e => start(e, key)}
            onKeyDown={e => {
              if (e.key === 'Escape' && drag) {
                e.preventDefault()
                setDrag(null)
                return
              }
              if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return
              e.preventDefault()
              const index = shown.findIndex(([id]) => key === id)
              const neighbor = shown[index + (e.key === 'ArrowLeft' ? -1 : 1)]
              if (neighbor) move(key, neighbor[0])
            }}
          >
            <GripVertical size={16} />
          </button>
        )}
        {renaming === key ? (
          <input
            autoFocus
            aria-label={'Column title for ' + key}
            defaultValue={title}
            onFocus={e => e.target.select()}
            className="w-full min-w-24 rounded border border-slate-300 bg-white px-2 py-1 text-sm font-medium focus:outline-slate-500"
            onBlur={e => rename(key, e.currentTarget.value)}
            onKeyDown={e => {
              if (e.key === 'Enter') {
                e.preventDefault()
                e.currentTarget.blur()
              }
              if (e.key === 'Escape') {
                e.preventDefault()
                e.stopPropagation()
                setRenaming(null)
              }
            }}
          />
        ) : (
          <button
            type="button"
            disabled={saving}
            title="Rename column"
            aria-label={'Rename column ' + title}
            onClick={() => setRenaming(key)}
            className="flex items-center gap-1.5 rounded px-1 py-1 text-left hover:bg-slate-200"
          >
            {title}
            <Pencil size={12} className="shrink-0 text-slate-400" />
          </button>
        )}
      </div>
    )
  }
  const pending = history.length && enabled && !editing?.paused ? draft(current) : null
  return {
    columns: drag ? reorder(drag.key, drag.target) : current,
    titles: new Map(current.map(([key, col]) => [key, col.title])),
    moving: drag?.key,
    rowEvents,
    header,
    actions: pending && editing && (
      <LayoutActions
        editing={editing}
        draft={pending}
        saving={saving}
        setSaving={setSaving}
        hidden={!!drag}
        undo={() => update(history.slice(0, -1))}
        discard={() => update([])}
      />
    ),
  }
}
