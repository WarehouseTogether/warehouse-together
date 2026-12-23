import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Lock, X } from 'lucide-react'
import {
  executePageButtonAction,
  getTimelineData,
  type ButtonActionConfig,
  type PageButtonActionResponse,
  type PageConfig,
  type TimelineData,
} from '../lib/api'
import { HttpError } from '../lib/http'
import { confirmDialog } from '../lib/dialogs'
import { showActionMessage } from '../lib/actionMessage'
import { openLink, openNavigation } from '../lib/linkBuilder'
import { usePageSystem } from '../providers/PageSystemContext'
import { StatusBadge, STATUS_SEVERITIES, type StatusMapping, type StatusSeverity } from '../components/core/StatusBadge'
import { ErrorDisplay } from '../components/core/ErrorDisplay'
import { DelayedLoading } from '../components/core/DelayedLoading'
import { SegmentedControl, toolbarButtonClass, toolbarPrimaryStyle } from '../components/core/ToolbarControls'
import PageParameterBar, {
  changePageParameters,
  DateStepper,
  shownParameters,
  type FilterParameter,
} from '../components/PageParameterBar'
import { parseIsoDate, resolveDateWord } from '../lib/dateWords'

type TimelineLink = { link_page?: string; open_mode?: 'direct' | 'modal' | 'side'; parameters?: Record<string, any> }
type TimelineButton = {
  title: string
  display_mode?: 'ALWAYS' | 'LINE_SELECTED'
  sort_order?: number
  colour?: string
  link?: TimelineLink
  action?: ButtonActionConfig
}
type TimelineSettings = {
  lane_heading?: string
  day_start?: string
  day_end?: string
  default_view?: 'day' | 'week'
  status_values?: StatusMapping
  summary?: { title?: string }
  item_link?: TimelineLink
  create_link?: TimelineLink
  move_action?: ButtonActionConfig
  buttons?: Record<string, TimelineButton>
}
type Item = TimelineData['items'][number]
type Row = Record<string, any>
type Selection = { kind: 'item' | 'slot'; row: Row; label: string }
type Drag =
  | { kind: 'select'; laneId: string | null; anchor: number; current: number }
  | {
      kind: 'move' | 'resize'
      edge: 'start' | 'end' | null
      item: Item
      pointerX: number
      pointerY: number
      trackWidth: number
      moved: boolean
      laneId: string | null
      start: number
      end: number
    }

const SNAP = 15
const DEFAULT_MINUTES = 60
const LANE_HEIGHT = 48
const DAY = 1440
const LANE_CELL = 'w-32 sm:w-48 shrink-0 sticky left-0 border-r px-3 sm:px-4'
// A4 landscape, only while a timeline is open; the rest of its print rules are in styles.css.
const PRINT_PAGE = '@page { size: A4 landscape; margin: 8mm; }'
const BLOCK_STYLES: Record<StatusSeverity, string> = {
  neutral: 'bg-slate-100 border-slate-300 text-slate-800',
  info: 'bg-sky-100 border-sky-300 text-sky-900',
  success: 'bg-emerald-100 border-emerald-300 text-emerald-900',
  warning: 'bg-amber-100 border-amber-300 text-amber-950',
  danger: 'bg-red-100 border-red-300 text-red-900',
}
const UNASSIGNED = '__unassigned__'
const pad = (value: number) => String(value).padStart(2, '0')
const toMinutes = (value: string | undefined, fallback: number) => {
  const match = /^(\d{2}):(\d{2})$/.exec(value || '')
  return match ? Number(match[1]) * 60 + Number(match[2]) : fallback
}
const formatMinutes = (minutes: number) => `${pad(Math.floor(minutes / 60))}:${pad(minutes % 60)}`
const dateKey = (date: Date) => `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
const addDays = (date: Date, days: number) => {
  const next = new Date(date)
  next.setDate(next.getDate() + days)
  return next
}
const startOfDay = (date: Date) => new Date(date.getFullYear(), date.getMonth(), date.getDate())
const startOfWeek = (date: Date) => addDays(date, -((date.getDay() + 6) % 7))
const atMinutes = (day: Date, minutes: number) => {
  const value = new Date(day)
  value.setHours(0, minutes, 0, 0)
  return value
}
const localValue = (value: Date | string) => {
  const date = new Date(value)
  return `${dateKey(date)}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}
