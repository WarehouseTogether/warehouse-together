import { confirmDialog, choiceDialog } from '../lib/dialogs'
import { DelayedLoading } from '../components/core/DelayedLoading'
import React, { useState, useEffect, useMemo, useRef, useCallback } from 'react'
import {
  CheckCircle2,
  CheckSquare,
  Filter as FilterIcon,
  Layers3,
  Loader2,
  Lock,
  PackageCheck,
  Search,
  Send,
  Trash2,
} from 'lucide-react'
import { http } from '../lib/http'

type Wave = {
  id: number
  name: string
  status: string
  priority: number
  auto_allocate: boolean
  auto_cluster?: boolean
  auto_release?: boolean
  wave_profile_id: string | null
  wave_strategy_id?: string | null
  released_at?: string | null
  closed_at?: string | null
  cancelled_at?: string | null
  clustering_requested_at?: string | null
}

type WaveProfile = {
  id: string
  description: string | null
  wave_strategy_id?: string
  filter_sql: string | null
}

type AvailableOrder = {
  id: string
  customer: string
  order_type: string
  creation_date: string | null
  ship_by_date: string | null
  line_count: number
  total_units: number
  proposed_units?: number
  available_units?: number
  assigned_units?: number
  shipped_units?: number
  fully_allocated: boolean
  lines_allocated_pct: number
  units_allocated_pct: number
  picked_pct: number
}

type WaveOrder = AvailableOrder

type WaveDetailsResponse = {
  success: boolean
  error?: string
  wave: Wave
  orders?: WaveOrder[]
}

type WaveProfileResponse = {
  success: boolean
  profile: WaveProfile
}

type PageConfig = {
  page: {
    name: string
    alias: string
    type: string
  }
  config: {
    header?: {
      title?: string
    }
    wave_config?: any
    elements?: {
      wave_order_selection?: {
        buttons?: Record<
          string,
          {
            title?: string
            display_mode?: string
            sort_order?: number
            colour?: string
            action?: string
            link?: any
          }
        >
      }
    }
  }
}

type WaveOrderSelectionProps = {
  refreshToken?: number
  pageName: string
  urlParams: URLSearchParams
  pageConfig?: PageConfig
}

type FilterCondition = {
  type: 'is-like' | 'is-exactly' | 'more-than' | 'less-than' | 'equal-to'
  value: string
}

type OrderColumnKey =
  | 'id'
  | 'customer'
  | 'order_type'
  | 'line_count'
  | 'total_units'
  | 'proposed_units'
  | 'available_units'
  | 'assigned_units'
  | 'shipped_units'
  | 'lines_allocated_pct'
  | 'units_allocated_pct'
  | 'picked_pct'
  | 'ship_by_date'

type OrderColumnCategory = 'number' | 'date' | 'string'

type OrderColumnDef = {
  key: OrderColumnKey
  label: string
  category: OrderColumnCategory
}

type WaveProcessConfig = {
  allocation_queue_mode?: 'manual' | 'after_orders_added' | 'disabled'
  clustering_mode?: 'manual' | 'auto_when_allocated' | 'disabled'
  release_mode?: 'manual' | 'auto_when_ready' | 'disabled'
  allocation_statuses?: string
  clustering_statuses?: string
  release_statuses?: string
  confirm_allocation?: boolean
  confirm_clustering?: boolean
  confirm_release?: boolean
}

type WaveProcessAction = {
  key: 'allocate' | 'cluster' | 'release' | 'defer' | 'finish'
  label: string
  statusLabel: string
  enabled: boolean
  visible: boolean
  loadingLabel: string
  colorClasses: string
  icon: React.ReactNode
  onClick: () => void
}

const FILTER_MENU_WIDTH = 320
const FILTER_MENU_ESTIMATED_HEIGHT = 220
const FILTER_MENU_VIEWPORT_PADDING = 8

const ORDER_COLUMNS: OrderColumnDef[] = [
  { key: 'id', label: 'Order ID', category: 'string' },
  { key: 'customer', label: 'Customer', category: 'string' },
  { key: 'order_type', label: 'Type', category: 'string' },
  { key: 'line_count', label: 'Lines', category: 'number' },
  { key: 'total_units', label: 'Target units', category: 'number' },
  { key: 'proposed_units', label: 'Selected units', category: 'number' },
  { key: 'available_units', label: 'Available units', category: 'number' },
  { key: 'assigned_units', label: 'Assigned units', category: 'number' },
  { key: 'shipped_units', label: 'Shipped units', category: 'number' },
  { key: 'lines_allocated_pct', label: 'OLs Alloc %', category: 'number' },
  { key: 'units_allocated_pct', label: 'Units Alloc %', category: 'number' },
  { key: 'picked_pct', label: 'Picked %', category: 'number' },
  { key: 'ship_by_date', label: 'Ship By', category: 'date' },
]

const DEFAULT_WAVE_PROCESS: Required<WaveProcessConfig> = {
  allocation_queue_mode: 'manual',
  clustering_mode: 'manual',
  release_mode: 'manual',
  allocation_statuses: 'CREATED',
  clustering_statuses: 'ALLOCATED',
  release_statuses: 'READY',
  confirm_allocation: true,
  confirm_clustering: true,
  confirm_release: true,
}

function useOnClickOutside(ref: React.RefObject<HTMLDivElement>, handler: (event: MouseEvent | TouchEvent) => void) {
  useEffect(() => {
    const listener = (event: MouseEvent | TouchEvent) => {
      if (!ref.current || ref.current.contains(event.target as Node)) {
        return
      }
      handler(event)
    }
    document.addEventListener('mousedown', listener)
    document.addEventListener('touchstart', listener)
    return () => {
      document.removeEventListener('mousedown', listener)
      document.removeEventListener('touchstart', listener)
    }
  }, [ref, handler])
}

const getAllowedOps = (category: OrderColumnCategory): Array<FilterCondition['type']> => {
  if (category === 'number') return ['more-than', 'less-than', 'equal-to']
  if (category === 'date') return ['is-exactly']
  return ['is-like', 'is-exactly']
}

const getFilterLabel = (op: FilterCondition['type']) => {
  if (op === 'is-like') return 'Contains'
  if (op === 'is-exactly') return 'Is exactly'
  if (op === 'more-than') return 'More than'
  if (op === 'less-than') return 'Less than'
  if (op === 'equal-to') return 'Equal to'
  return op
}

