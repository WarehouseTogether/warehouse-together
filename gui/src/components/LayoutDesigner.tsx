import DashboardResize, { type CardSize } from './DashboardResize'
type Layout = { order: number[]; sizes: Record<number, CardSize> }
import React, { useState } from 'react'
import {
  DndContext,
  DragOverlay,
  MeasuringStrategy,
  PointerSensor,
  pointerWithin,
  useDraggable,
  useDroppable,
  useSensor,
  useSensors,
} from '@dnd-kit/core'
import { arrayMove } from '@dnd-kit/sortable'
import { GripVertical } from 'lucide-react'
import type { PageConfig } from '../lib/api'
import { LayoutActions, type LayoutEditing } from './LayoutActions'
export type { LayoutEditing }
type Props = {
  page: PageConfig
  editing?: LayoutEditing
  label: (index: number) => string
  placement: (index: number, size?: CardSize) => string
  children: React.ReactElement<{ children: (React.ReactElement | null)[] }>
}

function LayoutItem({
  id,
  label,
  placement,
  dashboard,
  resizeHandle,
  movable,
  disabled,
  move,
  children,
}: {
  id: number
  label: string
  placement: string
  dashboard: boolean
  resizeHandle?: React.ReactNode
  movable: boolean
  disabled: boolean
  move: (offset: number) => void
  children: React.ReactElement
}) {
  const drag = useDraggable({ id, disabled })
  const drop = useDroppable({ id })
  return (
    <div
      ref={node => {
        drag.setNodeRef(node)
        drop.setNodeRef(node)
      }}
      onPointerDown={event => {
        if ((event.target as Element).closest('[data-drag-title]')) drag.listeners?.onPointerDown(event)
      }}
      className={
        placement +
        ' group relative min-w-0 rounded-lg transition-colors ' +
        (drag.isDragging ? 'bg-slate-100 outline-dashed outline-1 outline-slate-400' : '')
      }
    >
      <div className={drag.isDragging ? 'h-full opacity-40' : 'h-full'}>{children}</div>
      {movable && (
        <button
          type="button"
          ref={drag.setActivatorNodeRef}
          {...drag.attributes}
          {...drag.listeners}
          disabled={disabled}
          aria-label={'Move ' + label}
          title={'Move ' + label + ' · Drag or use arrow keys'}
          onKeyDown={e => {
            if (!['ArrowLeft', 'ArrowUp', 'ArrowRight', 'ArrowDown'].includes(e.key)) return
            e.preventDefault()
            move(e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1 : 1)
          }}
          className={
            'absolute flex h-7 w-7 touch-none cursor-grab items-center justify-center rounded-md text-slate-400 transition-colors group-hover:text-slate-600 hover:bg-slate-100 focus-visible:ring-2 focus-visible:ring-slate-500 active:cursor-grabbing ' +
            (dashboard ? 'left-2 top-4' : '-left-1 top-1/2 -translate-y-1/2')
          }
        >
          <GripVertical className="h-4 w-4" />
        </button>
      )}
      {resizeHandle}
    </div>
  )
}

export default function LayoutDesigner(props: Props) {
  if (!props.editing) return props.children
  return <EditableGrid key={props.page.version.id} {...props} editing={props.editing} />
}