/** Clock minutes from the day's midnight, so 08:00 is 480 even on the day the clocks change. */
const minutesFrom = (day: Date, iso: string) => {
  const value = new Date(iso)
  const days = Math.round((startOfDay(value).getTime() - day.getTime()) / 86400000)
  return days * DAY + value.getHours() * 60 + value.getMinutes()
}
const clock = (minutes: number) => formatMinutes(((minutes % DAY) + DAY) % DAY)
/** Times to show on one day: "06:00–14:00", "from 14:00", "until 12:00", or nothing for a whole day. */
const timesOn = (start: number, end: number) => {
  if (start <= 0 && end >= DAY) return ''
  if (start < 0) return `until ${clock(end)}`
  return end - start <= DAY ? `${clock(start)}–${clock(end)}` : `from ${clock(start)}`
}
const laneKey = (value: unknown) => (value === null || value === undefined || value === '' ? null : String(value))
const severityOf = (mapping: StatusMapping | undefined, status: unknown): StatusSeverity => {
  const entry = mapping && status != null ? mapping[String(status)] : undefined
  return entry && STATUS_SEVERITIES.includes(entry.severity) ? entry.severity : 'neutral'
}

/** Links default to passing the item id, or the empty slot's lane and times. */
function withDefaultParameters(link: TimelineLink, keys: string[]): TimelineLink {
  if (link.parameters && Object.keys(link.parameters).length) return link
  const parameters: Record<string, any> = {}
  keys.forEach(key => (parameters[key] = { type: 'table_column', value: key }))
  return { ...link, parameters }
}

/** Places overlapping items on separate tracks within one lane. */
function packTracks<T extends { start: number; end: number }>(items: T[]) {
  const ends: number[] = []
  const placed = [...items]
    .sort((a, b) => a.start - b.start || a.end - b.end)
    .map(entry => {
      let track = ends.findIndex(end => end <= entry.start)
      if (track < 0) track = ends.length
      ends[track] = entry.end
      return { ...entry, track }
    })
  return { placed, tracks: Math.max(1, ends.length) }
}