const getOrderValue = (order: AvailableOrder, key: OrderColumnKey): string | number | null => {
  if (key === 'id') return order.id
  if (key === 'customer') return order.customer || ''
  if (key === 'order_type') return order.order_type || ''
  if (key === 'line_count') return order.line_count
  if (key === 'total_units') return order.total_units
  if (['proposed_units', 'available_units', 'assigned_units', 'shipped_units'].includes(key))
    return (order[key as keyof AvailableOrder] as number | undefined) ?? null
  if (key === 'lines_allocated_pct') return order.lines_allocated_pct
  if (key === 'units_allocated_pct') return order.units_allocated_pct
  if (key === 'picked_pct') return order.picked_pct
  if (key === 'ship_by_date') return order.ship_by_date
  return null
}

const matchesFilter = (value: string | number | null, category: OrderColumnCategory, filter: FilterCondition) => {
  const input = String(filter.value ?? '').trim()
  if (!input) return true

  if (category === 'number') {
    const numericValue = Number(value)
    const numericInput = Number(input)
    if (!Number.isFinite(numericValue) || !Number.isFinite(numericInput)) return false
    if (filter.type === 'more-than') return numericValue > numericInput
    if (filter.type === 'less-than') return numericValue < numericInput
    return numericValue === numericInput
  }

  if (category === 'date') {
    const normalized = typeof value === 'string' ? value.slice(0, 10) : ''
    return normalized === input
  }

  const textValue = String(value ?? '').toLowerCase()
  const textInput = input.toLowerCase()
  if (filter.type === 'is-exactly') return textValue === textInput
  return textValue.includes(textInput)
}

const compareValues = (left: string | number | null, right: string | number | null, category: OrderColumnCategory) => {
  if (category === 'number') {
    const l = Number(left)
    const r = Number(right)
    if (!Number.isFinite(l) && !Number.isFinite(r)) return 0
    if (!Number.isFinite(l)) return 1
    if (!Number.isFinite(r)) return -1
    return l - r
  }

  if (category === 'date') {
    const l = typeof left === 'string' ? Date.parse(left) : NaN
    const r = typeof right === 'string' ? Date.parse(right) : NaN
    if (Number.isFinite(l) && Number.isFinite(r)) return l - r
  }

  return String(left ?? '').localeCompare(String(right ?? ''), undefined, { numeric: true, sensitivity: 'base' })
}

const renderOrderCell = (order: AvailableOrder, key: OrderColumnKey) => {
  if (key === 'id') {
    return <span className="font-medium">{order.id}</span>
  }

  if (key === 'customer') return order.customer || 'N/A'
  if (key === 'order_type') return order.order_type || 'N/A'
  if (key === 'line_count') return order.line_count
  if (key === 'total_units') return order.total_units
  if (['proposed_units', 'available_units', 'assigned_units', 'shipped_units'].includes(key))
    return (order[key as keyof AvailableOrder] as number | undefined) ?? '—'

  if (key === 'lines_allocated_pct') {
    return (
      <div className="flex items-center gap-2">
        <div className="w-12 h-1.5 bg-slate-200 rounded-full overflow-hidden">
          <div
            className={`h-full rounded-full ${order.lines_allocated_pct >= 100 ? 'bg-green-500' : 'bg-indigo-500'}`}
            style={{ width: `${order.lines_allocated_pct}%` }}
          />
        </div>
        <span className={order.lines_allocated_pct >= 100 ? 'text-green-600 font-medium' : ''}>
          {order.lines_allocated_pct}%
        </span>
      </div>
    )
  }

  if (key === 'units_allocated_pct') {
    return (
      <div className="flex items-center gap-2">
        <div className="w-12 h-1.5 bg-slate-200 rounded-full overflow-hidden">
          <div
            className={`h-full rounded-full ${order.units_allocated_pct >= 100 ? 'bg-green-500' : 'bg-emerald-500'}`}
            style={{ width: `${order.units_allocated_pct}%` }}
          />
        </div>
        <span className={order.units_allocated_pct >= 100 ? 'text-green-600 font-medium' : ''}>
          {order.units_allocated_pct}%
        </span>
      </div>
    )
  }

  if (key === 'picked_pct') {
    return (
      <div className="flex items-center gap-2">
        <div className="w-12 h-1.5 bg-slate-200 rounded-full overflow-hidden">
          <div
            className={`h-full rounded-full ${order.picked_pct >= 100 ? 'bg-green-500' : 'bg-cyan-500'}`}
            style={{ width: `${order.picked_pct}%` }}
          />
        </div>
        <span className={order.picked_pct >= 100 ? 'text-green-600 font-medium' : ''}>{order.picked_pct}%</span>
      </div>
    )
  }

  if (key === 'ship_by_date') {
    return order.ship_by_date ? new Date(order.ship_by_date).toLocaleDateString() : 'N/A'
  }

  return ''
}

