import { DialogOverlay, DialogPanel } from '../components/core/DialogOverlay'
import { DelayedLoading } from '../components/core/DelayedLoading'
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { CalendarPlus, Check, ChevronLeft, ChevronRight, Link as LinkIcon, Package, Pencil, X } from 'lucide-react'
import {
  listClients,
  listInboundShipments,
  listReceivingSlots,
  updateInboundShipmentSchedule,
  type ClientSummary,
  type InboundShipment,
  type PageConfig,
  type ReceivingSlot,
} from '../lib/api'
import { buildLinkHref, preparePageParams, VIEW_NONE_VALUE } from '../lib/linkBuilder'
import { usePageSystem } from '../providers/PageSystemContext'

type Props = {
  pageName: string
  urlParams?: URLSearchParams
  pageConfig: PageConfig
}

type InboundScheduleConfig = {
  default_view?: 'horizontal' | 'diary'
  day_start?: string
  day_end?: string
  quantity_unit_label?: string
  shipment_link?: any
  statuses?: InboundScheduleStatusConfig[]
  default_status?: string
  slot_click_actions?: {
    new_shipment_page?: string
    link_existing_page?: string
    default_duration_minutes?: number
  }
}

type InboundScheduleStatusColor = 'slate' | 'sky' | 'indigo' | 'amber' | 'red' | 'green' | 'purple'

type InboundScheduleStatusConfig = {
  value: string
  label?: string
  color?: InboundScheduleStatusColor
}

type Lane = {
  id: string
  name: string
  slot: ReceivingSlot | null
}

const UNASSIGNED_LANE_ID = '__unassigned__'
const QUARTER_HOUR_MINUTES = 15
const DIARY_ROW_HEIGHT_PIXELS = 16
const CLOSED_STATUSES = new Set(['CLOSED', 'CANCELLED'])
const DEFAULT_STATUS_OPTIONS: InboundScheduleStatusConfig[] = [
  { value: 'OPEN', label: 'Open', color: 'slate' },
  { value: 'IN_PROGRESS', label: 'In progress', color: 'amber' },
  { value: 'ARRIVED', label: 'Arrived', color: 'sky' },
  { value: 'RECEIVING', label: 'Receiving', color: 'indigo' },
  { value: 'ON_HOLD', label: 'On hold', color: 'red' },
  { value: 'CLOSED', label: 'Closed', color: 'green' },
  { value: 'CANCELLED', label: 'Cancelled', color: 'slate' },
]
const STATUS_COLOR_CLASSES: Record<InboundScheduleStatusColor, string> = {
  slate: 'border-slate-200 bg-white text-slate-900',
  sky: 'border-sky-200 bg-sky-50/90 text-sky-950',
  indigo: 'border-indigo-200 bg-indigo-50/95 text-indigo-950',
  amber: 'border-amber-200 bg-amber-50/95 text-amber-950',
  red: 'border-red-200 bg-red-50/95 text-red-950',
  green: 'border-green-200 bg-green-50/95 text-green-950',
  purple: 'border-purple-200 bg-purple-50/95 text-purple-950',
}

function cls(...classes: Array<string | false | null | undefined>) {
  return classes.filter(Boolean).join(' ')
}

function clamp(value: number, min: number, max: number) {
  return Math.max(min, Math.min(max, value))
}

function parseTime(value: string | undefined, fallback: number) {
  const match = String(value || '').match(/^(\d{1,2})(?::(\d{2}))?$/)
  if (!match) return fallback
  const hours = Number(match[1])
  const minutes = Number(match[2] || 0)
  if (!Number.isFinite(hours) || !Number.isFinite(minutes)) return fallback
  return Math.min(24, Math.max(0, hours + minutes / 60))
}

function formatHour(hour: number) {
  return `${String(Math.floor(hour)).padStart(2, '0')}:00`
}