function EditableGrid({ page, editing, children, label, placement }: Props & { editing: LayoutEditing }) {
  const dashboard = page.page.type.toLowerCase() === 'dashboard'
  const items = children.props.children
  const initial: Layout = { order: items.map((_, i) => i), sizes: {} }
  const [history, setHistory] = useState<Layout[]>([])
  const [resizing, setResizing] = useState<{ id: number; size: CardSize } | null>(null)
  const [active, setActive] = useState<number | null>(null)
  const [target, setTarget] = useState<number | null>(null)
  const [saving, setSaving] = useState(false)
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 4 } }))
  const { order, sizes } = history[history.length - 1] || initial
  const dirty = history.length > 0
  function original(id: number): CardSize {
    const tile = page.config.dashboard.widgets[id]
    return { width: tile.width || 6, height: tile.height || 1 }
  }
  function cardSize(id: number) {
    return resizing?.id === id ? resizing.size : sizes[id] || original(id)
  }
  function resize(id: number, size: CardSize) {
    const base = original(id)
    const current = sizes[id] || base
    if (size.width === current.width && size.height === current.height) return
    const next = { ...sizes }
    if (size.width === base.width && size.height === base.height) delete next[id]
    else next[id] = size
    update([...history, { order, sizes: next }])
  }
  const isVisible = (id: number) => items[id] && items[id]?.type !== 'input'
  const visible = order.filter(isVisible)
  // Positions refer to the original array, including repeated widgets and hidden fields.
  function reorder(from: number, to: number) {
    const moved = arrayMove(visible, visible.indexOf(from), visible.indexOf(to))
    let next = 0
    return order.map(id => (isVisible(id) ? moved[next++] : id))
  }
  function draft(layout: Layout): PageConfig {
    const config = page.config
    const source = dashboard ? config.dashboard.widgets : config.form_structure
    const sorted = layout.order.map(id => (layout.sizes[id] ? { ...source[id], ...layout.sizes[id] } : source[id]))
    return {
      ...page,
      config: dashboard
        ? { ...config, dashboard: { ...config.dashboard, widgets: sorted } }
        : { ...config, form_structure: sorted },
    }
  }
  function update(next: Layout[]) {
    const last = next[next.length - 1]
    const changed = last && (last.order.some((id, i) => id !== i) || Object.keys(last.sizes).length > 0)
    setHistory(changed ? next : [])
    editing.onDraft(changed ? draft(last) : null)
  }
  function move(from: number, to?: number) {
    if (saving || to == null || from === to) return
    update([...history, { order: reorder(from, to), sizes }])
  }
  function cancelDrag() {
    setActive(null)
    setTarget(null)
  }
  if (editing.paused) return children
  if (((!dashboard && visible.length < 2) || !visible.length) && !dirty) return children
  const preview = active != null && target != null ? reorder(active, target) : order
  return (
    <>
      <DndContext
        sensors={sensors}
        collisionDetection={pointerWithin}
        measuring={{ droppable: { strategy: MeasuringStrategy.BeforeDragging } }}
        onDragStart={({ active }) => setActive(Number(active.id))}
        onDragOver={({ over }) => setTarget(over ? Number(over.id) : null)}
        onDragCancel={cancelDrag}
        onDragEnd={({ active, over }) => {
          cancelDrag()
          if (over) move(Number(active.id), Number(over.id))
        }}
      >
        {React.cloneElement(
          children,
          {},
          preview.map(id =>
            !isVisible(id) ? (
              items[id]
            ) : (
              <LayoutItem
                key={id}
                id={id}
                label={label(id)}
                disabled={saving}
                dashboard={dashboard}
                movable={visible.length > 1}
                placement={placement(id, dashboard ? cardSize(id) : undefined)}
                resizeHandle={
                  dashboard && (
                    <DashboardResize
                      label={label(id)}
                      size={cardSize(id)}
                      disabled={saving || active != null}
                      preview={size => setResizing(size ? { id, size } : null)}
                      commit={size => resize(id, size)}
                    />
                  )
                }
                move={offset => move(id, visible[visible.indexOf(id) + offset])}
              >
                {items[id]!}
              </LayoutItem>
            )
          )
        )}
        <DragOverlay dropAnimation={null}>
          {active != null && (
            <div className="inline-flex max-w-full items-center gap-1.5 rounded-lg border border-slate-200 bg-white/95 px-3 py-2 text-sm font-medium text-slate-700 shadow-md">
              <GripVertical size={18} />
              <span className="truncate">{label(active)}</span>
            </div>
          )}
        </DragOverlay>
      </DndContext>
      {dirty && (
        <LayoutActions
          draft={draft({ order, sizes })}
          editing={editing}
          saving={saving}
          setSaving={setSaving}
          hidden={active != null || !!resizing}
          undo={() => update(history.slice(0, -1))}
          discard={() => update([])}
        />
      )}
    </>
  )
}