export default function WaveOrderSelection({ urlParams, pageConfig, refreshToken }: WaveOrderSelectionProps) {
  const waveId = urlParams.get('wave_id')

  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [wave, setWave] = useState<Wave | null>(null)
  const [profile, setProfile] = useState<WaveProfile | null>(null)
  const [availableOrders, setAvailableOrders] = useState<AvailableOrder[]>([])
  const [currentOrders, setCurrentOrders] = useState<WaveOrder[]>([])
  const [viewMode, setViewMode] = useState<'current' | 'add' | 'remove'>('current')
  const [selectedOrderIds, setSelectedOrderIds] = useState<Set<string>>(new Set())
  const [orderPage, setOrderPage] = useState(0)
  const pageSize = 50
  const activeLoadRef = useRef<AbortController | null>(null)
  const loadedProfileRef = useRef<string | null>(null)
  const [searchTerm, setSearchTerm] = useState('')
  const [sorting, setSorting] = useState<{ key: OrderColumnKey | null; desc: boolean }>({ key: null, desc: false })
  const [filtersObj, setFiltersObj] = useState<Partial<Record<OrderColumnKey, FilterCondition>>>({})
  const [filterDrafts, setFilterDrafts] = useState<Partial<Record<OrderColumnKey, FilterCondition>>>({})
  const [openFilterColumn, setOpenFilterColumn] = useState<OrderColumnKey | null>(null)
  const [filterPosition, setFilterPosition] = useState<{ top: number; left: number } | null>(null)
  const [actionLoading, setActionLoading] = useState(false)
  const [activeProcessAction, setActiveProcessAction] = useState<WaveProcessAction['key'] | null>(null)
  const filterMenuRef = useRef<HTMLDivElement>(null)
  const waveConfig = pageConfig?.config?.wave_config || {}
  const waveProcess: Required<WaveProcessConfig> = {
    ...DEFAULT_WAVE_PROCESS,
    ...(waveConfig.wave_process || {}),
  }
  const automaticActionRef = useRef<Set<string>>(new Set())
  // The server takes these steps itself, so follow the wave until it needs a person.
  const waveIsMoving =
    !!wave &&
    !wave.released_at &&
    !wave.closed_at &&
    !wave.cancelled_at &&
    !!{
      ALLOCATING: wave.auto_allocate || wave.auto_cluster,
      ALLOCATED: wave.auto_cluster,
      CLUSTERING: wave.auto_cluster || wave.auto_release,
      CLUSTERED: wave.auto_cluster || wave.auto_release,
      READY: wave.auto_release,
    }[wave.status]

  useOnClickOutside(filterMenuRef, () => {
    setOpenFilterColumn(null)
    setFilterPosition(null)
  })

  const loadWaveData = useCallback(
    async (options: { showLoading?: boolean; background?: boolean } = {}) => {
      const showLoading = options.showLoading !== false
      if (!waveId) {
        setError('No wave_id provided')
        if (showLoading) setLoading(false)
        return
      }

      // Polls must never queue behind a slower request. Navigation/action
      // refreshes replace the old request and ignore its eventual response.
      if (activeLoadRef.current && options.background) return
      activeLoadRef.current?.abort()
      const controller = new AbortController()
      activeLoadRef.current = controller
      const requestOptions = { signal: controller.signal }

      try {
        if (showLoading) setLoading(true)
        setError(null)

        // Load wave details
        const waveData = await http.get<WaveDetailsResponse>(`/api/waves/${encodeURIComponent(waveId)}`, requestOptions)
        if (controller.signal.aborted) return

        if (!waveData.success) {
          throw new Error(waveData.error || 'Failed to load wave')
        }

        setWave(waveData.wave)
        setCurrentOrders(waveData.orders || [])

        // Load profile if wave has one
        if (
          waveData.wave.wave_profile_id &&
          (showLoading || loadedProfileRef.current !== waveData.wave.wave_profile_id)
        ) {
          try {
            const profileData = await http.get<WaveProfileResponse>(
              `/wave_management/api/profiles/${encodeURIComponent(waveData.wave.wave_profile_id)}`,
              requestOptions
            )
            if (controller.signal.aborted) return
            if (profileData.success) {
              setProfile(profileData.profile)
              loadedProfileRef.current = waveData.wave.wave_profile_id
            }
          } catch {
            if (controller.signal.aborted) return
            setProfile(null)
          }
        } else if (!waveData.wave.wave_profile_id) {
          setProfile(null)
          loadedProfileRef.current = null
        }

        // Candidate orders are only needed while adding orders to the wave.
        if (viewMode === 'add') {
          const ordersData = await http.post<{ success: boolean; error?: string; orders?: AvailableOrder[] }>(
            '/wave_management/api/orders/available',
            { profile_id: waveData.wave.wave_profile_id, wave_id: waveData.wave.id },
            requestOptions
          )
          if (controller.signal.aborted) return

          if (!ordersData.success) {
            throw new Error(ordersData.error || 'Failed to load available orders')
          }
          setAvailableOrders(ordersData.orders || [])
        }
      } catch (err) {
        if (controller.signal.aborted) return
        console.error('Error loading wave data:', err)
        setError(err instanceof Error ? err.message : 'Failed to load wave data')
      } finally {
        if (activeLoadRef.current === controller) {
          activeLoadRef.current = null
          if (showLoading) setLoading(false)
        }
      }
    },
    [waveId, viewMode]
  )

  // Load wave data
  useEffect(() => {
    loadWaveData()
    return () => activeLoadRef.current?.abort()
  }, [loadWaveData, refreshToken])

  useEffect(() => {
    if (!waveConfig.auto_refresh_enabled && !waveIsMoving) return
    const intervalSeconds = waveIsMoving ? 2 : Number(waveConfig.auto_refresh_interval || 5)
    if (!Number.isFinite(intervalSeconds) || intervalSeconds <= 0) return

    const intervalId = window.setInterval(() => {
      if (!actionLoading && document.visibilityState !== 'hidden') {
        loadWaveData({ showLoading: false, background: true })
      }
    }, intervalSeconds * 1000)

    return () => window.clearInterval(intervalId)
  }, [actionLoading, loadWaveData, waveConfig.auto_refresh_enabled, waveConfig.auto_refresh_interval, waveIsMoving])

  const toggleOrderSelection = (orderId: string) => {
    const newSelection = new Set(selectedOrderIds)
    if (newSelection.has(orderId)) {
      newSelection.delete(orderId)
    } else {
      newSelection.add(orderId)
    }
    setSelectedOrderIds(newSelection)
  }

  const toggleSelectAll = () => {
    if (allVisibleSelected) {
      setSelectedOrderIds(prev => {
        const next = new Set(prev)
        filteredOrders.forEach(order => next.delete(order.id))
        return next
      })
    } else {
      setSelectedOrderIds(prev => {
        const next = new Set(prev)
        filteredOrders.forEach(order => next.add(order.id))
        return next
      })
    }
  }

  // Retain keys after a lost response so retrying cannot consume another balance.
  const commandKeys = useRef(new Map<string, string>())
  const clearCommand = (operation: string, body: unknown) =>
    commandKeys.current.delete(JSON.stringify([operation, body]))
  const commandOptions = (operation: string, body: unknown) => {
    const fingerprint = JSON.stringify([operation, body])
    if (!commandKeys.current.has(fingerprint)) commandKeys.current.set(fingerprint, crypto.randomUUID())
    return { headers: { 'Idempotency-Key': commandKeys.current.get(fingerprint)! } }
  }

  const handleAddOrders = async () => {
    if (selectedOrderIds.size === 0) {
      setError('Please select at least one order')
      return
    }

    try {
      setActionLoading(true)
      setError(null)

      const body = { order_ids: Array.from(selectedOrderIds).sort() }
      const data = await http.post<{ success: boolean; error?: string }>(
        `/api/waves/${waveId}/orders`,
        body,
        commandOptions('add', body)
      )

      if (!data.success) {
        throw new Error(data.error || 'Failed to add orders to wave')
      }

      clearCommand('add', body)
      if (waveProcess.allocation_queue_mode === 'after_orders_added' && !wave?.auto_allocate) {
        await runWaveProcessAction('allocate', {
          confirmAction: waveProcess.confirm_allocation,
          silent: true,
        })
      } else if (waveConfig.reload_after_add !== false) {
        window.location.reload()
      } else {
        await refreshAfterAction()
      }
    } catch (err) {
      console.error('Error adding orders:', err)
      setError(err instanceof Error ? err.message : 'Failed to add orders')
    } finally {
      setActiveProcessAction(null)
      setActionLoading(false)
    }
  }

  const resolveDeallocateOnRemove = async (): Promise<boolean | null> => {
    const mode = waveConfig.deallocate_on_remove || 'ask'
    if (mode === 'always') return true
    if (mode === 'never') return false
    return choiceDialog(
      'Release allocated stock and cancel pending allocation queue rows for these orders, or remove them from the wave only?',
      { title: 'Remove orders from wave', confirmLabel: 'Remove and deallocate', cancelLabel: 'Remove only' }
    )
  }

  const handleRemoveOrders = async () => {
    if (selectedOrderIds.size === 0) {
      setError('Please select at least one order')
      return
    }

    const confirmBeforeRemove = waveConfig.confirm_before_remove !== false
    if (confirmBeforeRemove) {
      const orderList = Array.from(selectedOrderIds).slice(0, 5).join(', ')
      const extra = selectedOrderIds.size > 5 ? ` (e.g. ${orderList}, …)` : ` (${orderList})`
      if (!(await confirmDialog(`Remove ${selectedOrderIds.size} order(s) from this wave?${extra}`))) {
        return
      }
    }

    const deallocate = await resolveDeallocateOnRemove()
    if (deallocate === null) return

    try {
      setActionLoading(true)
      setError(null)

      const data = await http.delete<{
        success: boolean
        error?: string
        orders_with_tasks?: string[]
      }>(`/api/waves/${waveId}/orders`, {
        body: { order_ids: Array.from(selectedOrderIds), deallocate },
      })

      if (!data.success) {
        const taskNote = data.orders_with_tasks?.length
          ? ` Orders with tasks: ${data.orders_with_tasks.join(', ')}`
          : ''
        throw new Error((data.error || 'Failed to remove orders from wave') + taskNote)
      }

      window.location.reload()
    } catch (err) {
      console.error('Error removing orders:', err)
      setError(err instanceof Error ? err.message : 'Failed to remove orders')
    } finally {
      setActiveProcessAction(null)
      setActionLoading(false)
    }
  }

  const refreshAfterAction = async () => {
    await loadWaveData({ showLoading: false })
  }

  const runWaveProcessAction = async (
    action: 'allocate' | 'cluster' | 'release',
    options: { confirmAction?: boolean; silent?: boolean } = {}
  ) => {
    const confirmAction = options.confirmAction !== false
    const actionLabels = {
      allocate: 'queue allocation',
      cluster: 'request clustering',
      release: 'release this wave',
    }

    // Say so when one click sets off the steps after it.
    const automaticSteps = (from: typeof action) => {
      if (wave?.released_at) return ''
      const steps = [
        from === 'allocate' && wave?.auto_cluster && 'clustered',
        from !== 'release' && (from === 'cluster' || wave?.auto_cluster) && wave?.auto_release && 'released',
      ].filter(Boolean)
      return steps.length ? ` It is then ${steps.join(' and ')} automatically.` : ''
    }

    if (
      !options.silent &&
      confirmAction &&
      !(await confirmDialog(`Are you sure you want to ${actionLabels[action]}?${automaticSteps(action)}`))
    ) {
      return false
    }

    try {
      setActionLoading(true)
      setActiveProcessAction(action)
      setError(null)

      let data: { success: boolean; error?: string }

      if (action === 'allocate') {
        data = await http.post<{ success: boolean; error?: string }>(
          `/api/waves/${waveId}/allocate`,
          { retry_failed: true },
          commandOptions('allocate', { retry_failed: true })
        )
      } else if (action === 'release') {
        data = await http.post<{ success: boolean; error?: string }>(
          `/api/waves/${waveId}/release`,
          {},
          commandOptions('release', {})
        )
      } else {
        data = await http.patch<{ success: boolean; error?: string }>(
          `/api/waves/${waveId}/status`,
          {
            status: 'CLUSTERING',
          },
          commandOptions('cluster', { status: 'CLUSTERING' })
        )
      }

      if (!data.success) {
        throw new Error(data.error || `Failed to ${actionLabels[action]}`)
      }

      clearCommand(
        action,
        action === 'allocate' ? { retry_failed: true } : action === 'cluster' ? { status: 'CLUSTERING' } : {}
      )
      await refreshAfterAction()
      return true
    } catch (err) {
      console.error('Error running wave process action:', err)
      setError(err instanceof Error ? err.message : `Failed to ${actionLabels[action]}`)
      return false
    } finally {
      setActiveProcessAction(null)
      setActionLoading(false)
    }
  }

  const handleBalanceAction = async (action: 'defer' | 'finish') => {
    const status = action === 'defer' ? 'DEFER_REMAINDER' : 'FINISH'
    const balanceLabel = action === 'defer' && !wave?.released_at ? 'unallocated' : 'unpicked'
    try {
      setActionLoading(true)
      setActiveProcessAction(action)
      setError(null)
      const preview = await http.patch<{
        success: boolean
        changes: { assignment_id: number; orderline_id: string; quantity: number }[]
        expected_versions: Record<string, number>
      }>(`/api/waves/${waveId}/status`, { status, preview: true })
      const lines = preview.changes.filter(line => line.quantity > 0)
      const detail = lines.length
        ? lines.map(line => `${line.orderline_id}: ${line.quantity}`).join('\n')
        : `There is no ${balanceLabel} quantity to defer.`
      if (
        !(await confirmDialog(
          `${action === 'finish' ? 'Finish this wave and defer its' : "Defer this wave's"} ${balanceLabel} balance?\n\n${detail}\n\nDeferred units stay outstanding on the customer order. No new wave is created.`
        ))
      )
        return
      const body = {
        status,
        expected_versions: preview.expected_versions,
        reason:
          action === 'finish'
            ? 'Wave finished with remainder deferred'
            : `${balanceLabel === 'unallocated' ? 'Unallocated' : 'Unpicked'} remainder deferred`,
      }
      await http.patch(`/api/waves/${waveId}/status`, body, commandOptions(action, body))
      clearCommand(action, body)
      await refreshAfterAction()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to update wave quantities')
    } finally {
      setActionLoading(false)
      setActiveProcessAction(null)
    }
  }

  useEffect(() => {
    if (!wave || actionLoading) return

    const currentWaveStatus = wave.status || ''
    const currentOrdersAllocated = currentOrders.length > 0 && currentOrders.every(order => order.fully_allocated)

    if (
      waveProcess.clustering_mode === 'auto_when_allocated' &&
      !wave.auto_cluster &&
      currentWaveStatus === 'ALLOCATED' &&
      currentOrdersAllocated &&
      !wave.clustering_requested_at
    ) {
      const key = `${wave.id}:cluster:${currentWaveStatus}`
      if (!automaticActionRef.current.has(key)) {
        automaticActionRef.current.add(key)
        runWaveProcessAction('cluster', {
          confirmAction: false,
          silent: true,
        })
      }
    }

    if (waveProcess.release_mode === 'auto_when_ready' && !wave.auto_release && currentWaveStatus === 'READY') {
      const key = `${wave.id}:release:${currentWaveStatus}`
      if (!automaticActionRef.current.has(key)) {
        automaticActionRef.current.add(key)
        runWaveProcessAction('release', {
          confirmAction: false,
          silent: true,
        })
      }
    }
  }, [actionLoading, currentOrders, wave, waveProcess.clustering_mode, waveProcess.release_mode])

  const toggleColumnSorting = (columnKey: OrderColumnKey) => {
    setSorting(prev => {
      if (prev.key !== columnKey) {
        return { key: columnKey, desc: false }
      }
      if (!prev.desc) {
        return { key: columnKey, desc: true }
      }
      return { key: null, desc: false }
    })
  }

  const openColumnFilter = (
    event: React.MouseEvent<HTMLButtonElement>,
    column: OrderColumnDef,
    draft: FilterCondition
  ) => {
    const rect = event.currentTarget.getBoundingClientRect()
    const viewportWidth = window.innerWidth
    const viewportHeight = window.innerHeight
    let left = rect.left
    let top = rect.bottom + 4

    if (left + FILTER_MENU_WIDTH + FILTER_MENU_VIEWPORT_PADDING > viewportWidth) {
      left = viewportWidth - FILTER_MENU_WIDTH - FILTER_MENU_VIEWPORT_PADDING
    }
    left = Math.max(FILTER_MENU_VIEWPORT_PADDING, left)

    if (top + FILTER_MENU_ESTIMATED_HEIGHT + FILTER_MENU_VIEWPORT_PADDING > viewportHeight) {
      top = rect.top - FILTER_MENU_ESTIMATED_HEIGHT - 4
    }
    top = Math.max(FILTER_MENU_VIEWPORT_PADDING, top)

    setFilterDrafts(prev => ({ ...prev, [column.key]: draft }))
    setFilterPosition({ top, left })
    setOpenFilterColumn(prev => (prev === column.key ? null : column.key))
  }

  const applyColumnFilter = (columnKey: OrderColumnKey, fallbackType: FilterCondition['type']) => {
    const draft = filterDrafts[columnKey] || { type: fallbackType, value: '' }
    setFiltersObj(prev => ({ ...prev, [columnKey]: { type: draft.type, value: draft.value } }))
    setOpenFilterColumn(null)
    setFilterPosition(null)
  }

  const clearColumnFilter = (columnKey: OrderColumnKey) => {
    setFiltersObj(prev => {
      const next = { ...prev }
      delete next[columnKey]
      return next
    })
    setOpenFilterColumn(null)
    setFilterPosition(null)
  }

  // Filter + sort orders based on search and per-column controls
  const filteredOrders = useMemo(() => {
    const ordersToFilter = viewMode === 'current' || viewMode === 'remove' ? currentOrders : availableOrders
    const searchLower = searchTerm.trim().toLowerCase()

    let next = ordersToFilter.filter(order => {
      if (!searchLower) return true
      return (
        order.customer?.toLowerCase().includes(searchLower) ||
        order.order_type?.toLowerCase().includes(searchLower) ||
        order.id.toString().toLowerCase().includes(searchLower)
      )
    })

    const activeFilters = Object.entries(filtersObj) as Array<[OrderColumnKey, FilterCondition]>
    if (activeFilters.length > 0) {
      next = next.filter(order => {
        return activeFilters.every(([columnKey, filter]) => {
          if (!filter) return true
          const column = ORDER_COLUMNS.find(col => col.key === columnKey)
          if (!column) return true
          const value = getOrderValue(order, column.key)
          return matchesFilter(value, column.category, filter)
        })
      })
    }

    if (sorting.key) {
      const column = ORDER_COLUMNS.find(col => col.key === sorting.key)
      if (column) {
        next = [...next].sort((leftOrder, rightOrder) => {
          const leftValue = getOrderValue(leftOrder, column.key)
          const rightValue = getOrderValue(rightOrder, column.key)
          const comparison = compareValues(leftValue, rightValue, column.category)
          return sorting.desc ? -comparison : comparison
        })
      }
    }

    return next
  }, [availableOrders, currentOrders, filtersObj, searchTerm, sorting, viewMode])

  useEffect(() => setOrderPage(0), [waveId, viewMode, searchTerm, filtersObj, sorting])
  const pageCount = Math.max(1, Math.ceil(filteredOrders.length / pageSize))
  const effectivePage = Math.min(orderPage, pageCount - 1)
  const displayedOrders = filteredOrders.slice(effectivePage * pageSize, (effectivePage + 1) * pageSize)

  const allVisibleSelected = useMemo(() => {
    return filteredOrders.length > 0 && filteredOrders.every(order => selectedOrderIds.has(order.id))
  }, [filteredOrders, selectedOrderIds])

  if (!waveId) {
    return (
      <div className="p-4">
        <div className="bg-red-50 border border-red-200 rounded-lg p-4">
          <p className="text-red-800 font-medium">Missing wave_id parameter</p>
          <p className="text-red-600 text-sm mt-1">This page requires a wave_id URL parameter.</p>
        </div>
      </div>
    )
  }

  if (loading) {
    return (
      <DelayedLoading>
        <div className="flex items-center justify-center h-64">
          <Loader2 className="w-8 h-8 animate-spin text-indigo-600" />
        </div>
      </DelayedLoading>
    )
  }

  if (error && !wave) {
    return (
      <div className="p-4">
        <div className="bg-red-50 border border-red-200 rounded-lg p-4">
          <p className="text-red-800 font-medium">Error loading wave</p>
          <p className="text-red-600 text-sm mt-1">{error}</p>
          <button
            type="button"
            className="mt-3 rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-700"
            onClick={() => loadWaveData()}
          >
            Try again
          </button>
        </div>
      </div>
    )
  }

  // Get display settings from config with defaults
  const showProfileInfo = waveConfig.show_profile_info !== false
  const showCurrentOrders = waveConfig.show_current_orders !== false
  const enableSearch = waveConfig.enable_search !== false
  const enableSelectAll = waveConfig.enable_select_all !== false
  const currentStatus = wave?.status || ''
  const allCurrentOrdersAllocated = currentOrders.length > 0 && currentOrders.every(order => order.fully_allocated)
  const clusteringRequested = Boolean(wave?.clustering_requested_at)

  // Check if wave status is allowed for adding orders
  const allowedStatuses = waveConfig.allowed_statuses
    ? waveConfig.allowed_statuses
        .split(',')
        .map((s: string) => s.trim())
        .filter(Boolean)
    : []
  const isStatusAllowed = allowedStatuses.length === 0 || (wave?.status && allowedStatuses.includes(wave.status))
  const isLocked = !isStatusAllowed || !!(wave?.released_at || wave?.closed_at || wave?.cancelled_at)

  const allowedRemoveStatuses = waveConfig.allowed_remove_statuses
    ? waveConfig.allowed_remove_statuses
        .split(',')
        .map((s: string) => s.trim())
        .filter(Boolean)
    : []
  const isRemoveStatusAllowed =
    allowedRemoveStatuses.length === 0 || (wave?.status && allowedRemoveStatuses.includes(wave.status))
  const isRemoveLocked = !isRemoveStatusAllowed || !!(wave?.released_at || wave?.closed_at || wave?.cancelled_at)

  const parseStatusList = (value: string) =>
    value
      .split(',')
      .map(status => status.trim())
      .filter(Boolean)

  const statusMatches = (value: string) => {
    const statuses = parseStatusList(value)
    return statuses.length === 0 || statuses.includes(currentStatus)
  }

  const waveFinished = !!(wave?.closed_at || wave?.cancelled_at)
  const processActions: WaveProcessAction[] = [
    {
      key: 'allocate' as const,
      label: wave?.released_at ? 'Retry Allocation' : 'Queue Allocation',
      statusLabel: wave?.auto_allocate
        ? 'Automatic when orders are added'
        : waveProcess.allocation_queue_mode === 'after_orders_added'
          ? 'Queues after add'
          : 'Manual',
      visible:
        waveProcess.allocation_queue_mode === 'manual' ||
        (!!wave?.released_at && waveProcess.allocation_queue_mode !== 'disabled'),
      enabled:
        !waveFinished &&
        (statusMatches(waveProcess.allocation_statuses) || !!wave?.released_at) &&
        currentOrders.length > 0,
      loadingLabel: 'Queueing...',
      colorClasses: 'bg-blue-600 hover:bg-blue-700 text-white',
      icon: <Layers3 className="w-4 h-4" />,
      onClick: () => runWaveProcessAction('allocate', { confirmAction: waveProcess.confirm_allocation }),
    },
    {
      key: 'cluster' as const,
      label: 'Request Clustering',
      statusLabel:
        wave?.auto_cluster || waveProcess.clustering_mode === 'auto_when_allocated'
          ? 'Automatic when allocated'
          : 'Manual',
      visible:
        waveProcess.clustering_mode === 'manual' || (!!wave?.released_at && waveProcess.clustering_mode !== 'disabled'),
      enabled:
        !waveFinished &&
        (statusMatches(waveProcess.clustering_statuses) || !!wave?.released_at) &&
        allCurrentOrdersAllocated &&
        !clusteringRequested,
      loadingLabel: 'Requesting...',
      colorClasses: 'bg-amber-600 hover:bg-amber-700 text-white',
      icon: <PackageCheck className="w-4 h-4" />,
      onClick: () => runWaveProcessAction('cluster', { confirmAction: waveProcess.confirm_clustering }),
    },
    {
      key: 'release' as const,
      label: 'Release Wave',
      statusLabel:
        wave?.auto_release || waveProcess.release_mode === 'auto_when_ready' ? 'Automatic when ready' : 'Manual',
      visible: waveProcess.release_mode === 'manual',
      enabled: !waveFinished && !wave?.released_at && statusMatches(waveProcess.release_statuses),
      loadingLabel: 'Releasing...',
      colorClasses: 'bg-green-600 hover:bg-green-700 text-white',
      icon: <Send className="w-4 h-4" />,
      onClick: () => runWaveProcessAction('release', { confirmAction: waveProcess.confirm_release }),
    },
    {
      key: 'defer' as const,
      label: wave?.released_at ? 'Defer Unpicked Balance' : 'Defer Unallocated Balance',
      statusLabel: 'Manual',
      visible: true,
      enabled: !waveFinished && currentOrders.length > 0,
      loadingLabel: 'Deferring...',
      colorClasses: 'bg-amber-600 hover:bg-amber-700 text-white',
      icon: <Layers3 className="w-4 h-4" />,
      onClick: () => handleBalanceAction('defer'),
    },
    {
      key: 'finish' as const,
      label: 'Finish Wave',
      statusLabel: 'Manual',
      visible: true,
      enabled: !waveFinished && currentOrders.length > 0,
      loadingLabel: 'Finishing...',
      colorClasses: 'bg-slate-600 hover:bg-slate-700 text-white',
      icon: <CheckCircle2 className="w-4 h-4" />,
      onClick: () => handleBalanceAction('finish'),
    },
  ].filter(action => action.visible)

  return (
    <div className="h-full flex flex-col">
      {/* Header Info */}
      <div
        className={`bg-white rounded-2xl border shadow-sm p-6 mb-4 ${isLocked || isRemoveLocked ? 'border-amber-300 bg-amber-50' : ''}`}
      >
        <div className="flex items-start justify-between">
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-xl font-semibold text-slate-800">{wave?.name}</h2>
              {isLocked && (
                <div className="flex items-center gap-1.5 px-2 py-1 bg-amber-100 border border-amber-300 rounded-lg">
                  <Lock className="w-4 h-4 text-amber-700" />
                  <span className="text-xs font-medium text-amber-700">Locked</span>
                </div>
              )}
            </div>
            <div className="flex gap-4 mt-2 text-sm text-slate-600">
              <span>
                Status: <span className={`font-medium ${isLocked ? 'text-amber-700' : ''}`}>{wave?.status}</span>
              </span>
              <span>
                Priority: <span className="font-medium">{wave?.priority}</span>
              </span>
              {showProfileInfo && profile && (
                <span>
                  Profile: <span className="font-medium">{profile.id}</span>
                </span>
              )}
            </div>
            {!isLocked && wave?.auto_allocate && (
              <div className="mt-2 text-sm text-slate-600">
                Adding orders starts this wave, so add them all at once.
              </div>
            )}
            {isLocked && (
              <div className="mt-2 text-sm text-amber-700">
                <strong>Note:</strong> Orders cannot be added to this wave because its status is "{wave?.status}".
                {allowedStatuses.length > 0 && ` Allowed statuses: ${allowedStatuses.join(', ')}`}
              </div>
            )}
            {isRemoveLocked && (
              <div className="mt-2 text-sm text-amber-700">
                <strong>Note:</strong> Orders cannot be removed from this wave because its status is "{wave?.status}".
                {allowedRemoveStatuses.length > 0 && ` Allowed statuses: ${allowedRemoveStatuses.join(', ')}`}
              </div>
            )}
            <div className="mt-4 flex flex-wrap items-center gap-2">
              {processActions.map(action => (
                <button
                  key={action.key}
                  onClick={action.onClick}
                  disabled={actionLoading || !action.enabled}
                  className={`px-3 py-1.5 text-sm rounded-lg transition disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2 ${action.colorClasses}`}
                >
                  {activeProcessAction === action.key ? <Loader2 className="w-4 h-4 animate-spin" /> : action.icon}
                  {activeProcessAction === action.key ? action.loadingLabel : action.label}
                </button>
              ))}
              {processActions.length === 0 && (
                <div className="flex items-center gap-2 text-sm text-slate-600">
                  <CheckCircle2 className="w-4 h-4 text-slate-500" />
                  Process actions are automatic
                </div>
              )}
            </div>
            <div className="mt-3 grid gap-2 text-xs text-slate-600 sm:grid-cols-3">
              <div className="rounded border bg-white px-3 py-2">
                <div className="font-medium text-slate-700">Allocation</div>
                <div>
                  {waveProcess.allocation_queue_mode === 'disabled'
                    ? 'Disabled'
                    : processActions.find(action => action.key === 'allocate')?.statusLabel || 'Automatic'}
                </div>
              </div>
              <div className="rounded border bg-white px-3 py-2">
                <div className="font-medium text-slate-700">Clustering</div>
                <div>
                  {waveProcess.clustering_mode === 'disabled'
                    ? 'Disabled'
                    : processActions.find(action => action.key === 'cluster')?.statusLabel || 'Automatic'}
                </div>
              </div>
              <div className="rounded border bg-white px-3 py-2">
                <div className="font-medium text-slate-700">Release</div>
                <div>
                  {waveProcess.release_mode === 'disabled'
                    ? 'Disabled'
                    : processActions.find(action => action.key === 'release')?.statusLabel || 'Automatic'}
                </div>
              </div>
            </div>
          </div>
          {showCurrentOrders && (
            <div className="text-right">
              <div className="text-sm text-slate-600">Current Orders</div>
              <div className="text-2xl font-bold text-slate-800">{currentOrders.length}</div>
            </div>
          )}
        </div>
      </div>

      {/* Error Display */}
      {error && (
        <div className="mb-4 p-3 bg-red-50 border border-red-200 rounded-lg">
          <p className="text-sm text-red-800">{error}</p>
        </div>
      )}

      {/* Available Orders Table */}
      <div className="flex-1 bg-white rounded-2xl border shadow-sm overflow-hidden flex flex-col">
        {/* Toolbar */}
        <div className="flex items-center justify-between px-4 py-3 border-b bg-slate-50">
          <div className="flex items-center gap-3">
            <h3 className="font-semibold text-slate-700">
              {viewMode === 'current' || viewMode === 'remove' ? 'Orders in Wave' : 'Available Orders'}
            </h3>
            <span className="text-sm text-slate-600">
              {viewMode === 'current'
                ? filteredOrders.length
                : `${selectedOrderIds.size} selected of ${filteredOrders.length}`}
            </span>
          </div>
          <div className="flex items-center gap-3">
            {enableSearch && (
              <div className="relative">
                <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-400" />
                <input
                  type="text"
                  placeholder="Search orders..."
                  value={searchTerm}
                  onChange={e => setSearchTerm(e.target.value)}
                  className="pl-9 pr-3 py-1.5 text-sm border rounded-lg focus:outline-none focus:ring-2 focus:ring-indigo-500"
                />
              </div>
            )}

            {viewMode === 'current' ? (
              <>
                <button
                  onClick={() => {
                    setViewMode('remove')
                    setSelectedOrderIds(new Set())
                    setSearchTerm('')
                  }}
                  disabled={isRemoveLocked || actionLoading || currentOrders.length === 0}
                  className="px-4 py-1.5 text-sm bg-red-600 text-white rounded-lg hover:bg-red-700 transition disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
                  title={isRemoveLocked ? 'Wave is locked - cannot remove orders' : ''}
                >
                  {isRemoveLocked ? (
                    <>
                      <Lock className="w-4 h-4" />
                      Remove Locked
                    </>
                  ) : (
                    <>
                      <Trash2 className="w-4 h-4" />
                      Remove Orders
                    </>
                  )}
                </button>
                <button
                  onClick={() => setViewMode('add')}
                  disabled={isLocked || actionLoading}
                  className="px-4 py-1.5 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 transition disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
                >
                  <Search className="w-4 h-4" />
                  Add Orders
                </button>
              </>
            ) : (
              <>
                <button
                  onClick={() => {
                    setViewMode('current')
                    setSelectedOrderIds(new Set())
                    setSearchTerm('')
                  }}
                  className="px-4 py-1.5 text-sm text-slate-600 hover:text-slate-800 font-medium"
                >
                  Cancel
                </button>
                {enableSelectAll && (viewMode === 'add' ? !isLocked : !isRemoveLocked) && (
                  <button
                    onClick={toggleSelectAll}
                    className="text-sm text-indigo-600 hover:text-indigo-700 font-medium"
                  >
                    {allVisibleSelected ? 'Deselect All' : 'Select All'}
                  </button>
                )}
                {viewMode === 'add' ? (
                  <button
                    onClick={handleAddOrders}
                    disabled={selectedOrderIds.size === 0 || actionLoading || isLocked}
                    className="px-4 py-1.5 text-sm bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 transition disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
                    title={isLocked ? 'Wave is locked - cannot add orders' : ''}
                  >
                    {isLocked ? (
                      <>
                        <Lock className="w-4 h-4" />
                        Locked
                      </>
                    ) : actionLoading ? (
                      <>
                        <Loader2 className="w-4 h-4 animate-spin" />
                        Adding...
                      </>
                    ) : (
                      <>
                        <CheckSquare className="w-4 h-4" />
                        Add Selected ({selectedOrderIds.size})
                      </>
                    )}
                  </button>
                ) : (
                  <button
                    onClick={handleRemoveOrders}
                    disabled={selectedOrderIds.size === 0 || actionLoading || isRemoveLocked}
                    className="px-4 py-1.5 text-sm bg-red-600 text-white rounded-lg hover:bg-red-700 transition disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
                    title={isRemoveLocked ? 'Wave is locked - cannot remove orders' : ''}
                  >
                    {isRemoveLocked ? (
                      <>
                        <Lock className="w-4 h-4" />
                        Locked
                      </>
                    ) : actionLoading ? (
                      <>
                        <Loader2 className="w-4 h-4 animate-spin" />
                        Removing...
                      </>
                    ) : (
                      <>
                        <Trash2 className="w-4 h-4" />
                        Remove Selected ({selectedOrderIds.size})
                      </>
                    )}
                  </button>
                )}
              </>
            )}
          </div>
        </div>

        {/* Table */}
        <div
          className={`flex-1 overflow-auto ${
            (isLocked && viewMode === 'add') || (isRemoveLocked && viewMode === 'remove')
              ? 'opacity-60 pointer-events-none'
              : ''
          }`}
        >
          {filteredOrders.length === 0 ? (
            <div className="flex items-center justify-center h-64 text-slate-500">
              {viewMode === 'current' || viewMode === 'remove'
                ? 'No orders in this wave yet'
                : availableOrders.length === 0
                  ? 'No available orders found'
                  : 'No orders match your search or filters'}
            </div>
          ) : (
            <table className="w-full text-sm">
              <thead className="bg-slate-100 sticky top-0">
                <tr>
                  {(viewMode === 'add' || viewMode === 'remove') && (
                    <th className="px-4 py-3 text-left w-12">
                      <input
                        type="checkbox"
                        checked={allVisibleSelected}
                        onChange={toggleSelectAll}
                        className="rounded"
                        disabled={viewMode === 'add' ? isLocked : isRemoveLocked}
                      />
                    </th>
                  )}
                  {ORDER_COLUMNS.map(column => {
                    const active = !!filtersObj[column.key]
                    const current = filtersObj[column.key]
                    const allowedOps = getAllowedOps(column.category)
                    const draft = filterDrafts[column.key] || current || { type: allowedOps[0], value: '' }
                    const effectiveType = allowedOps.includes(draft.type) ? draft.type : allowedOps[0]
                    const inputType =
                      column.category === 'number' ? 'number' : column.category === 'date' ? 'date' : 'text'
                    const sortMarker = sorting.key === column.key ? (sorting.desc ? ' ↓' : ' ↑') : null

                    return (
                      <th key={column.key} className="px-4 py-3 text-left font-semibold text-slate-700 relative">
                        <div className="flex items-center justify-between gap-2">
                          <button
                            type="button"
                            className="flex items-center gap-1 cursor-pointer hover:underline"
                            onClick={() => toggleColumnSorting(column.key)}
                          >
                            <span>{column.label}</span>
                            <span>{sortMarker}</span>
                          </button>
                          <button
                            type="button"
                            className={`rounded p-1 text-[11px] border ${active ? 'border-indigo-300 text-indigo-700 bg-indigo-50' : 'border-slate-300 text-slate-600 bg-white hover:bg-slate-50'}`}
                            onClick={event =>
                              openColumnFilter(event, column, { type: effectiveType, value: draft.value })
                            }
                            title={active ? `${current?.type} ${current?.value}` : `Filter ${column.label}`}
                          >
                            <FilterIcon
                              className={`h-3.5 w-3.5 ${openFilterColumn === column.key || active ? 'text-indigo-700' : 'text-slate-600'}`}
                            />
                            <span className="sr-only">Filter</span>
                          </button>
                        </div>

                        {openFilterColumn === column.key && filterPosition && (
                          <div
                            ref={filterMenuRef}
                            className="fixed p-2 rounded border bg-white shadow-lg w-80"
                            style={{ top: filterPosition.top, left: filterPosition.left, zIndex: 9999 }}
                          >
                            <div className="text-xs text-slate-600 mb-2 font-semibold">Filter {column.label}</div>
                            <select
                              className="border rounded px-1.5 py-1 text-sm w-full mb-2"
                              value={effectiveType}
                              onChange={event => {
                                setFilterDrafts(prev => ({
                                  ...prev,
                                  [column.key]: {
                                    type: event.target.value as FilterCondition['type'],
                                    value: draft.value,
                                  },
                                }))
                              }}
                            >
                              {allowedOps.map(op => (
                                <option key={op} value={op}>
                                  {getFilterLabel(op)}
                                </option>
                              ))}
                            </select>

                            <input
                              className="border rounded px-2 py-1 text-sm w-full"
                              placeholder={column.category === 'date' ? 'YYYY-MM-DD' : 'Value'}
                              type={inputType}
                              value={draft.value}
                              onChange={event => {
                                setFilterDrafts(prev => ({
                                  ...prev,
                                  [column.key]: { type: effectiveType, value: event.target.value },
                                }))
                              }}
                              onKeyDown={event => {
                                if (event.key === 'Enter') {
                                  applyColumnFilter(column.key, effectiveType)
                                }
                              }}
                            />

                            <div className="flex justify-between items-center mt-3">
                              {filtersObj[column.key] && (
                                <button
                                  className="text-xs text-slate-600 hover:underline"
                                  onClick={() => clearColumnFilter(column.key)}
                                >
                                  Clear
                                </button>
                              )}
                              <div className="flex-grow"></div>
                              <button
                                className="text-xs text-indigo-700 hover:underline"
                                onClick={() => applyColumnFilter(column.key, effectiveType)}
                              >
                                Apply
                              </button>
                            </div>
                          </div>
                        )}
                      </th>
                    )
                  })}
                </tr>
              </thead>
              <tbody>
                {displayedOrders.map((order, idx) => (
                  <tr
                    key={order.id}
                    className={`border-t transition ${
                      viewMode === 'add' || viewMode === 'remove' ? 'cursor-pointer' : ''
                    } ${
                      selectedOrderIds.has(order.id)
                        ? viewMode === 'remove'
                          ? 'bg-red-50'
                          : 'bg-indigo-50'
                        : idx % 2 === 0
                          ? 'bg-white hover:bg-slate-50'
                          : 'bg-slate-50 hover:bg-slate-100'
                    }`}
                    onClick={() => (viewMode === 'add' || viewMode === 'remove') && toggleOrderSelection(order.id)}
                  >
                    {(viewMode === 'add' || viewMode === 'remove') && (
                      <td className="px-4 py-3">
                        <input
                          type="checkbox"
                          checked={selectedOrderIds.has(order.id)}
                          onChange={() => toggleOrderSelection(order.id)}
                          onClick={event => event.stopPropagation()}
                          className="rounded"
                          disabled={viewMode === 'add' ? isLocked : isRemoveLocked}
                        />
                      </td>
                    )}
                    {ORDER_COLUMNS.map(column => (
                      <td key={column.key} className="px-4 py-3">
                        {renderOrderCell(order, column.key)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
        <div className="flex items-center justify-between border-t px-4 py-3 text-sm text-slate-600">
          <span>
            {filteredOrders.length === 0 ? 0 : effectivePage * pageSize + 1}–
            {Math.min((effectivePage + 1) * pageSize, filteredOrders.length)} of {filteredOrders.length} orders
          </span>
          <div className="flex items-center gap-3">
            <button
              className="border rounded px-3 py-1 disabled:opacity-50"
              disabled={effectivePage === 0}
              onClick={() => setOrderPage(effectivePage - 1)}
            >
              Previous
            </button>
            <span>
              Page {effectivePage + 1} of {pageCount}
            </span>
            <button
              className="border rounded px-3 py-1 disabled:opacity-50"
              disabled={effectivePage + 1 >= pageCount}
              onClick={() => setOrderPage(effectivePage + 1)}
            >
              Next
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