function dateKey(date: Date) {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

function displayDate(date: Date) {
  return new Intl.DateTimeFormat(undefined, {
    weekday: 'short',
    day: '2-digit',
    month: 'short',
    year: 'numeric',
  }).format(date)
}

function formatTimeLabel(hourValue: number) {
  const totalMinutes = Math.round(hourValue * 60)
  const hours = Math.floor(totalMinutes / 60)
  const minutes = totalMinutes % 60
  return `${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}`
}

function localDateTimeValue(date: Date, hourValue: number) {
  return `${dateKey(date)}T${formatTimeLabel(hourValue)}`
}

function placementDurationMinutes(span: number) {
  return span * QUARTER_HOUR_MINUTES
}

function localIsoWithOffset(date: Date, hourValue: number) {
  const totalMinutes = Math.round(hourValue * 60)
  const local = new Date(date.getFullYear(), date.getMonth(), date.getDate(), 0, 0, 0, 0)
  local.setMinutes(totalMinutes)
  const pad = (n: number) => String(n).padStart(2, '0')
  const tzOffsetMinutes = -local.getTimezoneOffset()
  const sign = tzOffsetMinutes >= 0 ? '+' : '-'
  const abs = Math.abs(tzOffsetMinutes)
  const offsetHours = pad(Math.floor(abs / 60))
  const offsetMins = pad(abs % 60)
  return `${local.getFullYear()}-${pad(local.getMonth() + 1)}-${pad(local.getDate())}T${pad(local.getHours())}:${pad(local.getMinutes())}:00${sign}${offsetHours}:${offsetMins}`
}

function addDays(date: Date, days: number) {
  const next = new Date(date)
  next.setDate(next.getDate() + days)
  return next
}

type ScheduleSelection = {
  lane: Lane
  plannedStartAt: string
  plannedEndAt: string
  startLabel: string
  endLabel: string
}

type DragPlacement = {
  laneIndex: number
  startSlot: number
  span: number
}

type BookingPopoverState = {
  shipment: InboundShipment
  lane: Lane
  startLabel: string
  endLabel: string
  startSlot: number
  span: number
  anchor?: {
    x: number
    y: number
    placement: 'below' | 'above'
  }
}

type ShipmentDetailsUpdate = {
  reference: string | null
  client_id: string | null
  indicative_quantity: number | null
}

const POPOVER_HEIGHT_ESTIMATE = 420
const POPOVER_HALF_WIDTH = 128

function popoverAnchorFromRect(rect: DOMRect) {
  const viewportHeight = typeof window !== 'undefined' ? window.innerHeight : 0
  const viewportWidth = typeof window !== 'undefined' ? window.innerWidth : 0
  const wouldOverflowBelow = viewportHeight > 0 && rect.bottom + 10 + POPOVER_HEIGHT_ESTIMATE > viewportHeight
  const placement: 'below' | 'above' =
    wouldOverflowBelow && rect.top - 10 - POPOVER_HEIGHT_ESTIMATE > 0 ? 'above' : 'below'
  const y = placement === 'above' ? rect.top - 10 : rect.bottom + 10
  const clampedX =
    viewportWidth > 0
      ? clamp(rect.left + rect.width / 2, POPOVER_HALF_WIDTH + 8, viewportWidth - POPOVER_HALF_WIDTH - 8)
      : rect.left + rect.width / 2
  return { x: clampedX, y, placement }
}

type MoveState = {
  shipment: InboundShipment
  span: number
}

type DragCreateState = {
  lane: Lane
  startSlot: number
  endSlot: number
}

export function enqueueShipmentScheduleUpdate<T>(
  queues: Map<string, Promise<unknown>>,
  shipmentId: string,
  update: () => Promise<T>
): Promise<T> {
  const previous = queues.get(shipmentId) || Promise.resolve()
  const current = previous.catch(() => undefined).then(update)
  queues.set(shipmentId, current)
  void current
    .finally(() => {
      if (queues.get(shipmentId) === current) queues.delete(shipmentId)
    })
    .catch(() => undefined)
  return current
}

function buildScheduleSelection({
  lane,
  date,
  dayStart,
  dayEnd,
  slotIndex,
  defaultDurationMinutes,
}: {
  lane: Lane
  date: Date
  dayStart: number
  dayEnd: number
  slotIndex: number
  defaultDurationMinutes: number
}): ScheduleSelection {
  const startHour = dayStart + slotIndex / 4
  const endHour = Math.min(dayEnd, startHour + defaultDurationMinutes / 60)
  return {
    lane,
    plannedStartAt: localDateTimeValue(date, startHour),
    plannedEndAt: localDateTimeValue(date, endHour),
    startLabel: formatTimeLabel(startHour),
    endLabel: formatTimeLabel(endHour),
  }
}

function normalizeStatusOptions(statuses?: InboundScheduleStatusConfig[]) {
  const configured = Array.isArray(statuses)
    ? statuses
        .map(status => ({
          value: String(status?.value || '').trim(),
          label: String(status?.label || status?.value || '').trim(),
          color: (status?.color || 'slate') as InboundScheduleStatusColor,
        }))
        .filter(status => status.value)
    : []
  return configured.length ? configured : DEFAULT_STATUS_OPTIONS
}

function shipmentStatusClasses(
  status?: string | null,
  statusOptions: InboundScheduleStatusConfig[] = DEFAULT_STATUS_OPTIONS
) {
  const normalized = String(status || '').toUpperCase()
  const configured = statusOptions.find(option => String(option.value || '').toUpperCase() === normalized)
  if (configured?.color && STATUS_COLOR_CLASSES[configured.color]) return STATUS_COLOR_CLASSES[configured.color]
  if (normalized.includes('ARRIVED')) return 'border-sky-200 bg-sky-50/90 text-sky-950'
  if (normalized.includes('RECEIV')) return 'border-indigo-200 bg-indigo-50/95 text-indigo-950'
  if (normalized.includes('RISK') || normalized.includes('HOLD')) return 'border-red-200 bg-red-50/95 text-red-950'
  if (normalized.includes('DUE')) return 'border-amber-200 bg-amber-50/95 text-amber-950'
  return 'border-slate-200 bg-white text-slate-900'
}

function shipmentTitle(shipment: InboundShipment) {
  return shipment.reference?.trim() || 'No reference'
}

function shipmentSubtitle(shipment: InboundShipment) {
  return [shipment.type, shipment.client_id, shipment.status].filter(Boolean).join(' · ')
}

function laneIdForShipment(shipment: InboundShipment, slotIds: Set<string>) {
  const slotId = shipment.receiving_slot_id
  return slotId && slotIds.has(slotId) ? slotId : UNASSIGNED_LANE_ID
}

function shipmentGridPlacement(shipment: InboundShipment, dayStart: number, quarterHourSlots: number) {
  const start = new Date(String(shipment.planned_start_at))
  const end = shipment.planned_end_at
    ? new Date(String(shipment.planned_end_at))
    : new Date(start.getTime() + 60 * 60 * 1000)
  const startHours = start.getHours() + start.getMinutes() / 60
  const endHours = end.getHours() + end.getMinutes() / 60
  const rawStartSlot = Math.round((startHours - dayStart) * 4)
  const rawSpan = Math.round((endHours - startHours) * 4)
  const startSlot = clamp(rawStartSlot, 0, quarterHourSlots - 1)
  const span = clamp(rawSpan || 4, 1, quarterHourSlots - startSlot)
  return { startSlot, span }
}

export function horizontalBookingGridStyle(placement: Pick<DragPlacement, 'startSlot' | 'span'>): React.CSSProperties {
  return {
    gridColumn: `${placement.startSlot + 1} / span ${placement.span}`,
    gridRow: 1,
  }
}

function scheduleFieldsForPlacement(date: Date, lane: Lane, dayStart: number, startSlot: number, span: number) {
  const startHour = dayStart + startSlot / 4
  const endHour = dayStart + (startSlot + span) / 4
  return {
    planned_start_at: localIsoWithOffset(date, startHour),
    planned_end_at: localIsoWithOffset(date, endHour),
    receiving_slot_id: lane.slot?.id || null,
  }
}

function hasScheduleConflict({
  shipments,
  candidateShipmentId,
  lane,
  startSlot,
  span,
  dayStart,
  quarterHourSlots,
}: {
  shipments: InboundShipment[]
  candidateShipmentId?: string
  lane: Lane
  startSlot: number
  span: number
  dayStart: number
  quarterHourSlots: number
}) {
  if (!lane.slot) return null
  const endSlot = startSlot + span
  return (
    shipments.find(shipment => {
      if (candidateShipmentId && shipment.id === candidateShipmentId) return false
      const status = String(shipment.status || '').toUpperCase()
      if (CLOSED_STATUSES.has(status)) return false
      if (shipment.receiving_slot_id !== lane.slot?.id) return false
      if (!shipment.planned_start_at) return false
      const placement = shipmentGridPlacement(shipment, dayStart, quarterHourSlots)
      const otherStart = placement.startSlot
      const otherEnd = placement.startSlot + placement.span
      return otherStart < endSlot && otherEnd > startSlot
    }) || null
  )
}

function BookingCard({
  shipment,
  quantityUnitLabel,
  statusOptions,
}: {
  shipment: InboundShipment
  quantityUnitLabel: string
  statusOptions?: InboundScheduleStatusConfig[]
}) {
  return (
    <div
      data-booking-card
      className={cls(
        'h-full border rounded-md shadow-sm overflow-hidden flex flex-col justify-center p-1.5',
        shipmentStatusClasses(shipment.status, statusOptions)
      )}
    >
      <div className="min-w-0">
        <div className="text-sm leading-tight font-semibold truncate">{shipmentTitle(shipment)}</div>
        <div className="mt-0.5 text-[10px] leading-tight text-slate-500 truncate">
          {shipmentSubtitle(shipment) || 'Inbound shipment'}
        </div>
      </div>
      {shipment.indicative_quantity != null && (
        <div className="mt-1 text-[10px] leading-tight text-slate-600">
          <span className="flex items-center gap-1 min-w-0">
            <Package className="h-3 w-3" />
            {shipment.indicative_quantity} {quantityUnitLabel}
          </span>
        </div>
      )}
    </div>
  )
}

function EmptyState() {
  return (
    <div className="bg-white border border-slate-200 rounded-lg shadow-sm p-8 text-center text-sm text-slate-500">
      No scheduled inbound shipments for this day.
    </div>
  )
}

function BookingPopover({
  popover,
  clients,
  quantityUnitLabel,
  statusOptions,
  shipmentLink,
  urlParams,
  onClose,
  onStartMove,
  onSaveDuration,
  onSaveStatus,
  onSaveDetails,
}: {
  popover: BookingPopoverState
  clients: ClientSummary[]
  quantityUnitLabel: string
  statusOptions: InboundScheduleStatusConfig[]
  shipmentLink?: any
  urlParams?: URLSearchParams
  onClose: () => void
  onStartMove: () => void
  onSaveDuration: (minutes: number) => void
  onSaveStatus: (status: string) => void
  onSaveDetails: (details: ShipmentDetailsUpdate) => void
}) {
  const initialDuration = placementDurationMinutes(popover.span)
  const initialStatus = String(popover.shipment.status || statusOptions[0]?.value || 'OPEN')
  const initialReference = String(popover.shipment.reference || '')
  const initialClientId = String(popover.shipment.client_id || '')
  const initialQuantity =
    popover.shipment.indicative_quantity == null ? '' : String(popover.shipment.indicative_quantity)
  const [durationText, setDurationText] = useState(String(initialDuration))
  const [status, setStatus] = useState(initialStatus)
  const [reference, setReference] = useState(initialReference)
  const [clientId, setClientId] = useState(initialClientId)
  const [quantityText, setQuantityText] = useState(initialQuantity)
  const [isEditingReference, setIsEditingReference] = useState(false)
  const [isEditingClientId, setIsEditingClientId] = useState(false)
  const [isEditingQuantity, setIsEditingQuantity] = useState(false)
  const href = shipmentLink ? buildLinkHref(shipmentLink, popover.shipment, urlParams) : null
  const parsedDuration = Number(durationText)
  const durationDirty =
    Number.isFinite(parsedDuration) &&
    parsedDuration > 0 &&
    Math.round(parsedDuration / QUARTER_HOUR_MINUTES) !== popover.span
  const statusDirty = status !== initialStatus
  const normalizedQuantityText = quantityText.trim()
  const parsedQuantity = normalizedQuantityText === '' ? null : Number(normalizedQuantityText)
  const quantityValid = parsedQuantity === null || (Number.isInteger(parsedQuantity) && parsedQuantity >= 0)
  const currentDetails = (): ShipmentDetailsUpdate => ({
    reference: reference.trim() || null,
    client_id: clientId.trim() || null,
    indicative_quantity: parsedQuantity,
  })
  const saveDetails = () => {
    if (!quantityValid) return
    onSaveDetails(currentDetails())
  }

  return (
    <>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          {isEditingReference ? (
            <div className="flex items-center gap-1">
              <input
                type="text"
                autoFocus
                value={reference}
                onChange={e => setReference(e.target.value)}
                className="w-full rounded border border-slate-200 px-2 py-0.5 text-sm font-semibold"
                onKeyDown={e => {
                  if (e.key === 'Enter') {
                    saveDetails()
                    setIsEditingReference(false)
                  } else if (e.key === 'Escape') {
                    setReference(initialReference)
                    setIsEditingReference(false)
                  }
                }}
              />
              <button
                onClick={() => {
                  saveDetails()
                  setIsEditingReference(false)
                }}
                className="rounded p-1 text-green-600 hover:bg-green-50"
              >
                <Check className="h-4 w-4" />
              </button>
              <button
                onClick={() => {
                  setReference(initialReference)
                  setIsEditingReference(false)
                }}
                className="rounded p-1 text-slate-400 hover:bg-slate-50"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          ) : (
            <div className="group flex items-center gap-2">
              <div className="font-semibold text-slate-900 truncate">{shipmentTitle(popover.shipment)}</div>
              <button
                onClick={() => setIsEditingReference(true)}
                className="opacity-0 group-hover:opacity-100 rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition-opacity"
              >
                <Pencil className="h-3 w-3" />
              </button>
            </div>
          )}
          <div className="mt-1 text-xs text-slate-500 truncate">
            {shipmentSubtitle(popover.shipment) || 'Inbound shipment'}
          </div>
        </div>
        <button
          type="button"
          className="rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
          aria-label="Close booking popover"
          onClick={onClose}
        >
          <X className="h-4 w-4" />
        </button>
      </div>
      <div className="mt-3 space-y-1 text-xs">
        <div>
          <span className="font-medium text-slate-600">Slot:</span> {popover.lane.name}
        </div>
        <div>
          <span className="font-medium text-slate-600">Time:</span> {popover.startLabel}–{popover.endLabel}
        </div>
        <div className="flex items-center gap-2">
          <span className="font-medium text-slate-600">Quantity:</span>
          {isEditingQuantity ? (
            <div className="flex items-center gap-1 flex-1">
              <input
                type="number"
                autoFocus
                min={0}
                step={1}
                value={quantityText}
                onChange={e => setQuantityText(e.target.value)}
                className={cls(
                  'w-16 rounded border px-1 py-0.5 text-xs',
                  quantityValid ? 'border-slate-200' : 'border-red-300'
                )}
                onKeyDown={e => {
                  if (e.key === 'Enter' && quantityValid) {
                    saveDetails()
                    setIsEditingQuantity(false)
                  } else if (e.key === 'Escape') {
                    setQuantityText(initialQuantity)
                    setIsEditingQuantity(false)
                  }
                }}
              />
              <span className="text-slate-500">{quantityUnitLabel}</span>
              <button
                onClick={() => {
                  saveDetails()
                  setIsEditingQuantity(false)
                }}
                disabled={!quantityValid}
                className="rounded p-0.5 text-green-600 hover:bg-green-50 disabled:text-slate-300 disabled:hover:bg-transparent"
              >
                <Check className="h-3.5 w-3.5" />
              </button>
              <button
                onClick={() => {
                  setQuantityText(initialQuantity)
                  setIsEditingQuantity(false)
                }}
                className="rounded p-0.5 text-slate-400 hover:bg-slate-50"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          ) : (
            <div className="group flex items-center gap-1.5">
              <span>
                {popover.shipment.indicative_quantity ?? 'None'}
                {popover.shipment.indicative_quantity != null ? ` ${quantityUnitLabel}` : ''}
              </span>
              <button
                onClick={() => setIsEditingQuantity(true)}
                className="opacity-0 group-hover:opacity-100 rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition-opacity"
              >
                <Pencil className="h-3 w-3" />
              </button>
            </div>
          )}
        </div>
        <div className="flex items-center gap-2">
          <span className="font-medium text-slate-600">Client:</span>
          {isEditingClientId ? (
            <div className="flex items-center gap-1 flex-1">
              <select
                autoFocus
                value={clientId}
                onChange={e => setClientId(e.target.value)}
                className="flex-1 rounded border border-slate-200 px-1 py-0.5 text-xs"
                onKeyDown={e => {
                  if (e.key === 'Enter') {
                    saveDetails()
                    setIsEditingClientId(false)
                  } else if (e.key === 'Escape') {
                    setClientId(initialClientId)
                    setIsEditingClientId(false)
                  }
                }}
              >
                <option value="">None</option>
                {clients.map(c => (
                  <option key={c.id} value={c.id}>
                    {c.name || c.id}
                  </option>
                ))}
              </select>
              <button
                onClick={() => {
                  saveDetails()
                  setIsEditingClientId(false)
                }}
                className="rounded p-0.5 text-green-600 hover:bg-green-50"
              >
                <Check className="h-3.5 w-3.5" />
              </button>
              <button
                onClick={() => {
                  setClientId(initialClientId)
                  setIsEditingClientId(false)
                }}
                className="rounded p-0.5 text-slate-400 hover:bg-slate-50"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          ) : (
            <div className="group flex items-center gap-1.5">
              <span>{popover.shipment.client_id || 'None'}</span>
              <button
                onClick={() => setIsEditingClientId(true)}
                className="opacity-0 group-hover:opacity-100 rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition-opacity"
              >
                <Pencil className="h-3 w-3" />
              </button>
            </div>
          )}
        </div>
      </div>
      <button
        type="button"
        className="mt-3 w-full rounded border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-medium text-indigo-800 hover:bg-indigo-100"
        onClick={onStartMove}
      >
        Move to a different slot/time
      </button>
      <div className="mt-3 grid grid-cols-[1fr_auto] items-end gap-2">
        <label className="text-xs text-slate-600">
          Duration (minutes)
          <input
            type="number"
            min={QUARTER_HOUR_MINUTES}
            step={QUARTER_HOUR_MINUTES}
            value={durationText}
            onChange={event => setDurationText(event.target.value)}
            className="mt-1 w-full rounded border border-slate-200 px-2 py-1 text-sm"
          />
        </label>
        <button
          type="button"
          className="rounded bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:bg-indigo-300"
          disabled={!durationDirty}
          onClick={() => onSaveDuration(parsedDuration)}
        >
          Save
        </button>
      </div>
      <div className="mt-3 grid grid-cols-[1fr_auto] items-end gap-2">
        <label className="text-xs text-slate-600">
          Status
          <select
            value={status}
            onChange={event => setStatus(event.target.value)}
            className="mt-1 w-full rounded border border-slate-200 px-2 py-1 text-sm"
          >
            {statusOptions.map(option => (
              <option key={option.value} value={option.value}>
                {option.label || option.value}
              </option>
            ))}
            {!statusOptions.some(option => option.value === initialStatus) && (
              <option value={initialStatus}>{initialStatus}</option>
            )}
          </select>
        </label>
        <button
          type="button"
          className="rounded bg-slate-800 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-900 disabled:bg-slate-400"
          disabled={!statusDirty}
          onClick={() => onSaveStatus(status)}
        >
          Save
        </button>
      </div>
      {href && href !== '#' && (
        <a
          href={href}
          className="mt-3 inline-flex items-center text-xs font-medium text-indigo-600 hover:text-indigo-700"
          onClick={event => event.stopPropagation()}
        >
          Open shipment
        </a>
      )}
    </>
  )
}

function HorizontalPlanner({
  lanes,
  shipments,
  clients,
  hours,
  dayStart,
  quarterHourSlots,
  quantityUnitLabel,
  shipmentLink,
  urlParams,
  date,
  dayEnd,
  defaultDurationMinutes,
  onSelectSlot,
  onRescheduleShipment,
  onUpdateShipmentStatus,
  onUpdateShipmentDetails,
  statusOptions,
  moveState,
  onStartMove,
  onMoveTarget,
}: {
  lanes: Lane[]
  shipments: InboundShipment[]
  clients: ClientSummary[]
  hours: number[]
  dayStart: number
  quarterHourSlots: number
  quantityUnitLabel: string
  shipmentLink?: any
  urlParams?: URLSearchParams
  date: Date
  dayEnd: number
  defaultDurationMinutes: number
  onSelectSlot: (selection: ScheduleSelection) => void
  onRescheduleShipment: (shipment: InboundShipment, lane: Lane, startSlot: number, span: number) => void
  onUpdateShipmentStatus: (shipment: InboundShipment, status: string) => void
  onUpdateShipmentDetails: (shipment: InboundShipment, details: ShipmentDetailsUpdate) => void
  statusOptions: InboundScheduleStatusConfig[]
  moveState: MoveState | null
  onStartMove: (shipment: InboundShipment, span: number) => void
  onMoveTarget: (lane: Lane, slotIndex: number) => void
}) {
  const slotIds = useMemo(() => new Set(lanes.filter(lane => lane.slot).map(lane => lane.id)), [lanes])
  const shipmentsByLane = useMemo(() => {
    return lanes.map(lane => ({
      lane,
      shipments: shipments.filter(shipment => laneIdForShipment(shipment, slotIds) === lane.id),
    }))
  }, [lanes, shipments, slotIds])
  const [popover, setPopover] = useState<BookingPopoverState | null>(null)
  const [createDrag, setCreateDrag] = useState<DragCreateState | null>(null)
  const suppressNextClickRef = useRef(false)

  useEffect(() => {
    if (moveState) setPopover(null)
  }, [moveState])

  const selectionForRange = (lane: Lane, startSlot: number, endSlot: number) => {
    const normalizedStart = Math.min(startSlot, endSlot)
    const normalizedEnd = Math.max(startSlot, endSlot) + 1
    const startHour = dayStart + normalizedStart / 4
    const endHour = Math.min(dayEnd, dayStart + normalizedEnd / 4)
    return {
      lane,
      plannedStartAt: localDateTimeValue(date, startHour),
      plannedEndAt: localDateTimeValue(date, endHour),
      startLabel: formatTimeLabel(startHour),
      endLabel: formatTimeLabel(endHour),
    }
  }

  const beginCreateDrag = (event: React.PointerEvent<HTMLDivElement>, lane: Lane) => {
    if (event.button !== 0 || (event.target as HTMLElement).closest('[data-booking-card]') || moveState) return
    const rect = event.currentTarget.getBoundingClientRect()
    if (rect.width <= 0) return
    const slot = clamp(
      Math.floor(((event.clientX - rect.left) / rect.width) * quarterHourSlots),
      0,
      quarterHourSlots - 1
    )
    setCreateDrag({ lane, startSlot: slot, endSlot: slot })

    const updateCreateDrag = (pointerEvent: PointerEvent) => {
      const nextSlot = clamp(
        Math.floor(((pointerEvent.clientX - rect.left) / rect.width) * quarterHourSlots),
        0,
        quarterHourSlots - 1
      )
      setCreateDrag(current => (current ? { ...current, endSlot: nextSlot } : current))
      if (Math.abs(nextSlot - slot) > 0) suppressNextClickRef.current = true
    }

    const finishCreateDrag = (pointerEvent: PointerEvent) => {
      window.removeEventListener('pointermove', updateCreateDrag)
      const endSlot = clamp(
        Math.floor(((pointerEvent.clientX - rect.left) / rect.width) * quarterHourSlots),
        0,
        quarterHourSlots - 1
      )
      setCreateDrag(null)
      if (Math.abs(endSlot - slot) > 0) {
        suppressNextClickRef.current = true
        const normalizedStart = Math.min(slot, endSlot)
        const normalizedEnd = Math.max(slot, endSlot) + 1
        const conflict = hasScheduleConflict({
          shipments,
          lane,
          startSlot: normalizedStart,
          span: normalizedEnd - normalizedStart,
          dayStart,
          quarterHourSlots,
        })
        if (conflict) return
        onSelectSlot(selectionForRange(lane, slot, endSlot))
      }
    }
    const cancelCreateDrag = () => {
      window.removeEventListener('pointermove', updateCreateDrag)
      setCreateDrag(null)
    }

    window.addEventListener('pointermove', updateCreateDrag)
    window.addEventListener('pointerup', finishCreateDrag, { once: true })
    window.addEventListener('pointercancel', cancelCreateDrag, { once: true })
  }

  return (
    <div className="bg-white border border-slate-200 rounded-lg shadow-sm overflow-hidden">
      <div className="grid grid-cols-[112px_minmax(1320px,1fr)] border-b border-slate-200 bg-slate-50 text-xs font-semibold text-slate-600">
        <div className="px-4 py-3 border-r border-slate-200">Slot</div>
        <div className="grid" style={{ gridTemplateColumns: `repeat(${hours.length}, minmax(72px, 1fr))` }}>
          {hours.map(hour => (
            <div key={hour} className="px-3 py-3 border-r border-slate-200 last:border-r-0">
              {formatHour(hour)}
            </div>
          ))}
        </div>
      </div>
      <div className="max-h-[calc(100vh-220px)] overflow-auto scroll-pb-28">
        <div className="min-w-[1432px]">
          {shipmentsByLane.map(({ lane, shipments: laneShipments }) => (
            <div key={lane.id} className="grid grid-cols-[112px_1fr] h-16 border-b border-slate-100 last:border-b-0">
              <div className="border-r border-slate-200 bg-slate-50/70 px-4 py-1.5 flex flex-col justify-center">
                <div className="text-sm font-semibold text-slate-800 truncate">{lane.name}</div>
                <div className="text-[10px] text-slate-500 mt-0.5">
                  {laneShipments.length || 'No'} shipment{laneShipments.length === 1 ? '' : 's'}
                </div>
              </div>
              <div
                className="relative cursor-crosshair"
                data-horizontal-timeline
                onPointerDown={event => beginCreateDrag(event, lane)}
                onClick={event => {
                  if (suppressNextClickRef.current) {
                    suppressNextClickRef.current = false
                    return
                  }
                  if ((event.target as HTMLElement).closest('[data-booking-card]')) return
                  const rect = event.currentTarget.getBoundingClientRect()
                  if (rect.width <= 0) return
                  const rawSlot = Math.floor(((event.clientX - rect.left) / rect.width) * quarterHourSlots)
                  const slotIndex = Math.max(0, Math.min(quarterHourSlots - 1, rawSlot))
                  if (moveState) {
                    onMoveTarget(lane, slotIndex)
                    return
                  }
                  onSelectSlot(
                    buildScheduleSelection({ lane, date, dayStart, dayEnd, slotIndex, defaultDurationMinutes })
                  )
                }}
              >
                <div className="absolute inset-0 grid" style={{ gridTemplateColumns: `repeat(${hours.length}, 1fr)` }}>
                  {hours.map(hour => (
                    <div key={hour} className="border-r border-slate-100 last:border-r-0" />
                  ))}
                </div>
                <div
                  className="absolute inset-0 grid"
                  style={{ gridTemplateColumns: `repeat(${quarterHourSlots}, minmax(0, 1fr))` }}
                >
                  {Array.from({ length: quarterHourSlots }).map((_, slot) => (
                    <div
                      key={slot}
                      className={cls(
                        'border-r last:border-r-0 hover:bg-indigo-50/40',
                        slot % 4 === 3 ? 'border-slate-100' : 'border-slate-50'
                      )}
                    />
                  ))}
                </div>
                <div
                  className="absolute inset-0 grid"
                  style={{ gridTemplateColumns: `repeat(${quarterHourSlots}, minmax(0, 1fr))` }}
                >
                  {laneShipments.map(shipment => {
                    const placement = shipmentGridPlacement(shipment, dayStart, quarterHourSlots)
                    const startLabel = formatTimeLabel(dayStart + placement.startSlot / 4)
                    const endLabel = formatTimeLabel(dayStart + (placement.startSlot + placement.span) / 4)
                    const isPopoverOpen = popover?.shipment.id === shipment.id
                    return (
                      <div
                        key={shipment.id}
                        data-shipment-id={shipment.id}
                        data-lane-id={lane.id}
                        data-start-slot={placement.startSlot}
                        className={cls('h-full pt-0.5 pb-1.5 pr-2', isPopoverOpen && 'z-20')}
                        style={horizontalBookingGridStyle(placement)}
                      >
                        <div
                          data-booking-card
                          className="relative h-full rounded-md"
                          onClick={event => {
                            event.preventDefault()
                            event.stopPropagation()
                            if (suppressNextClickRef.current) {
                              suppressNextClickRef.current = false
                              return
                            }
                            if (moveState) return
                            const rect = event.currentTarget.getBoundingClientRect()
                            setPopover(current =>
                              current?.shipment.id === shipment.id
                                ? null
                                : {
                                    shipment,
                                    lane,
                                    startLabel,
                                    endLabel,
                                    startSlot: placement.startSlot,
                                    span: placement.span,
                                    anchor: popoverAnchorFromRect(rect),
                                  }
                            )
                          }}
                          title={
                            moveState
                              ? 'In move mode - click a free area to place this booking'
                              : 'Click for booking actions'
                          }
                        >
                          <BookingCard
                            shipment={shipment}
                            quantityUnitLabel={quantityUnitLabel}
                            statusOptions={statusOptions}
                          />
                        </div>
                      </div>
                    )
                  })}
                </div>
                {createDrag?.lane.id === lane.id && (
                  <div
                    className="absolute inset-y-1 rounded-md border border-indigo-300 bg-indigo-100/50"
                    style={{
                      left: `${(Math.min(createDrag.startSlot, createDrag.endSlot) / quarterHourSlots) * 100}%`,
                      width: `${((Math.abs(createDrag.endSlot - createDrag.startSlot) + 1) / quarterHourSlots) * 100}%`,
                    }}
                  />
                )}
              </div>
            </div>
          ))}
        </div>
      </div>
      {popover?.anchor && (
        <div
          className={cls(
            'fixed z-[80] w-64 -translate-x-1/2 rounded-lg border border-slate-200 bg-white p-3 text-sm text-slate-700 shadow-xl',
            popover.anchor.placement === 'above' && '-translate-y-full'
          )}
          style={{ left: popover.anchor.x, top: popover.anchor.y }}
          role="dialog"
          aria-label={`Booking details for ${shipmentTitle(popover.shipment)}`}
          onClick={event => event.stopPropagation()}
        >
          <div
            className={cls(
              'absolute left-1/2 h-3 w-3 -translate-x-1/2 rotate-45 bg-white',
              popover.anchor.placement === 'above'
                ? '-bottom-1.5 border-b border-r border-slate-200'
                : '-top-1.5 border-l border-t border-slate-200'
            )}
          />
          <BookingPopover
            popover={popover}
            clients={clients}
            quantityUnitLabel={quantityUnitLabel}
            statusOptions={statusOptions}
            shipmentLink={shipmentLink}
            urlParams={urlParams}
            onClose={() => setPopover(null)}
            onStartMove={() => {
              onStartMove(popover.shipment, popover.span)
              setPopover(null)
            }}
            onSaveDuration={minutes => {
              const span = clamp(Math.round(minutes / QUARTER_HOUR_MINUTES), 1, quarterHourSlots - popover.startSlot)
              if (span === popover.span) {
                setPopover(null)
                return
              }
              onRescheduleShipment(popover.shipment, popover.lane, popover.startSlot, span)
              setPopover(null)
            }}
            onSaveStatus={status => {
              if (String(popover.shipment.status || '') !== status) {
                onUpdateShipmentStatus(popover.shipment, status)
              }
              setPopover(null)
            }}
            onSaveDetails={details => {
              onUpdateShipmentDetails(popover.shipment, details)
              setPopover(null)
            }}
          />
        </div>
      )}
    </div>
  )
}

function DiaryPlanner({
  lanes,
  shipments,
  clients,
  hours,
  dayStart,
  quarterHourSlots,
  quantityUnitLabel,
  shipmentLink,
  urlParams,
  date,
  dayEnd,
  defaultDurationMinutes,
  onSelectSlot,
  onRescheduleShipment,
  onUpdateShipmentStatus,
  onUpdateShipmentDetails,
  statusOptions,
  moveState,
  onStartMove,
  onMoveTarget,
}: {
  lanes: Lane[]
  shipments: InboundShipment[]
  clients: ClientSummary[]
  hours: number[]
  dayStart: number
  quarterHourSlots: number
  quantityUnitLabel: string
  shipmentLink?: any
  urlParams?: URLSearchParams
  date: Date
  dayEnd: number
  defaultDurationMinutes: number
  onSelectSlot: (selection: ScheduleSelection) => void
  onRescheduleShipment: (shipment: InboundShipment, lane: Lane, startSlot: number, span: number) => void
  onUpdateShipmentStatus: (shipment: InboundShipment, status: string) => void
  onUpdateShipmentDetails: (shipment: InboundShipment, details: ShipmentDetailsUpdate) => void
  statusOptions: InboundScheduleStatusConfig[]
  moveState: MoveState | null
  onStartMove: (shipment: InboundShipment, span: number) => void
  onMoveTarget: (lane: Lane, slotIndex: number) => void
}) {
  const slotIds = useMemo(() => new Set(lanes.filter(lane => lane.slot).map(lane => lane.id)), [lanes])
  const [popover, setPopover] = useState<BookingPopoverState | null>(null)
  const [createDrag, setCreateDrag] = useState<DragCreateState | null>(null)
  const suppressNextClickRef = useRef(false)

  useEffect(() => {
    if (moveState) setPopover(null)
  }, [moveState])

  const selectionForRange = (lane: Lane, startSlot: number, endSlot: number) => {
    const normalizedStart = Math.min(startSlot, endSlot)
    const normalizedEnd = Math.max(startSlot, endSlot) + 1
    const startHour = dayStart + normalizedStart / 4
    const endHour = Math.min(dayEnd, dayStart + normalizedEnd / 4)
    return {
      lane,
      plannedStartAt: localDateTimeValue(date, startHour),
      plannedEndAt: localDateTimeValue(date, endHour),
      startLabel: formatTimeLabel(startHour),
      endLabel: formatTimeLabel(endHour),
    }
  }

  const beginCreateDrag = (event: React.PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0 || (event.target as HTMLElement).closest('[data-booking-card]') || moveState) return
    const rect = event.currentTarget.getBoundingClientRect()
    if (rect.width <= 0 || rect.height <= 0) return
    const laneIndex = clamp(Math.floor(((event.clientX - rect.left) / rect.width) * lanes.length), 0, lanes.length - 1)
    const lane = lanes[laneIndex]
    const startSlot = clamp(Math.floor((event.clientY - rect.top) / DIARY_ROW_HEIGHT_PIXELS), 0, quarterHourSlots - 1)
    setCreateDrag({ lane, startSlot, endSlot: startSlot })

    const updateCreateDrag = (pointerEvent: PointerEvent) => {
      const endSlot = clamp(
        Math.floor((pointerEvent.clientY - rect.top) / DIARY_ROW_HEIGHT_PIXELS),
        0,
        quarterHourSlots - 1
      )
      setCreateDrag(current => (current ? { ...current, endSlot } : current))
      if (Math.abs(endSlot - startSlot) > 0) suppressNextClickRef.current = true
    }

    const finishCreateDrag = (pointerEvent: PointerEvent) => {
      window.removeEventListener('pointermove', updateCreateDrag)
      const endSlot = clamp(
        Math.floor((pointerEvent.clientY - rect.top) / DIARY_ROW_HEIGHT_PIXELS),
        0,
        quarterHourSlots - 1
      )
      setCreateDrag(null)
      if (Math.abs(endSlot - startSlot) > 0) {
        suppressNextClickRef.current = true
        const normalizedStart = Math.min(startSlot, endSlot)
        const normalizedEnd = Math.max(startSlot, endSlot) + 1
        const conflict = hasScheduleConflict({
          shipments,
          lane,
          startSlot: normalizedStart,
          span: normalizedEnd - normalizedStart,
          dayStart,
          quarterHourSlots,
        })
        if (conflict) return
        onSelectSlot(selectionForRange(lane, startSlot, endSlot))
      }
    }
    const cancelCreateDrag = () => {
      window.removeEventListener('pointermove', updateCreateDrag)
      setCreateDrag(null)
    }

    window.addEventListener('pointermove', updateCreateDrag)
    window.addEventListener('pointerup', finishCreateDrag, { once: true })
    window.addEventListener('pointercancel', cancelCreateDrag, { once: true })
  }

  return (
    <div className="bg-white border border-slate-200 rounded-lg shadow-sm overflow-hidden">
      <div className="max-h-[calc(100vh-220px)] overflow-auto scroll-pb-28">
        <div style={{ minWidth: `${112 + lanes.length * 132}px` }}>
          <div
            className="grid border-b border-slate-200 bg-slate-50 text-xs font-semibold text-slate-600"
            style={{ gridTemplateColumns: `112px repeat(${lanes.length}, minmax(132px, 1fr))` }}
          >
            <div className="px-4 py-3 border-r border-slate-200">Time</div>
            {lanes.map(lane => (
              <div key={lane.id} className="px-3 py-3 border-r border-slate-200 last:border-r-0 truncate">
                {lane.name}
              </div>
            ))}
          </div>
          <div className="grid grid-cols-[112px_1fr]">
            <div className="bg-slate-50/70 border-r border-slate-200">
              {hours.map(hour => (
                <div
                  key={hour}
                  className="h-16 px-4 py-1.5 border-b border-slate-100 text-xs font-semibold text-slate-500 flex items-start"
                >
                  {formatHour(hour)}
                </div>
              ))}
            </div>
            <div
              className="relative cursor-crosshair"
              data-diary-grid
              onPointerDown={beginCreateDrag}
              onClick={event => {
                if (suppressNextClickRef.current) {
                  suppressNextClickRef.current = false
                  return
                }
                if ((event.target as HTMLElement).closest('[data-booking-card]')) return
                const rect = event.currentTarget.getBoundingClientRect()
                if (rect.width <= 0 || rect.height <= 0) return
                const rawLane = Math.floor(((event.clientX - rect.left) / rect.width) * lanes.length)
                const rawSlot = Math.floor((event.clientY - rect.top) / DIARY_ROW_HEIGHT_PIXELS)
                const laneIndex = Math.max(0, Math.min(lanes.length - 1, rawLane))
                const slotIndex = Math.max(0, Math.min(quarterHourSlots - 1, rawSlot))
                if (moveState) {
                  onMoveTarget(lanes[laneIndex], slotIndex)
                  return
                }
                onSelectSlot(
                  buildScheduleSelection({
                    lane: lanes[laneIndex],
                    date,
                    dayStart,
                    dayEnd,
                    slotIndex,
                    defaultDurationMinutes,
                  })
                )
              }}
            >
              <div
                className="absolute inset-0 grid"
                style={{ gridTemplateColumns: `repeat(${lanes.length}, minmax(0, 1fr))` }}
              >
                {lanes.map(lane => (
                  <div key={lane.id} className="border-r border-slate-100 last:border-r-0" />
                ))}
              </div>
              <div
                className="absolute inset-0 grid"
                style={{ gridTemplateRows: `repeat(${quarterHourSlots}, ${DIARY_ROW_HEIGHT_PIXELS}px)` }}
              >
                {Array.from({ length: quarterHourSlots }).map((_, slot) => (
                  <div
                    key={slot}
                    className={cls(
                      'border-b last:border-b-0 hover:bg-indigo-50/40',
                      slot % 4 === 3 ? 'border-slate-100' : 'border-slate-50'
                    )}
                  />
                ))}
              </div>
              <div
                className="relative grid"
                style={{
                  gridTemplateColumns: `repeat(${lanes.length}, minmax(0, 1fr))`,
                  gridTemplateRows: `repeat(${quarterHourSlots}, ${DIARY_ROW_HEIGHT_PIXELS}px)`,
                }}
              >
                {shipments.map(shipment => {
                  const laneId = laneIdForShipment(shipment, slotIds)
                  const laneIndex = Math.max(
                    0,
                    lanes.findIndex(lane => lane.id === laneId)
                  )
                  const placement = { laneIndex, ...shipmentGridPlacement(shipment, dayStart, quarterHourSlots) }
                  const placedLane = lanes[placement.laneIndex]
                  const placedStartLabel = formatTimeLabel(dayStart + placement.startSlot / 4)
                  const placedEndLabel = formatTimeLabel(dayStart + (placement.startSlot + placement.span) / 4)
                  const isPopoverOpen = popover?.shipment.id === shipment.id
                  return (
                    <div
                      key={shipment.id}
                      data-booking-card
                      data-shipment-id={shipment.id}
                      data-lane-id={placedLane.id}
                      data-start-slot={placement.startSlot}
                      className={cls('min-h-0 py-1 pl-1 pr-1', isPopoverOpen && 'z-20')}
                      style={{
                        gridColumn: placement.laneIndex + 1,
                        gridRow: `${placement.startSlot + 1} / span ${placement.span}`,
                      }}
                    >
                      <div
                        className="relative h-full rounded-md"
                        onClick={event => {
                          event.preventDefault()
                          event.stopPropagation()
                          if (suppressNextClickRef.current) {
                            suppressNextClickRef.current = false
                            return
                          }
                          if (moveState) return
                          const rect = event.currentTarget.getBoundingClientRect()
                          setPopover(current =>
                            current?.shipment.id === shipment.id
                              ? null
                              : {
                                  shipment,
                                  lane: placedLane,
                                  startLabel: placedStartLabel,
                                  endLabel: placedEndLabel,
                                  startSlot: placement.startSlot,
                                  span: placement.span,
                                  anchor: popoverAnchorFromRect(rect),
                                }
                          )
                        }}
                        title={
                          moveState
                            ? 'In move mode - click a free area to place this booking'
                            : 'Click for booking actions'
                        }
                      >
                        <BookingCard
                          shipment={shipment}
                          quantityUnitLabel={quantityUnitLabel}
                          statusOptions={statusOptions}
                        />
                      </div>
                    </div>
                  )
                })}
                {createDrag && (
                  <div
                    className="pointer-events-none rounded-md border border-indigo-300 bg-indigo-100/50"
                    style={{
                      gridColumn: lanes.findIndex(lane => lane.id === createDrag.lane.id) + 1,
                      gridRow: `${Math.min(createDrag.startSlot, createDrag.endSlot) + 1} / span ${Math.abs(createDrag.endSlot - createDrag.startSlot) + 1}`,
                    }}
                  />
                )}
              </div>
            </div>
          </div>
        </div>
      </div>
      {popover?.anchor && (
        <div
          className={cls(
            'fixed z-[80] w-64 -translate-x-1/2 rounded-lg border border-slate-200 bg-white p-3 text-sm text-slate-700 shadow-xl',
            popover.anchor.placement === 'above' && '-translate-y-full'
          )}
          style={{ left: popover.anchor.x, top: popover.anchor.y }}
          role="dialog"
          aria-label={`Booking details for ${shipmentTitle(popover.shipment)}`}
          onClick={event => event.stopPropagation()}
        >
          <div
            className={cls(
              'absolute left-1/2 h-3 w-3 -translate-x-1/2 rotate-45 bg-white',
              popover.anchor.placement === 'above'
                ? '-bottom-1.5 border-b border-r border-slate-200'
                : '-top-1.5 border-l border-t border-slate-200'
            )}
          />
          <BookingPopover
            popover={popover}
            clients={clients}
            quantityUnitLabel={quantityUnitLabel}
            statusOptions={statusOptions}
            shipmentLink={shipmentLink}
            urlParams={urlParams}
            onClose={() => setPopover(null)}
            onStartMove={() => {
              onStartMove(popover.shipment, popover.span)
              setPopover(null)
            }}
            onSaveDuration={minutes => {
              const span = clamp(Math.round(minutes / QUARTER_HOUR_MINUTES), 1, quarterHourSlots - popover.startSlot)
              if (span === popover.span) {
                setPopover(null)
                return
              }
              onRescheduleShipment(popover.shipment, popover.lane, popover.startSlot, span)
              setPopover(null)
            }}
            onSaveStatus={status => {
              if (String(popover.shipment.status || '') !== status) {
                onUpdateShipmentStatus(popover.shipment, status)
              }
              setPopover(null)
            }}
            onSaveDetails={details => {
              onUpdateShipmentDetails(popover.shipment, details)
              setPopover(null)
            }}
          />
        </div>
      )}
    </div>
  )
}