export default function TimelinePage({
  pageName,
  urlParams: addressParams,
  pageConfig,
}: {
  pageName: string
  urlParams: URLSearchParams
  pageConfig: PageConfig
}) {
  const settings: TimelineSettings = (pageConfig?.config as any)?.timeline || {}
  const { openOverlay, closeAllOverlays, refreshData, showFlash, refreshToken, dataRefreshToken } = usePageSystem()
  const dayStart = toMinutes(settings.day_start, 6 * 60)
  const dayEnd = Math.max(dayStart + 60, toMinutes(settings.day_end, 18 * 60))
  const span = dayEnd - dayStart
  const hours = useMemo(
    () => Array.from({ length: Math.ceil(span / 60) }, (_, index) => dayStart + index * 60),
    [dayStart, span]
  )

  // The date and view live in the address, so Back, refresh and links keep them.
  // Dashboards pass the date as `day`.
  const parameters: Record<string, FilterParameter> = (pageConfig?.config as any)?.parameters || {}
  const urlParams = shownParameters(parameters, addressParams)
  const chosenDate = parseIsoDate(resolveDateWord(urlParams.get('date') || urlParams.get('day')))
  const date = chosenDate || startOfDay(new Date())
  const addressView = addressParams.get('view')
  const view = addressView === 'day' || addressView === 'week' ? addressView : settings.default_view || 'day'
  const [data, setData] = useState<TimelineData | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [reloadKey, setReloadKey] = useState(0)
  const [selection, setSelection] = useState<Selection | null>(null)
  const [drag, setDrag] = useState<Drag | null>(null)
  const [busy, setBusy] = useState(false)
  const dragRef = useRef<Drag | null>(null)
  dragRef.current = drag

  const scrollRef = useRef<HTMLDivElement>(null)
  const scrolledFor = useRef('')

  useEffect(() => setSelection(null), [pageName, addressParams.toString()])

  const rangeStart = view === 'day' ? date : startOfWeek(date)
  const rangeEnd = addDays(rangeStart, view === 'day' ? 1 : 7)

  useEffect(() => {
    let active = true
    const params = new URLSearchParams(urlParams)
    params.set('range_start', rangeStart.toISOString())
    params.set('range_end', rangeEnd.toISOString())
    setError(null)
    getTimelineData(pageName, params)
      .then(result => active && setData(result))
      .catch(
        err => active && setError(err instanceof HttpError ? (err.data as any)?.error || err.message : String(err))
      )
    return () => {
      active = false
    }
  }, [pageName, urlParams.toString(), rangeStart.getTime(), view, reloadKey, refreshToken, dataRefreshToken])

  // Where the day does not fit across the screen, start at its first item (or 06:00), leaving out all-day ones.
  useEffect(() => {
    const scroller = scrollRef.current
    const track = scroller?.querySelector<HTMLElement>('[data-hours]')
    const shown = `${pageName} ${view} ${dateKey(date)}`
    if (!data || !scroller || scrolledFor.current === shown) return
    scrolledFor.current = shown
    if (!track) return
    const starts = data.items
      .filter(item => minutesFrom(date, item.end_at) < 24 * 60 || minutesFrom(date, item.start_at) > 0)
      .map(item => minutesFrom(date, item.start_at))
      .filter(m => m >= dayStart && m < dayEnd)
    const first = starts.length ? Math.min(...starts) : 6 * 60
    scroller.scrollLeft = Math.max(0, (first - dayStart) / span) * track.offsetWidth - 8
  }, [data])

  const reload = useCallback(() => setReloadKey(key => key + 1), [])

  const lanes = data?.lanes || []
  const items = data?.items || []
  const hasUnassigned = items.some(item => laneKey(item.lane_id) === null)
  const groups = useMemo(() => {
    const result: Array<{ title: string; lanes: Array<{ id: string | null; title: string }> }> = []
    if (hasUnassigned) result.push({ title: 'Unassigned', lanes: [{ id: null, title: 'Not assigned' }] })
    lanes.forEach(lane => {
      const title = lane.group_title ? String(lane.group_title) : ''
      let group = result.find(entry => entry.title === title && entry.title !== 'Unassigned')
      if (!group) result.push((group = { title, lanes: [] }))
      group.lanes.push({ id: laneKey(lane.id), title: String(lane.title ?? lane.id) })
    })
    return result
  }, [lanes, hasUnassigned])

  const itemsByLane = useMemo(() => {
    const map = new Map<string, Item[]>()
    items.forEach(item => {
      const key = laneKey(item.lane_id) ?? UNASSIGNED
      map.set(key, [...(map.get(key) || []), item])
    })
    return map
  }, [items])

  const movable = (item: Item) => Boolean(settings.move_action) && !item.locked
  const weekStart = dateKey(startOfWeek(date))
  const selectedItemId = selection?.kind === 'item' ? String(selection.row.id) : null
  // Rows handed to links and actions: times as ISO-8601 with offset, plus
  // local YYYY-MM-DDTHH:MM copies that datetime form fields accept.
  const itemRow = (item: Item): Row => ({
    ...item,
    start_local: localValue(item.start_at),
    end_local: localValue(item.end_at),
    date: dateKey(new Date(item.start_at)),
    week_start: weekStart,
  })

  const open = (link: TimelineLink | undefined, row: Row, keys: string[], title: string) => {
    if (!link?.link_page) return
    openLink({
      link: withDefaultParameters(link, keys),
      rowOriginal: row,
      urlParams,
      title,
      setOverlay: openOverlay,
      closeAllOverlays,
    })
  }

  const selectItem = (item: Item) => {
    setSelection({ kind: 'item', row: itemRow(item), label: String(item.title ?? item.id) })
    const link = { ...settings.item_link, link_page: item.link_page || settings.item_link?.link_page }
    open(link, itemRow(item), ['id'], String(item.title ?? ''))
  }

  const selectSlot = (laneId: string | null, laneTitle: string, start: number, end: number, day: Date) => {
    const startAt = atMinutes(day, start)
    const endAt = atMinutes(day, end)
    const row = {
      lane_id: laneId ?? '',
      start_at: startAt.toISOString(),
      end_at: endAt.toISOString(),
      start_local: localValue(startAt),
      end_local: localValue(endAt),
      date: dateKey(day),
      week_start: weekStart,
    }
    setSelection({ kind: 'slot', row, label: `${laneTitle} ${formatMinutes(start)}–${formatMinutes(end)}` })
    open(settings.create_link, row, ['lane_id', 'start_at', 'end_at', 'date'], laneTitle)
  }

  const handleResponse = (response: PageButtonActionResponse, title: string) => {
    const message = response.error || (response.errors ? Object.values(response.errors).join(', ') : '')
    if (message) {
      showFlash(message, 'error')
      return false
    }
    void showActionMessage(response, showFlash, { title })
    refreshData()
    reload()
    if (response.navigate?.page) {
      openNavigation({ navigate: response.navigate, title, setOverlay: openOverlay, closeAllOverlays })
    }
    return true
  }

  const runAction = async (buttonId: string, row: Row, title: string) => {
    setBusy(true)
    try {
      return handleResponse(await executePageButtonAction(pageName, buttonId, { selected_row: row }, urlParams), title)
    } catch (err: any) {
      showFlash(err instanceof HttpError ? (err.data as any)?.error || err.message : 'Action failed', 'error')
      reload()
      return false
    } finally {
      setBusy(false)
    }
  }

  const buttons = Object.entries(settings.buttons || {}).sort(
    ([, a], [, b]) => (a.sort_order ?? 999) - (b.sort_order ?? 999)
  )

  const clickButton = async (key: string, button: TimelineButton) => {
    const row = selection?.row || { date: dateKey(date), week_start: weekStart }
    if (button.action) {
      const confirm = button.action.confirm
      const message = typeof confirm === 'string' ? confirm : confirm?.message
      if (message && !(await confirmDialog(message, { title: button.title, confirmLabel: button.title }))) return
      await runAction(key, row, button.title)
    } else if (button.link) {
      openLink({
        link: button.link,
        rowOriginal: row,
        urlParams,
        title: button.title,
        setOverlay: openOverlay,
        closeAllOverlays,
      })
    }
  }

  // Pointer handling: drag on empty space selects a slot; drag on an item moves
  // or resizes it when move_action is configured; a still click opens the item.
  const minutesAt = (clientX: number, rect: DOMRect) =>
    Math.round((dayStart + ((clientX - rect.left) / rect.width) * span) / SNAP) * SNAP

  const onTrackPointerDown = (event: React.PointerEvent<HTMLDivElement>, laneId: string | null) => {
    if (event.button !== 0 || event.target !== event.currentTarget) return
    event.currentTarget.setPointerCapture(event.pointerId)
    const minute = Math.min(
      dayEnd - SNAP,
      Math.floor(minutesAt(event.clientX, event.currentTarget.getBoundingClientRect()) / SNAP) * SNAP
    )
    setDrag({ kind: 'select', laneId, anchor: minute, current: minute })
  }

  const onTrackPointerMove = (event: React.PointerEvent<HTMLDivElement>) => {
    const current = dragRef.current
    if (current?.kind !== 'select') return
    const minute = Math.max(
      dayStart,
      Math.min(dayEnd, minutesAt(event.clientX, event.currentTarget.getBoundingClientRect()))
    )
    setDrag({ ...current, current: minute })
  }

  const onTrackPointerUp = (laneTitle: string) => {
    const current = dragRef.current
    if (current?.kind !== 'select') return
    setDrag(null)
    let start = Math.min(current.anchor, current.current)
    let end = Math.max(current.anchor, current.current)
    if (end - start < SNAP) end = Math.min(dayEnd, start + DEFAULT_MINUTES)
    if (end <= start) start = end - SNAP
    selectSlot(current.laneId, laneTitle, start, end, date)
  }

  const onItemPointerDown = (event: React.PointerEvent<HTMLButtonElement>, item: Item) => {
    if (event.button !== 0) return
    event.stopPropagation()
    event.preventDefault()
    const track = event.currentTarget.closest('[data-track]') as HTMLElement | null
    const handle = (event.target as HTMLElement).closest('[data-edge]') as HTMLElement | null
    const edge = movable(item) && handle ? (handle.dataset.edge as 'start' | 'end') : null
    setDrag({
      kind: edge ? 'resize' : 'move',
      edge,
      item,
      pointerX: event.clientX,
      pointerY: event.clientY,
      trackWidth: track?.getBoundingClientRect().width || 1,
      moved: false,
      laneId: laneKey(item.lane_id),
      start: minutesFrom(date, item.start_at),
      end: minutesFrom(date, item.end_at),
    })
  }

  const onItemPointerMove = (event: PointerEvent) => {
    const current = dragRef.current
    if (!current || current.kind === 'select') return
    const dx = event.clientX - current.pointerX
    const moved = current.moved || Math.abs(dx) > 4 || Math.abs(event.clientY - current.pointerY) > 4
    if (!moved || !movable(current.item)) return setDrag({ ...current, moved })
    const delta = Math.round(((dx / current.trackWidth) * span) / SNAP) * SNAP
    const originalStart = minutesFrom(date, current.item.start_at)
    const originalEnd = minutesFrom(date, current.item.end_at)
    if (current.kind === 'resize') {
      if (current.edge === 'start')
        setDrag({ ...current, moved, start: Math.min(originalEnd - SNAP, originalStart + delta) })
      else setDrag({ ...current, moved, end: Math.max(originalStart + SNAP, originalEnd + delta) })
      return
    }
    const target = document.elementFromPoint(event.clientX, event.clientY)?.closest('[data-lane]') as HTMLElement | null
    const laneId = target ? laneKey(target.dataset.lane === UNASSIGNED ? null : target.dataset.lane) : current.laneId
    setDrag({ ...current, moved, laneId, start: originalStart + delta, end: originalEnd + delta })
  }

  const onItemPointerUp = async () => {
    const current = dragRef.current
    if (!current || current.kind === 'select') return
    setDrag(null)
    if (!current.moved) {
      selectItem(current.item)
      return
    }
    const item = current.item
    if (!movable(item)) return
    // An end that was not moved keeps its exact time.
    const time = (minutes: number, original: string) =>
      minutes === minutesFrom(date, original) ? original : atMinutes(date, minutes).toISOString()
    const start_at = time(current.start, item.start_at)
    const end_at = time(current.end, item.end_at)
    if (current.laneId === laneKey(item.lane_id) && start_at === item.start_at && end_at === item.end_at) return
    const row = { ...itemRow({ ...item, start_at, end_at }), lane_id: current.laneId ?? '' }
    await runAction('move_action', row, String(item.title ?? ''))
  }

  const itemDragging = drag !== null && drag.kind !== 'select'
  const itemHandlers = useRef({ move: onItemPointerMove, up: onItemPointerUp })
  itemHandlers.current = { move: onItemPointerMove, up: onItemPointerUp }
  useEffect(() => {
    if (!itemDragging) return
    // Listen on the window: the dragged block re-renders in another lane, and
    // handlers on its original element would miss the drop.
    const move = (event: PointerEvent) => itemHandlers.current.move(event)
    const up = () => void itemHandlers.current.up()
    const cancel = () => setDrag(null)
    // Hold one cursor for the whole drag, so it doesn't flicker as the
    // pointer runs ahead of the block onto the track.
    const current = dragRef.current
    const cursor = current && current.kind === 'resize' ? 'ew-resize' : 'grabbing'
    const root = document.documentElement
    root.style.setProperty('--timeline-drag-cursor', cursor)
    root.classList.add('timeline-dragging')
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
    window.addEventListener('pointercancel', cancel)
    return () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      window.removeEventListener('pointercancel', cancel)
      root.style.removeProperty('--timeline-drag-cursor')
      root.classList.remove('timeline-dragging')
    }
  }, [itemDragging])

  const position = (start: number, end: number) => {
    const left = Math.max(0, ((start - dayStart) / span) * 100)
    const right = Math.min(100, ((end - dayStart) / span) * 100)
    return { left: `${left}%`, width: `${Math.max(0.5, right - left)}%` }
  }

  const summaryByHour = useMemo(() => {
    const map = new Map<number, unknown>()
    ;(data?.summary || []).forEach(row => {
      const minute = minutesFrom(date, String(row.start_at))
      map.set(dayStart + Math.floor((minute - dayStart) / 60) * 60, row.value)
    })
    return map
  }, [data?.summary, date.getTime(), dayStart])

  const show = (next: { date?: string; view?: 'day' | 'week' }) => {
    const params = new URLSearchParams(addressParams)
    if (next.date) {
      params.delete('day')
      params.set('date', next.date)
    }
    if (next.view) params.set('view', next.view)
    changePageParameters(pageName, params)
  }

  const dateLabel =
    view === 'day'
      ? new Intl.DateTimeFormat(undefined, {
          weekday: 'short',
          day: 'numeric',
          month: 'short',
          year: 'numeric',
        }).format(date)
      : `${new Intl.DateTimeFormat(undefined, { day: 'numeric', month: 'short' }).format(rangeStart)} – ${new Intl.DateTimeFormat(undefined, { day: 'numeric', month: 'short', year: 'numeric' }).format(addDays(rangeEnd, -1))}`
  const laneHeading = settings.lane_heading || 'Lane'
  const legend = Object.entries(settings.status_values || {})
  const weekDays = Array.from({ length: 7 }, (_, index) => addDays(rangeStart, index))

  // Hour columns share the track's scale, so a last part-hour is narrower.
  const hourStyle = (hour: number) => ({ flex: `${Math.min(60, dayEnd - hour)} 1 0%` })

  const renderDayLane = (lane: { id: string | null; title: string }) => {
    const key = lane.id ?? UNASSIGNED
    const entries = (itemsByLane.get(key) || [])
      .map(item => {
        const dragged = drag && drag.kind !== 'select' && drag.moved && drag.item.id === item.id ? drag : null
        return {
          item,
          start: dragged ? dragged.start : minutesFrom(date, item.start_at),
          end: dragged ? dragged.end : minutesFrom(date, item.end_at),
          ghost: false,
        }
      })
      .filter(entry => entry.end > dayStart && entry.start < dayEnd)
    if (
      drag &&
      drag.kind !== 'select' &&
      drag.moved &&
      drag.kind === 'move' &&
      drag.laneId !== laneKey(drag.item.lane_id)
    ) {
      // Show the dragged item in the lane under the pointer instead of its own.
      if (drag.laneId === lane.id) entries.push({ item: drag.item, start: drag.start, end: drag.end, ghost: true })
      else if (laneKey(drag.item.lane_id) === lane.id) {
        const index = entries.findIndex(entry => entry.item.id === drag.item.id)
        if (index >= 0) entries.splice(index, 1)
      }
    }
    const { placed, tracks } = packTracks(entries)
    const selecting = drag?.kind === 'select' && drag.laneId === lane.id ? drag : null
    return (
      <div key={key} className="flex break-inside-avoid border-b border-slate-100" data-lane={key}>
        <div
          className={`${LANE_CELL} z-20 flex items-center border-slate-100 bg-white text-sm font-medium text-slate-800`}
        >
          {lane.title}
        </div>
        <div
          data-track
          className="relative min-w-0 flex-1 cursor-cell"
          style={{
            height: tracks * LANE_HEIGHT,
            backgroundImage: 'linear-gradient(to right, rgb(241 245 249) 1px, transparent 1px)',
            backgroundSize: `${(60 / span) * 100}% 100%`,
          }}
          onPointerDown={event => onTrackPointerDown(event, lane.id)}
          onPointerMove={onTrackPointerMove}
          onPointerUp={() => onTrackPointerUp(lane.title)}
          onPointerCancel={() => setDrag(null)}
        >
          {selecting && (
            <div
              className="absolute inset-y-1 rounded bg-indigo-100/70 ring-1 ring-indigo-300 pointer-events-none"
              style={position(
                Math.min(selecting.anchor, selecting.current),
                Math.max(selecting.anchor, selecting.current) || selecting.anchor + SNAP
              )}
            />
          )}
          {selection?.kind === 'slot' &&
            laneKey(selection.row.lane_id) === lane.id &&
            selection.row.date === dateKey(date) &&
            !selecting && (
              <div
                className="absolute inset-y-1 rounded ring-2 ring-indigo-500 pointer-events-none"
                style={position(minutesFrom(date, selection.row.start_at), minutesFrom(date, selection.row.end_at))}
              />
            )}
          {placed.map(({ item, start, end, track, ghost }) => {
            const severity = severityOf(settings.status_values, item.status)
            const selected = selectedItemId === String(item.id)
            const times = [timesOn(start, end), item.subtitle].filter(Boolean).join(' · ')
            return (
              <button
                key={String(item.id) + (ghost ? '-ghost' : '')}
                type="button"
                title={[item.title, times].filter(Boolean).join(' ')}
                className={`group absolute rounded-md border px-2 py-0.5 text-left ${BLOCK_STYLES[severity]} ${
                  selected ? 'ring-2 ring-indigo-600 ring-offset-1' : ''
                } ${ghost ? 'opacity-70' : ''} ${movable(item) ? 'cursor-grab touch-none' : 'cursor-pointer'}`}
                style={{ ...position(start, end), top: track * LANE_HEIGHT + 6, height: LANE_HEIGHT - 12 }}
                onPointerDown={event => onItemPointerDown(event, item)}
                // Enter and Space; a pointer opens the item when it is released.
                onClick={event => event.detail === 0 && selectItem(item)}
                disabled={busy}
              >
                <div className="overflow-hidden">
                  <div className="flex items-center gap-1 text-xs leading-4 font-semibold">
                    {Boolean(item.locked) && <Lock className="h-3 w-3 shrink-0" aria-label="Locked" />}
                    <span className="truncate">{item.title}</span>
                  </div>
                  <div className="truncate text-[11px] leading-[14px] opacity-80">{times}</div>
                </div>
                {movable(item) &&
                  (['start', 'end'] as const).map(edge => (
                    // Fixed hit areas straddling each edge: the cursor comes from CSS,
                    // so it never toggles under the pointer.
                    <span
                      key={edge}
                      data-edge={edge}
                      aria-hidden="true"
                      className={`absolute inset-y-0 z-10 w-3 cursor-ew-resize flex items-center justify-center ${
                        edge === 'start' ? '-left-1.5' : end < dayEnd ? '-right-1.5' : 'right-0'
                      }`}
                    >
                      <span className="pointer-events-none h-1/2 w-1 rounded-full bg-current opacity-0 group-hover:opacity-30" />
                    </span>
                  ))}
              </button>
            )
          })}
        </div>
      </div>
    )
  }

  const renderWeekLane = (lane: { id: string | null; title: string }) => {
    const key = lane.id ?? UNASSIGNED
    const laneItems = itemsByLane.get(key) || []
    return (
      <div key={key} className="flex min-h-[44px] break-inside-avoid border-b border-slate-100">
        <div
          className={`${LANE_CELL} z-20 flex items-center border-slate-100 bg-white text-sm font-medium text-slate-800`}
        >
          {lane.title}
        </div>
        {weekDays.map(day => {
          // Every day an item covers, not only the day it starts.
          const dayItems = laneItems
            .map(item => ({ item, start: minutesFrom(day, item.start_at), end: minutesFrom(day, item.end_at) }))
            .filter(entry => entry.start < DAY && Math.max(entry.end, entry.start + 1) > 0)
            .sort((a, b) => a.start - b.start || a.end - b.end)
          const selected =
            selection?.kind === 'slot' &&
            laneKey(selection.row.lane_id) === lane.id &&
            selection.row.date === dateKey(day)
          return (
            <div
              key={dateKey(day)}
              data-day={dateKey(day)}
              className={`flex min-w-0 flex-1 cursor-cell flex-col gap-1 border-l border-slate-100 p-1.5 hover:bg-slate-50 ${
                selected ? 'ring-2 ring-inset ring-indigo-500' : ''
              }`}
              onClick={event => {
                if (event.target === event.currentTarget) selectSlot(lane.id, lane.title, 8 * 60, 16 * 60, day)
              }}
            >
              {dayItems.map(({ item, start, end }) => (
                <button
                  key={String(item.id)}
                  type="button"
                  onClick={() => selectItem(item)}
                  title={[timesOn(start, end), item.title, item.subtitle].filter(Boolean).join(' ')}
                  className={`break-words rounded border px-1.5 py-1 text-left text-[11px] leading-[14px] font-semibold ${
                    BLOCK_STYLES[severityOf(settings.status_values, item.status)]
                  } ${selectedItemId === String(item.id) ? 'ring-2 ring-indigo-600' : ''}`}
                >
                  {[timesOn(start, end), item.title].filter(Boolean).join(' ')}
                </button>
              ))}
            </div>
          )
        })}
      </div>
    )
  }

  if (error && !data) return <ErrorDisplay title="Unable to load timeline" message={error} />

  return (
    <div data-print-timeline className="flex flex-col gap-3 p-4">
      <style>{PRINT_PAGE}</style>
      <div className="hidden text-lg font-semibold print:block">
        {[(pageConfig?.config as any)?.header?.title, dateLabel].filter(Boolean).join(' · ')}
      </div>
      <div className="flex flex-wrap items-center gap-2 print:hidden">
        <DateStepper
          label="Date"
          value={dateKey(chosenDate || rangeStart)}
          step={view === 'day' ? 1 : 7}
          onChange={value => value && show({ date: value })}
        />
        <button
          type="button"
          className={`${toolbarButtonClass} h-10`}
          onClick={() => show({ date: dateKey(new Date()) })}
        >
          Today
        </button>
        <SegmentedControl
          label="View"
          value={view}
          options={[
            { value: 'day', label: 'Day' },
            { value: 'week', label: 'Week' },
          ]}
          // With no date chosen, the day view opens on today, or the Monday of another week.
          onChange={next => {
            const today = new Date()
            show({
              view: next,
              date: chosenDate ? undefined : dateKey(today >= rangeStart && today < rangeEnd ? today : rangeStart),
            })
          }}
        />
        <PageParameterBar
          pageName={pageName}
          parameters={Object.fromEntries(Object.entries(parameters).filter(([key]) => key !== 'date' && key !== 'day'))}
          urlParams={addressParams}
        />
        <span className="text-sm font-semibold text-slate-700">{dateLabel}</span>
        {selection && (
          <span className="inline-flex items-center gap-1 rounded-full bg-indigo-50 text-indigo-900 ring-1 ring-indigo-200 pl-3 pr-1 py-0.5 text-sm">
            {selection.label}
            <button
              type="button"
              aria-label="Clear selection"
              className="p-1 rounded-full hover:bg-indigo-100"
              onClick={() => setSelection(null)}
            >
              <X className="h-3.5 w-3.5" aria-hidden="true" />
            </button>
          </span>
        )}
        <div className="flex-1" />
        <button type="button" className={`${toolbarButtonClass} h-10`} onClick={() => window.print()}>
          Print
        </button>
        {buttons.map(([key, button]) => (
          <button
            key={key}
            type="button"
            disabled={busy || (button.display_mode === 'LINE_SELECTED' && !selection)}
            onClick={() => clickButton(key, button)}
            className={`${toolbarButtonClass} h-10`}
            style={
              button.colour
                ? { ...toolbarPrimaryStyle, backgroundColor: button.colour, borderColor: button.colour }
                : toolbarPrimaryStyle
            }
          >
            {button.title}
          </button>
        ))}
      </div>

      {legend.length > 0 && (
        <div className="flex flex-wrap gap-2 text-xs print:hidden">
          {legend.map(([value]) => (
            <StatusBadge key={value} value={value} mapping={settings.status_values} />
          ))}
        </div>
      )}
      {error && <div className="text-sm text-red-700">{error}</div>}
      {data?.truncated && (
        <div className="text-sm text-amber-800">
          Only the first rows are shown. Narrow the page filters to see everything.
        </div>
      )}

      {!data ? (
        <DelayedLoading>
          <div className="text-sm text-slate-600">Loading…</div>
        </DelayedLoading>
      ) : (
        <div
          ref={scrollRef}
          className="max-h-[max(24rem,calc(100vh-13rem))] overflow-auto rounded-lg border border-slate-200 bg-white print:max-h-none print:overflow-visible"
        >
          <div className="min-w-[900px] select-none print:table print:w-full print:min-w-0">
            {/* On paper, a table heading: repeated on every sheet. */}
            <div className="sticky top-0 z-30 break-inside-avoid print:static print:table-header-group">
              <div className="flex border-b border-slate-200 bg-slate-50 text-xs text-slate-500">
                <div className={`${LANE_CELL} border-slate-200 bg-slate-50 py-2 font-semibold`}>{laneHeading}</div>
                {view === 'day' ? (
                  // The same width and scale as each lane's track.
                  <div data-hours className="flex min-w-0 flex-1">
                    {hours.map((hour, index) => (
                      <div
                        key={hour}
                        data-hour={formatMinutes(hour)}
                        style={hourStyle(hour)}
                        className="min-w-0 whitespace-nowrap py-2 pl-0.5 text-[11px] tabular-nums shadow-[inset_1px_0_0_rgb(226_232_240)]"
                      >
                        {/* A long day has room for every other hour's label on smaller screens. */}
                        <span className={hours.length > 16 && index % 2 ? 'hidden 2xl:inline print:hidden' : ''}>
                          {formatMinutes(hour)}
                        </span>
                      </div>
                    ))}
                  </div>
                ) : (
                  weekDays.map(day => (
                    <div
                      key={dateKey(day)}
                      className="min-w-0 flex-1 border-l border-slate-200 px-2 py-2 font-semibold"
                    >
                      {new Intl.DateTimeFormat(undefined, { weekday: 'short', day: 'numeric' }).format(day)}
                    </div>
                  ))
                )}
              </div>
            </div>
            {view === 'day' && settings.summary && data.summary && (
              <div className="flex border-b border-slate-200 text-xs">
                <div className={`${LANE_CELL} z-20 border-slate-200 bg-white py-2 font-semibold text-slate-700`}>
                  {settings.summary.title}
                </div>
                {hours.map(hour => {
                  const value = summaryByHour.get(hour)
                  const number = typeof value === 'number' ? value : Number(value)
                  const negative = value != null && Number.isFinite(number) && number < 0
                  return (
                    <div
                      key={hour}
                      style={hourStyle(hour)}
                      className={`min-w-0 overflow-hidden py-2 text-center shadow-[inset_1px_0_0_rgb(226_232_240)] ${
                        negative ? 'bg-orange-100 text-orange-900 font-bold' : 'text-slate-600'
                      }`}
                    >
                      {value == null ? '' : Number.isFinite(number) && number > 0 ? `+${number}` : String(value)}
                    </div>
                  )
                })}
              </div>
            )}
            {groups.map(group => (
              <div key={group.title || '__lanes__'}>
                {group.title && (
                  <div className="break-after-avoid border-b border-slate-200 bg-slate-50 px-4 py-1.5 text-xs font-bold text-slate-600">
                    <span className="sticky left-4">{group.title}</span>
                  </div>
                )}
                {group.lanes.map(view === 'day' ? renderDayLane : renderWeekLane)}
              </div>
            ))}
            {groups.length === 0 && (
              <div className="p-6 text-sm text-slate-600">No {laneHeading.toLowerCase()}s to show.</div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