export default function InboundSchedulePage({ urlParams, pageConfig }: Props) {
  const { openOverlay, refreshToken, dataRefreshToken } = usePageSystem()
  const config = (pageConfig.config || {}) as InboundScheduleConfig
  const defaultView = config.default_view === 'diary' ? 'diary' : 'horizontal'
  const [view, setView] = useState<'horizontal' | 'diary'>(defaultView)
  const [date, setDate] = useState(() => {
    const raw = urlParams?.get('date')
    return raw ? new Date(`${raw}T00:00:00`) : new Date()
  })
  const [slots, setSlots] = useState<ReceivingSlot[]>([])
  const [shipments, setShipments] = useState<InboundShipment[]>([])
  const [clients, setClients] = useState<ClientSummary[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [selection, setSelection] = useState<ScheduleSelection | null>(null)
  const [moveState, setMoveState] = useState<MoveState | null>(null)
  const scheduleMutationVersions = useRef<Map<string, number>>(new Map())
  const scheduleMutationQueues = useRef<Map<string, Promise<unknown>>>(new Map())

  const dayStart = parseTime(config.day_start, 6)
  const dayEnd = parseTime(config.day_end, 18)
  const hours = useMemo(() => {
    const start = Math.floor(dayStart)
    const end = Math.ceil(dayEnd)
    return Array.from({ length: Math.max(1, end - start) }, (_, index) => start + index)
  }, [dayStart, dayEnd])
  const quarterHourSlots = Math.max(4, Math.round((dayEnd - dayStart) * 4))
  const quantityUnitLabel = String(config.quantity_unit_label || 'plt')
  const shipmentLink = config.shipment_link
  const statusOptions = useMemo(() => normalizeStatusOptions(config.statuses), [config.statuses])
  const defaultStatus = String(config.default_status || statusOptions[0]?.value || 'OPEN')
  const clickActions = config.slot_click_actions || {}
  const defaultDurationMinutes = Math.max(QUARTER_HOUR_MINUTES, Number(clickActions.default_duration_minutes || 60))

  const rescheduleShipment = useCallback(
    (shipment: InboundShipment, lane: Lane, startSlot: number, span: number) => {
      const schedule = scheduleFieldsForPlacement(date, lane, dayStart, startSlot, span)
      const conflict = hasScheduleConflict({
        shipments,
        candidateShipmentId: shipment.id,
        lane,
        startSlot,
        span,
        dayStart,
        quarterHourSlots,
      })

      if (conflict) {
        setError(`Receiving slot is already booked by ${shipmentTitle(conflict)}`)
        return
      }

      const previousShipments = shipments
      const currentShipment = shipments.find(item => item.id === shipment.id) || shipment
      const optimisticShipment: InboundShipment = {
        ...currentShipment,
        planned_start_at: schedule.planned_start_at,
        planned_end_at: schedule.planned_end_at,
        receiving_slot_id: schedule.receiving_slot_id,
        receiving_slot: lane.slot,
      }
      setShipments(current => current.map(item => (item.id === shipment.id ? optimisticShipment : item)))
      setError(null)

      const mutationVersion = (scheduleMutationVersions.current.get(shipment.id) || 0) + 1
      scheduleMutationVersions.current.set(shipment.id, mutationVersion)
      const request = enqueueShipmentScheduleUpdate(scheduleMutationQueues.current, shipment.id, () =>
        updateInboundShipmentSchedule(shipment.id, schedule)
      )

      void request
        .then(response => {
          if (scheduleMutationVersions.current.get(shipment.id) !== mutationVersion) return
          setShipments(current => current.map(item => (item.id === shipment.id ? response.data : item)))
        })
        .catch(err => {
          if (scheduleMutationVersions.current.get(shipment.id) !== mutationVersion) return
          setShipments(previousShipments)
          setError(err instanceof Error ? err.message : 'Failed to update inbound shipment schedule')
        })
    },
    [date, dayStart, quarterHourSlots, shipments]
  )

  const updateShipmentStatus = useCallback(async (shipment: InboundShipment, status: string) => {
    let previousShipments: InboundShipment[] | null = null
    setError(null)
    setShipments(current => {
      previousShipments = current
      return current.map(item => (item.id === shipment.id ? { ...item, status } : item))
    })
    try {
      const response = await updateInboundShipmentSchedule(shipment.id, { status })
      setShipments(current => current.map(item => (item.id === shipment.id ? response.data : item)))
    } catch (err) {
      if (previousShipments) setShipments(previousShipments)
      setError(err instanceof Error ? err.message : 'Failed to update inbound shipment status')
    }
  }, [])

  const updateShipmentDetails = useCallback(async (shipment: InboundShipment, details: ShipmentDetailsUpdate) => {
    let previousShipments: InboundShipment[] | null = null
    setError(null)
    setShipments(current => {
      previousShipments = current
      return current.map(item => (item.id === shipment.id ? { ...item, ...details } : item))
    })
    try {
      const response = await updateInboundShipmentSchedule(shipment.id, details)
      setShipments(current => current.map(item => (item.id === shipment.id ? response.data : item)))
    } catch (err) {
      if (previousShipments) setShipments(previousShipments)
      setError(err instanceof Error ? err.message : 'Failed to update inbound shipment details')
    }
  }, [])

  const startMove = useCallback((shipment: InboundShipment, span: number) => {
    setError(null)
    setMoveState({ shipment, span })
  }, [])

  const moveToTarget = useCallback(
    (lane: Lane, slotIndex: number) => {
      if (!moveState) return
      const startSlot = clamp(slotIndex, 0, quarterHourSlots - moveState.span)
      rescheduleShipment(moveState.shipment, lane, startSlot, moveState.span)
      setMoveState(null)
    },
    [moveState, quarterHourSlots, rescheduleShipment]
  )

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      if (selection) setSelection(null)
      else if (moveState) setMoveState(null)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [moveState, selection])

  const openScheduleFlow = (mode: 'new' | 'existing') => {
    if (!selection) return
    const targetPage =
      mode === 'new'
        ? clickActions.new_shipment_page || 'add_scheduled_inbound_shipment'
        : clickActions.link_existing_page || 'schedule_existing_inbound_shipment'
    const params = new URLSearchParams()
    params.set('date', dateKey(date))
    params.set('schedule_date', dateKey(date))
    params.set('planned_start_at', selection.plannedStartAt)
    params.set('planned_end_at', selection.plannedEndAt)
    params.set('receiving_slot_id', selection.lane.slot?.id || '')
    params.set('receiving_slot_name', selection.lane.name)
    params.set('status', defaultStatus)
    openOverlay({
      mode: 'modal',
      title: mode === 'new' ? 'Add Scheduled Inbound Shipment' : 'Link Existing Inbound Shipment',
      page: targetPage,
      params: preparePageParams(params, { defaultView: VIEW_NONE_VALUE, showViews: false }),
    })
    setSelection(null)
  }

  useEffect(() => {
    let mounted = true
    async function loadSchedule() {
      setLoading(true)
      setError(null)
      try {
        const start = new Date(date)
        start.setHours(0, 0, 0, 0)
        const end = addDays(start, 1)

        const slotParams = new URLSearchParams()
        slotParams.set('page[size]', '500')
        slotParams.set('filter[active]', 'true')
        slotParams.set('sort', 'sort_order')

        const shipmentParams = new URLSearchParams()
        shipmentParams.set('page[size]', '500')
        shipmentParams.set('filter[planned_from]', start.toISOString())
        shipmentParams.set('filter[planned_to]', end.toISOString())
        shipmentParams.set('sort', 'planned_start_at')

        const [slotResponse, shipmentResponse, clientResponse] = await Promise.all([
          listReceivingSlots(slotParams),
          listInboundShipments(shipmentParams),
          listClients(),
        ])
        if (!mounted) return
        setSlots(slotResponse.data || [])
        setShipments((shipmentResponse.data || []).filter(shipment => shipment.planned_start_at))
        setClients(clientResponse.data || [])
      } catch (err) {
        if (!mounted) return
        setError(err instanceof Error ? err.message : 'Failed to load inbound schedule')
      } finally {
        if (mounted) setLoading(false)
      }
    }
    loadSchedule()
    return () => {
      mounted = false
    }
  }, [dateKey(date), refreshToken, dataRefreshToken])

  const lanes = useMemo<Lane[]>(() => {
    return [
      ...slots.map(slot => ({ id: slot.id, name: slot.name, slot })),
      { id: UNASSIGNED_LANE_ID, name: 'Unassigned', slot: null },
    ]
  }, [slots])

  return (
    <div className="h-full min-h-[720px] flex flex-col gap-3 text-slate-800">
      <div className="min-w-0 space-y-3 flex-1">
        <div className="bg-white border border-slate-200 rounded-lg shadow-sm p-3">
          <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <button
                className="h-9 w-9 grid place-items-center rounded-lg border border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                title="Previous day"
                onClick={() => setDate(current => addDays(current, -1))}
              >
                <ChevronLeft className="h-4 w-4" />
              </button>
              <div className="h-9 px-3 rounded-lg border border-slate-200 bg-white text-sm font-medium text-slate-700 flex items-center">
                {displayDate(date)}
              </div>
              <button
                className="h-9 w-9 grid place-items-center rounded-lg border border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                title="Next day"
                onClick={() => setDate(current => addDays(current, 1))}
              >
                <ChevronRight className="h-4 w-4" />
              </button>
              <div className="flex rounded-lg border border-slate-200 bg-white p-1">
                <button
                  className={cls(
                    'px-3 py-1.5 rounded-md text-sm font-medium',
                    view === 'horizontal' ? 'bg-indigo-600 text-white' : 'text-slate-600 hover:bg-slate-50'
                  )}
                  onClick={() => setView('horizontal')}
                >
                  Horizontal
                </button>
                <button
                  className={cls(
                    'px-3 py-1.5 rounded-md text-sm font-medium',
                    view === 'diary' ? 'bg-indigo-600 text-white' : 'text-slate-600 hover:bg-slate-50'
                  )}
                  onClick={() => setView('diary')}
                >
                  Diary
                </button>
              </div>
            </div>
          </div>
        </div>

        {error ? (
          <div className="bg-red-50 border border-red-200 rounded-lg p-4 text-sm text-red-700">{error}</div>
        ) : loading ? (
          <DelayedLoading>
            <div className="bg-white border border-slate-200 rounded-lg shadow-sm p-6 text-sm text-slate-500">
              Loading inbound schedule...
            </div>
          </DelayedLoading>
        ) : lanes.length <= 1 && shipments.length === 0 ? (
          <EmptyState />
        ) : view === 'horizontal' ? (
          <HorizontalPlanner
            lanes={lanes}
            shipments={shipments}
            clients={clients}
            hours={hours}
            dayStart={dayStart}
            dayEnd={dayEnd}
            quarterHourSlots={quarterHourSlots}
            quantityUnitLabel={quantityUnitLabel}
            shipmentLink={shipmentLink}
            urlParams={urlParams}
            date={date}
            defaultDurationMinutes={defaultDurationMinutes}
            onSelectSlot={setSelection}
            onRescheduleShipment={rescheduleShipment}
            onUpdateShipmentStatus={updateShipmentStatus}
            onUpdateShipmentDetails={updateShipmentDetails}
            statusOptions={statusOptions}
            moveState={moveState}
            onStartMove={startMove}
            onMoveTarget={moveToTarget}
          />
        ) : (
          <DiaryPlanner
            lanes={lanes}
            shipments={shipments}
            clients={clients}
            hours={hours}
            dayStart={dayStart}
            dayEnd={dayEnd}
            quarterHourSlots={quarterHourSlots}
            quantityUnitLabel={quantityUnitLabel}
            shipmentLink={shipmentLink}
            urlParams={urlParams}
            date={date}
            defaultDurationMinutes={defaultDurationMinutes}
            onSelectSlot={setSelection}
            onRescheduleShipment={rescheduleShipment}
            onUpdateShipmentStatus={updateShipmentStatus}
            onUpdateShipmentDetails={updateShipmentDetails}
            statusOptions={statusOptions}
            moveState={moveState}
            onStartMove={startMove}
            onMoveTarget={moveToTarget}
          />
        )}
      </div>
      {moveState && (
        <div className="fixed bottom-4 left-1/2 z-[90] -translate-x-1/2 flex items-center gap-3 rounded-full border border-indigo-200 bg-white px-4 py-2 text-sm text-indigo-900 shadow-lg">
          <span>
            Moving <span className="font-semibold">{shipmentTitle(moveState.shipment)}</span> (
            {placementDurationMinutes(moveState.span)} min) — click a free slot/time to place it.
          </span>
          <button
            type="button"
            className="rounded-full bg-indigo-600 px-3 py-1 text-xs font-medium text-white hover:bg-indigo-700"
            onClick={() => setMoveState(null)}
          >
            Cancel
          </button>
        </div>
      )}
      {selection && (
        <DialogOverlay label="Plan inbound shipment" onClose={() => setSelection(null)}>
          <DialogPanel className="w-full max-w-md rounded-xl border border-slate-200 bg-white shadow-xl">
            <div className="flex items-start justify-between gap-3 border-b border-slate-100 px-5 py-4">
              <div>
                <h2 className="text-lg font-semibold text-slate-900">Plan inbound shipment</h2>
                <p className="mt-1 text-sm text-slate-500">
                  {selection.lane.name} · {displayDate(date)} · {selection.startLabel}–{selection.endLabel}
                </p>
              </div>
              <button
                type="button"
                className="rounded-lg p-1 text-slate-500 hover:bg-slate-100 hover:text-slate-700"
                aria-label="Close"
                onClick={() => setSelection(null)}
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="space-y-3 p-5">
              <button
                type="button"
                className="flex w-full items-center gap-3 rounded-lg border border-indigo-200 bg-indigo-50 px-4 py-3 text-left text-indigo-950 transition hover:border-indigo-300 hover:bg-indigo-100"
                onClick={() => openScheduleFlow('new')}
              >
                <CalendarPlus className="h-5 w-5 flex-shrink-0 text-indigo-600" />
                <span>
                  <span className="block text-sm font-semibold">Add new shipment</span>
                  <span className="block text-xs text-indigo-800/80">
                    Create a shipment already planned into this slot.
                  </span>
                </span>
              </button>
              <button
                type="button"
                className="flex w-full items-center gap-3 rounded-lg border border-slate-200 bg-white px-4 py-3 text-left text-slate-800 transition hover:border-slate-300 hover:bg-slate-50"
                onClick={() => openScheduleFlow('existing')}
              >
                <LinkIcon className="h-5 w-5 flex-shrink-0 text-slate-500" />
                <span>
                  <span className="block text-sm font-semibold">Link existing shipment</span>
                  <span className="block text-xs text-slate-500">Choose an unslotted shipment and place it here.</span>
                </span>
              </button>
            </div>
          </DialogPanel>
        </DialogOverlay>
      )}
    </div>
  )
}
