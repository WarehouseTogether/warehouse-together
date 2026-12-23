import { confirmDialog } from '../lib/dialogs'
import React, { useState, useEffect, useRef } from 'react'
import { CheckCircle, Loader2, Package, AlertCircle, X, ArrowLeft } from 'lucide-react'
import * as api from '../lib/api'
import { http } from '../lib/http'
import { printReportPage } from '../lib/printReport'
import {
  assignPackingAllocations,
  cartonMoves,
  loadAllPackingRows,
  markSerialAllocations,
  replaceSerial,
  serialErrorEntries,
  serialErrorTargets,
  serialKey,
  serialUnits,
  serialsNamedInError,
  type SerialAllocation,
} from '../lib/packing'

// ============================================================================
// Types
// ============================================================================

type PackingConfig = {
  version: 1
  context: {
    printer: {
      mode: 'scan_label_printer' | 'none'
      require_document_printer_if_slip_enabled: boolean
      defaults: {
        label_printer_code: string | null
        document_printer_code: string | null
      }
      remember: 'local_storage' | 'session'
    }
  }
  source: {
    scan_target: 'container'
    prompt: string
    allowed_container_type_ids: string[]
    allow_null_container_type: boolean
    require_not_empty: boolean
  }
  requirements: {
    derive_from: 'tasks_by_container' | 'inventory_allocations'
    task_types?: string[]
    group_lines_by: 'product' | 'detail'
    table_columns: string[]
  }
  cartons: {
    enabled: boolean
    multi_carton: boolean
    carton_id: {
      mode: 'sequence_or_scan' | 'scan_only'
      sequence_code?: string
      scan_prompt?: string
      allow_manual_entry: boolean
    }
    carton_type: {
      required: boolean
      selection_mode: 'select' | 'fixed'
      allowed_type_ids: string[]
      default_type_id: string | null
    }
    weight: {
      mode: 'none' | 'optional_manual' | 'required_manual' | 'calculated'
      uom?: string
      min?: number
      max?: number
      calculated_from_product_master?: boolean
    }
  }
  confirmation: {
    mode: 'force_scan' | 'auto_full'
    qty: {
      mode: 'prompt' | 'auto'
      default?: number
      allow_partial: boolean
      allow_overpack: boolean
    }
  }
  movement: {
    pack_to_location_id: string
    api: {
      move_loose: string
      move_container: string
    }
  }
  post_carton_close: {
    destination: {
      mode: 'scan_location_or_confirm' | 'confirm_only' | 'scan_location'
      scan_prompt?: string
      allowed_location_ids: string[]
      default_location_id: string | null
    }
    printing: {
      label: {
        enabled: boolean
        page_name: string
        template_code?: string
        copies: number
      }
      packing_slip: {
        enabled: boolean
        page_name?: string
        template_code?: string
        copies?: number
      }
      allow_reprint: boolean
    }
  }
  mixed_tote_packing?: {
    enabled: boolean
    quantity_mode: 'prompt' | 'auto_full_for_order_line'
    auto_complete_single_line_orders: boolean
    fallback_to_standard_dialog_for_multi_line_orders: boolean
  }
}

type Container = {
  id: string
  type_id: string | null
  location_id: string | null
}

type ScannedProduct = { id: string; name?: string; description?: string }

type InventoryRow = {
  id: number
  product_id: string
  container_id: string | null
  location_id: string | null
  quantity: number
  allocated_quantity?: number
  serial_number?: string | null
  allocations?: Array<{
    id: number
    orderline_id: string
    order_id?: string | null
    product_id?: string | null
    quantity: number
    status: string
    orderline?: {
      id: string
      order_id?: string | null
      orderid?: string | null
      product_id?: string
      quantity?: number
    }
  }>
  product?: {
    id: string
    name?: string
    description?: string
    base_uom_code?: string
    weight?: number
    cube?: number
    height?: number
    width?: number
    length?: number
    serial_capture?: string
  }
}

type AllocationInfo = {
  id: number
  quantity: number
  orderlineId: string
  orderId: string | null
  // The serial already on the stock line; units without one may need a scan.
  serialNumber?: string | null
}

type PackingRequirement = {
  productId: string
  productName: string
  qtyRequired: number
  qtyPacked: number
  orderlineIds: string[]
  orderIds: string[]
  allocations: AllocationInfo[]
  locationId: string | null
  serialCapture?: string
}

type PackedItem = {
  productId: string
  productName: string
  quantity: number
  packedAt: Date
  orderId?: string | null
  allocations: SerialAllocation[]
  // One scan per unit of the allocations marked serialRequired, in order.
  serialNumbers?: string[]
}

type CompletedCarton = {
  cartonId: string
  items: PackedItem[]
  weight?: number
  orderIds?: string[]
  sourceTote?: string
}

type WorkflowStep = 'printer_setup' | 'scan_tote' | 'packing' | 'carton_destination' | 'carton_identifier' | 'complete'

type Props = {
  pageName: string
  urlParams?: Record<string, string>
  pageConfig: {
    page: {
      id: number
      name: string
      alias: string
      type: string
    }
    config: {
      packing_config?: PackingConfig
      [key: string]: any
    }
  }
  setTopTitle?: (title: string | null) => void
}

type PendingCarton = {
  typeId: string
  weightUom: string | null
  cartonId: string
  destinationId: string
  weight?: number
  items: PackedItem[]
  requirements: PackingRequirement[]
  moves: Map<number, number>
  closed?: boolean
  labelQueued?: boolean
  // A supervisor's approval of IN_OUT serials not recorded as in the warehouse.
  serialOverride?: { reason: string }
}

type SerialPrompt = {
  productId: string
  productName: string
  quantity: number
  orderId?: string | null
  allocations: SerialAllocation[]
  units: number
  serials: string[]
  autoComplete?: boolean
}

type SerialProblem = {
  message: string
  rescan: string[]
  canOverride: boolean
}

// ============================================================================
// Component
// ============================================================================

export default function PackingBench({ pageName, urlParams, pageConfig, setTopTitle }: Props) {
  // Initialization
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [packingConfig, setPackingConfig] = useState<PackingConfig | null>(null)

  // Workflow state
  const [workflowStep, setWorkflowStep] = useState<WorkflowStep>('printer_setup')

  // Printers
  const [printers, setPrinters] = useState<{ label?: api.Printer; document?: api.Printer }>({})

  // Source container
  const [sourceContainer, setSourceContainer] = useState<Container | null>(null)
  const [sourceLocationId, setSourceLocationId] = useState<string | null>(null)
  const [sourceInventory, setSourceInventory] = useState<InventoryRow[]>([])
  const [requiredItems, setRequiredItems] = useState<PackingRequirement[]>([])

  // Active carton (staging - not committed yet)
  const [stagedItems, setStagedItems] = useState<PackedItem[]>([])
  const [currentCartonNumber, setCurrentCartonNumber] = useState(1)
  const [isPacking, setIsPacking] = useState(false) // true after first item scanned

  // Completed cartons
  const [completedCartons, setCompletedCartons] = useState<CompletedCarton[]>([])

  // Scanning
  const [scanInput, setScanInput] = useState('')
  const [scanning, setScanning] = useState(false)
  const scanBusyRef = useRef(false)
  const [scanMode, setScanMode] = useState<'tote' | 'product' | 'location' | 'carton'>('tote')
  const [productCandidates, setProductCandidates] = useState<ScannedProduct[]>([])
  const [lastError, setLastError] = useState<string | null>(null)
  const [qtyPrompt, setQtyPrompt] = useState<{
    productId: string
    productName: string
    max: number
    orderId?: string | null
    autoComplete?: boolean
  } | null>(null)
  const [qtyInput, setQtyInput] = useState('')
  const [packingMode, setPackingMode] = useState<'standard' | 'mixed_tote'>('standard')
  const [mixedOrderCandidates, setMixedOrderCandidates] = useState<
    Array<{ orderId: string; productId: string; productName: string; remaining: number }>
  >([])
  const [orderLineCounts, setOrderLineCounts] = useState<Record<string, number>>({})
  const [editingIndex, setEditingIndex] = useState<number | null>(null)
  const [editQtyInput, setEditQtyInput] = useState('')
  const [serialPrompt, setSerialPrompt] = useState<SerialPrompt | null>(null)
  const [serialInput, setSerialInput] = useState('')
  const [serialError, setSerialError] = useState<string | null>(null)
  const [serialProblem, setSerialProblem] = useState<SerialProblem | null>(null)
  const [overrideReason, setOverrideReason] = useState('')
  const [serialNotices, setSerialNotices] = useState<string[]>([])

  // Operations
  const [completingCarton, setCompletingCarton] = useState(false)
  const pendingCartonRef = useRef<PendingCarton | null>(null)
  const [cartonProgress, setCartonProgress] = useState<{ cartonId: string; moved: number; total: number } | null>(null)
  const cartonBusyRef = useRef(false)
  const [cartonScanRequest, setCartonScanRequest] = useState<{
    destinationId: string
    weight?: number
    items: PackedItem[]
    requirements: PackingRequirement[]
  } | null>(null)
  const [weightPrompt, setWeightPrompt] = useState(false)
  const [weightInput, setWeightInput] = useState('')
  const [collectedWeight, setCollectedWeight] = useState<number | undefined>()

  // Refs
  const scanInputRef = useRef<HTMLInputElement>(null)
  const qtyInputRef = useRef<HTMLInputElement>(null)
  const serialInputRef = useRef<HTMLInputElement>(null)
  const weightInputRef = useRef<HTMLInputElement>(null)

  // ============================================================================
  // Title bar sync
  // ============================================================================

  useEffect(() => {
    if (!setTopTitle) return
    if (sourceContainer) {
      setTopTitle(`Packing: ${sourceContainer.id}`)
    } else {
      setTopTitle(null) // fall back to default page title
    }
    return () => setTopTitle(null)
  }, [sourceContainer, setTopTitle])

  // ============================================================================
  // Initialization
  // ============================================================================

  useEffect(() => {
    initializeWorkflow()
  }, [])

  async function initializeWorkflow() {
    try {
      setLoading(true)
      setError(null)

      // Validate config exists
      const userConfig = pageConfig.config?.packing_config
      if (!userConfig) {
        throw new Error(
          'Missing packing_config in page configuration. Please configure the page via Settings → Packing Config tab.'
        )
      }

      // Validate required fields
      if (!userConfig.movement?.pack_to_location_id) {
        throw new Error(
          'Missing required field: Pack to Location ID. Please go to Settings → Packing Config → Packing Behavior tab and enter a location ID.'
        )
      }

      // Merge with defaults to ensure all required fields exist
      const config: PackingConfig = {
        version: 1,
        context: {
          printer: {
            mode: userConfig.context?.printer?.mode || 'none',
            require_document_printer_if_slip_enabled:
              userConfig.context?.printer?.require_document_printer_if_slip_enabled ?? false,
            defaults: {
              label_printer_code: userConfig.context?.printer?.defaults?.label_printer_code || null,
              document_printer_code: userConfig.context?.printer?.defaults?.document_printer_code || null,
            },
            remember: userConfig.context?.printer?.remember || 'local_storage',
          },
        },
        source: {
          scan_target: 'container',
          prompt: userConfig.source?.prompt || 'Scan tote to pack',
          allowed_container_type_ids: userConfig.source?.allowed_container_type_ids || [],
          allow_null_container_type: userConfig.source?.allow_null_container_type ?? true,
          require_not_empty: userConfig.source?.require_not_empty ?? true,
        },
        requirements: {
          derive_from: userConfig.requirements?.derive_from || 'inventory_allocations',
          group_lines_by: userConfig.requirements?.group_lines_by || 'product',
          table_columns: userConfig.requirements?.table_columns || [
            'product_id',
            'product_name',
            'required',
            'packed',
            'remaining',
          ],
        },
        cartons: {
          enabled: userConfig.cartons?.enabled ?? true,
          multi_carton: userConfig.cartons?.multi_carton ?? true,
          carton_id: {
            mode: userConfig.cartons?.carton_id?.mode || 'sequence_or_scan',
            sequence_code: userConfig.cartons?.carton_id?.sequence_code,
            scan_prompt: userConfig.cartons?.carton_id?.scan_prompt,
            allow_manual_entry: userConfig.cartons?.carton_id?.allow_manual_entry ?? false,
          },
          carton_type: {
            required: userConfig.cartons?.carton_type?.required ?? false,
            selection_mode: userConfig.cartons?.carton_type?.selection_mode || 'fixed',
            allowed_type_ids: userConfig.cartons?.carton_type?.allowed_type_ids || ['carton'],
            default_type_id: userConfig.cartons?.carton_type?.default_type_id || 'carton',
          },
          weight: {
            mode: userConfig.cartons?.weight?.mode || 'none',
            uom: userConfig.cartons?.weight?.uom,
            min: userConfig.cartons?.weight?.min,
            max: userConfig.cartons?.weight?.max,
          },
        },
        confirmation: {
          mode: userConfig.confirmation?.mode || 'auto_full',
          qty: {
            mode: userConfig.confirmation?.qty?.mode || 'auto',
            default: userConfig.confirmation?.qty?.default,
            allow_partial: userConfig.confirmation?.qty?.allow_partial ?? true,
            allow_overpack: userConfig.confirmation?.qty?.allow_overpack ?? false,
          },
        },
        movement: {
          pack_to_location_id: userConfig.movement.pack_to_location_id,
          api: {
            move_loose: userConfig.movement?.api?.move_loose || '/api/move/move-loose',
            move_container: userConfig.movement?.api?.move_container || '/api/containers/movements',
          },
        },
        post_carton_close: {
          destination: {
            mode: userConfig.post_carton_close?.destination?.mode || 'confirm_only',
            scan_prompt: userConfig.post_carton_close?.destination?.scan_prompt,
            allowed_location_ids: userConfig.post_carton_close?.destination?.allowed_location_ids || [],
            default_location_id:
              userConfig.post_carton_close?.destination?.default_location_id || userConfig.movement.pack_to_location_id,
          },
          printing: {
            label: {
              enabled: userConfig.post_carton_close?.printing?.label?.enabled ?? false,
              page_name:
                userConfig.post_carton_close?.printing?.label?.page_name ||
                userConfig.post_carton_close?.printing?.label?.template_code ||
                'carton_label',
              template_code: userConfig.post_carton_close?.printing?.label?.template_code,
              copies: userConfig.post_carton_close?.printing?.label?.copies || 1,
            },
            packing_slip: {
              enabled: userConfig.post_carton_close?.printing?.packing_slip?.enabled ?? false,
              page_name:
                userConfig.post_carton_close?.printing?.packing_slip?.page_name ||
                userConfig.post_carton_close?.printing?.packing_slip?.template_code ||
                'packing_slip',
              template_code: userConfig.post_carton_close?.printing?.packing_slip?.template_code,
              copies: userConfig.post_carton_close?.printing?.packing_slip?.copies || 1,
            },
            allow_reprint: userConfig.post_carton_close?.printing?.allow_reprint ?? true,
          },
        },
        mixed_tote_packing: {
          enabled: userConfig.mixed_tote_packing?.enabled ?? false,
          quantity_mode: userConfig.mixed_tote_packing?.quantity_mode || 'prompt',
          auto_complete_single_line_orders: userConfig.mixed_tote_packing?.auto_complete_single_line_orders ?? true,
          fallback_to_standard_dialog_for_multi_line_orders:
            userConfig.mixed_tote_packing?.fallback_to_standard_dialog_for_multi_line_orders ?? true,
        },
      }

      setPackingConfig(config)

      // Check if we need printer setup
      if (config.context.printer.mode === 'scan_label_printer') {
        await setupPrinters(config)
        setWorkflowStep('scan_tote')
      } else {
        setWorkflowStep('scan_tote')
      }

      const savedClose = localStorage.getItem(`packing_close_${pageName}`)
      if (savedClose) {
        const saved = JSON.parse(savedClose)
        const pending = {
          ...saved.pending,
          items: saved.pending.items.map((item: PackedItem) => ({ ...item, packedAt: new Date(item.packedAt) })),
          moves: new Map<number, number>(saved.pending.moves),
        }
        pendingCartonRef.current = pending
        setSourceContainer(saved.sourceContainer)
        setRequiredItems(pending.requirements)
        setStagedItems(pending.items)
        setIsPacking(true)
        const total = [...pending.moves.values()].reduce((sum, qty) => sum + qty, 0)
        setCartonProgress({ cartonId: pending.cartonId, moved: pending.closed ? total : 0, total })
        setWorkflowStep('packing')
        setScanMode('product')
      }
      setLoading(false)
    } catch (err: any) {
      setError(err.message || 'Failed to initialize packing workflow')
      setLoading(false)
    }
  }

  async function setupPrinters(config: PackingConfig) {
    const storedPrinters =
      config.context.printer.remember === 'local_storage'
        ? JSON.parse(localStorage.getItem(`packing_printers_${pageName}`) || '{}')
        : {}

    let labelPrinter = storedPrinters.label
    let documentPrinter = storedPrinters.document

    // Load label printer
    if (config.context.printer.defaults.label_printer_code && !labelPrinter) {
      const printer = await api.findPrinterByCode(config.context.printer.defaults.label_printer_code)
      if (!printer) {
        throw new Error(`Label printer '${config.context.printer.defaults.label_printer_code}' not found`)
      }
      labelPrinter = printer
    }

    // Load document printer if required
    if (
      config.post_carton_close.printing.packing_slip.enabled &&
      config.context.printer.require_document_printer_if_slip_enabled &&
      config.context.printer.defaults.document_printer_code &&
      !documentPrinter
    ) {
      const printer = await api.findPrinterByCode(config.context.printer.defaults.document_printer_code)
      if (!printer) {
        throw new Error(`Document printer '${config.context.printer.defaults.document_printer_code}' not found`)
      }
      documentPrinter = printer
    }

    const printerData = {
      ...(labelPrinter && { label: labelPrinter }),
      ...(documentPrinter && { document: documentPrinter }),
    }

    setPrinters(printerData)

    if (config.context.printer.remember === 'local_storage') {
      localStorage.setItem(`packing_printers_${pageName}`, JSON.stringify(printerData))
    }
  }

  function getPackedQtyForOrderProduct(orderId: string | null, productId: string, items = stagedItems) {
    return items
      .filter(item => item.productId === productId && (orderId ? item.orderId === orderId : true))
      .reduce((sum, item) => sum + item.quantity, 0)
  }

  function getOrderProductRequired(orderId: string, productId: string) {
    const req = requiredItems.find(item => item.productId === productId)
    if (!req) return 0
    return req.allocations.filter(alloc => alloc.orderId === orderId).reduce((sum, alloc) => sum + alloc.quantity, 0)
  }

  function getOrderProductIds(orderId: string) {
    return requiredItems
      .filter(req => req.allocations.some(alloc => alloc.orderId === orderId))
      .map(req => req.productId)
  }

  function getKnownOrderLineCount(orderId: string) {
    return orderLineCounts[orderId] ?? getOrderProductIds(orderId).length
  }

  function getMixedCandidates(productId: string, productName: string) {
    const req = requiredItems.find(item => item.productId === productId)
    if (!req) return []

    const byOrder = new Map<string, number>()
    for (const alloc of req.allocations) {
      if (!alloc.orderId) continue
      byOrder.set(alloc.orderId, (byOrder.get(alloc.orderId) || 0) + alloc.quantity)
    }

    return Array.from(byOrder.entries())
      .map(([orderId, required]) => ({
        orderId,
        productId,
        productName,
        remaining: required - getPackedQtyForOrderProduct(orderId, productId),
      }))
      .filter(candidate => candidate.remaining > 0)
      .sort((a, b) => a.orderId.localeCompare(b.orderId))
  }

  function isSingleLineOrderComplete(orderId: string, items = stagedItems) {
    const productIds = getOrderProductIds(orderId)
    if (productIds.length !== 1) return false
    const productId = productIds[0]
    return getPackedQtyForOrderProduct(orderId, productId, items) >= getOrderProductRequired(orderId, productId)
  }

  // ============================================================================
  // Scan Handling
  // ============================================================================

  async function handleScan() {
    if (!scanInput.trim() || !packingConfig || scanBusyRef.current || cartonBusyRef.current || pendingCartonRef.current)
      return
    scanBusyRef.current = true
    setScanning(true)

    const scanned = scanInput.trim()
    setScanInput('')
    setLastError(null)

    try {
      if (scanMode === 'tote') {
        await handleToteScan(scanned)
      } else if (scanMode === 'product') {
        await handleProductScan(scanned)
      } else if (scanMode === 'carton' && cartonScanRequest) {
        if (scanned === sourceContainer?.id) throw new Error('Scan a new carton, not the source tote')
        await finalizeCarton(
          cartonScanRequest.destinationId,
          cartonScanRequest.weight,
          cartonScanRequest.items,
          cartonScanRequest.requirements,
          scanned
        )
      } else if (scanMode === 'location') {
        await handleLocationScan(scanned)
      }
    } catch (err: any) {
      setLastError(err.message || 'Scan failed')
      setTimeout(() => scanInputRef.current?.focus(), 100)
    } finally {
      scanBusyRef.current = false
      setScanning(false)
    }
  }

  async function handleToteScan(containerId: string) {
    if (!packingConfig) return

    // Validate container exists (direct ID lookup)
    let container: Container
    try {
      const containerResp = await http.get<{ data: Container }>(`/api/containers/${encodeURIComponent(containerId)}`)
      container = containerResp.data
    } catch (err: any) {
      if (err.status === 404) {
        throw new Error(`Container ${containerId} not found`)
      }
      throw err
    }

    const allowedTypes = packingConfig.source.allowed_container_type_ids
    if (container.type_id == null) {
      if (!packingConfig.source.allow_null_container_type)
        throw new Error('Untyped containers are not allowed for packing')
    } else if (allowedTypes.length > 0 && !allowedTypes.includes(container.type_id)) {
      throw new Error('Container type not allowed for packing')
    }

    // Load inventory
    const inventory = await loadAllPackingRows<InventoryRow>(
      url => http.get(url),
      `/api/inventory?filter[container_id]=${encodeURIComponent(containerId)}&include=product,allocations`
    )

    const closed = await loadAllPackingRows<any>(
      url => http.get(url),
      `/api/containers?filter[packed_from_container_id]=${encodeURIComponent(containerId)}&sort=-created_at&include=type`
    )
    const recovered = closed
      .filter(row => row.packing_close)
      .map(row => ({
        cartonId: row.id,
        items: [],
        sourceTote: containerId,
        weight: row.packing_close.request.weight ?? undefined,
        orderIds: row.packing_close.order_ids || [],
      }))
    setCompletedCartons(recovered)
    if (inventory.length === 0 && recovered.length) {
      setSourceContainer(container)
      setRequiredItems([])
      setWorkflowStep('complete')
      return
    }

    if (packingConfig.source.require_not_empty && inventory.length === 0) {
      throw new Error(`Container ${containerId} is empty`)
    }

    // Check for unallocated inventory
    const unallocated = inventory.filter(inv => {
      // Check if allocated_quantity field exists and is > 0
      if (inv.allocated_quantity !== undefined) {
        return inv.allocated_quantity === 0
      }
      // Fallback: check allocations array
      return !inv.allocations || inv.allocations.length === 0
    })
    if (unallocated.length > 0) {
      throw new Error(`Container has unallocated inventory. Cannot pack.`)
    }

    // Resolve source location: prefer inventory location, fall back to container location
    const invLocations = new Set(inventory.map(inv => inv.location_id).filter(Boolean))
    if (invLocations.size > 1) {
      throw new Error(`Container inventory in multiple locations. Contact supervisor.`)
    }
    const resolvedLocationId = invLocations.size === 1 ? [...invLocations][0]! : container.location_id
    if (!resolvedLocationId) {
      throw new Error(
        `Cannot determine location for container ${containerId}. Ensure the container has a location assigned.`
      )
    }

    // Build requirements from allocations
    const requirements: PackingRequirement[] = []
    const productMap = new Map<string, PackingRequirement>()

    for (const inv of inventory) {
      if (!inv.product) continue

      const productId = inv.product_id
      const productName = inv.product.description || inv.product.name || productId

      if (!productMap.has(productId)) {
        productMap.set(productId, {
          productId,
          productName,
          qtyRequired: 0,
          qtyPacked: 0,
          orderlineIds: [],
          orderIds: [],
          allocations: [],
          locationId: inv.location_id,
          serialCapture: inv.product.serial_capture,
        })
      }

      const req = productMap.get(productId)!

      // Build allocations list from the inventory row
      if (inv.allocations && inv.allocations.length > 0) {
        for (const alloc of inv.allocations) {
          const orderId = alloc.order_id || alloc.orderline?.order_id || alloc.orderline?.orderid || null
          req.qtyRequired += alloc.quantity
          req.allocations.push({
            id: alloc.id,
            quantity: alloc.quantity,
            orderlineId: alloc.orderline_id,
            orderId,
            serialNumber: inv.serial_number ?? null,
          })
          if (!req.orderlineIds.includes(alloc.orderline_id)) {
            req.orderlineIds.push(alloc.orderline_id)
          }
          if (orderId && !req.orderIds.includes(orderId)) {
            req.orderIds.push(orderId)
          }
        }
      } else if (inv.allocated_quantity !== undefined && inv.allocated_quantity > 0) {
        req.qtyRequired += inv.allocated_quantity
      }
    }

    const reqList = Array.from(productMap.values())

    if (reqList.length === 0) {
      throw new Error(`No valid requirements found for container`)
    }

    const allocatedOrderIds = new Set(reqList.flatMap(req => req.orderIds).filter(Boolean))
    const shouldUseMixedTote = packingConfig.mixed_tote_packing?.enabled && allocatedOrderIds.size > 1
    if (shouldUseMixedTote && !packingConfig.cartons.multi_carton) {
      throw new Error(
        'This tote needs separate cartons for its orders. Use a packing bench that allows multiple cartons per tote.'
      )
    }

    setSourceContainer(container)
    setSourceLocationId(resolvedLocationId)
    setSourceInventory(inventory)
    setRequiredItems(reqList)
    if (shouldUseMixedTote) {
      const counts: Record<string, number> = {}
      await Promise.all(
        Array.from(allocatedOrderIds).map(async orderId => {
          const fallbackCount = reqList.filter(req => req.orderIds.includes(orderId)).length
          try {
            const orderResp = await http.get<{ data: { orderlines?: any[] } }>(
              `/api/orders/${encodeURIComponent(orderId)}`
            )
            counts[orderId] = orderResp.data?.orderlines?.length || fallbackCount
          } catch {
            counts[orderId] = fallbackCount
          }
        })
      )
      setOrderLineCounts(counts)
    } else {
      setOrderLineCounts({})
    }
    setPackingMode(shouldUseMixedTote ? 'mixed_tote' : 'standard')
    setScanMode('product')
    setWorkflowStep('packing')
  }

  async function handleProductScan(code: string) {
    if (!packingConfig || !sourceContainer) return

    try {
      // Lookup product (GET with query parameter)
      const products = await loadAllPackingRows<ScannedProduct>(
        url => http.get(url),
        `/api/products?filter[code]=${encodeURIComponent(code)}`
      )

      if (!products.length) {
        throw new Error(`Product ${code} not found`)
      }

      if (products.length > 1) {
        setProductCandidates(products)
        return
      }
      await stageScannedProduct(products[0])
    } catch (err: any) {
      const msg = err.message || String(err)
      throw new Error(msg.startsWith('Product') ? msg : `Product scan failed: ${msg}`)
    }
  }

  async function stageScannedProduct(product: ScannedProduct) {
    if (!packingConfig) return
    setProductCandidates([])
    try {
      const productName = product.description || product.name || product.id

      if (packingMode === 'mixed_tote') {
        const candidates = getMixedCandidates(product.id, productName)
        if (candidates.length === 0) {
          throw new Error(`No open order needs ${productName} in this tote`)
        }
        if (candidates.length > 1) {
          setMixedOrderCandidates(candidates)
          return
        }
        await startMixedOrderPack(candidates[0])
        return
      }

      // Find in requirements
      const requirement = requiredItems.find(r => r.productId === product.id)
      if (!requirement) {
        throw new Error(`Product ${productName} not expected in this tote`)
      }

      const remaining = requirement.qtyRequired - requirement.qtyPacked
      if (remaining <= 0) {
        throw new Error(`Product ${productName} already fully packed`)
      }

      // Check if we need quantity prompt
      if (packingConfig.confirmation.mode === 'force_scan' || packingConfig.confirmation.qty.mode === 'prompt') {
        setQtyPrompt({ productId: product.id, productName, max: remaining })
        setTimeout(() => qtyInputRef.current?.focus(), 100)
      } else {
        // Auto-pack full quantity
        const qtyToPack = packingConfig.confirmation.qty.default || remaining
        await packItem(product.id, productName, Math.min(qtyToPack, remaining), requirement.locationId)
      }
    } catch (err: any) {
      // Re-throw with context, but avoid double-wrapping
      const msg = err.message || String(err)
      throw new Error(msg.startsWith('Product') ? msg : `Product scan failed: ${msg}`)
    }
  }

  async function startMixedOrderPack(candidate: {
    orderId: string
    productId: string
    productName: string
    remaining: number
  }) {
    if (!packingConfig) return

    setMixedOrderCandidates([])
    assertCartonOrder(candidate.orderId)
    const autoComplete =
      packingConfig.mixed_tote_packing?.auto_complete_single_line_orders &&
      getKnownOrderLineCount(candidate.orderId) === 1

    if (packingConfig.mixed_tote_packing?.quantity_mode === 'auto_full_for_order_line') {
      await packItem(candidate.productId, candidate.productName, candidate.remaining, null, candidate.orderId, {
        autoComplete,
      })
      return
    }

    setQtyInput(String(candidate.remaining))
    setQtyPrompt({
      productId: candidate.productId,
      productName: candidate.productName,
      max: candidate.remaining,
      orderId: candidate.orderId,
      autoComplete,
    })
    setTimeout(() => qtyInputRef.current?.focus(), 100)
  }

  async function handleQtySubmit() {
    if (!qtyPrompt || !packingConfig) return

    const qty = parseInt(qtyInput, 10)
    if (isNaN(qty) || qty <= 0) {
      setLastError('Invalid quantity')
      return
    }

    if (qty > qtyPrompt.max) {
      setLastError(`Only ${qtyPrompt.max} needed`)
      return
    }

    const requirement = requiredItems.find(r => r.productId === qtyPrompt.productId)
    if (!requirement) {
      setLastError('Requirement not found')
      return
    }

    setQtyInput('')
    setQtyPrompt(null)

    await packItem(
      qtyPrompt.productId,
      qtyPrompt.productName || requirement.productName,
      qty,
      requirement.locationId,
      qtyPrompt.orderId,
      { autoComplete: qtyPrompt.autoComplete }
    )
    scanInputRef.current?.focus()
  }

  function assertCartonOrder(orderId?: string | null, items = stagedItems) {
    if (packingMode === 'mixed_tote' && (!orderId || items.some(item => item.orderId !== orderId))) {
      throw new Error('Complete the current carton before packing a different order')
    }
  }

  async function packItem(
    productId: string,
    productName: string,
    quantity: number,
    fromLocationId: string | null,
    orderId?: string | null,
    options?: { autoComplete?: boolean }
  ) {
    if (!packingConfig || !sourceContainer) return
    if (pendingCartonRef.current || cartonBusyRef.current || cartonScanRequest)
      throw new Error('Finish the current carton before staging more stock')
    assertCartonOrder(orderId)

    // Determine which allocations this pack consumes
    const requirement = requiredItems.find(r => r.productId === productId)
    const packedAllocations = markSerialAllocations(
      assignPackingAllocations(requirement?.allocations || [], stagedItems, quantity, orderId),
      requirement?.allocations || [],
      requirement?.serialCapture
    )
    const units = serialUnits(packedAllocations)
    if (units > 0) {
      // Stage the item once every unit without a serial has been scanned.
      setSerialPrompt({
        productId,
        productName,
        quantity,
        orderId,
        allocations: packedAllocations,
        units,
        serials: [],
        autoComplete: options?.autoComplete,
      })
      setSerialInput('')
      setSerialError(null)
      setTimeout(() => serialInputRef.current?.focus(), 100)
      return
    }
    await stagePackedItem({ productId, productName, quantity, orderId, allocations: packedAllocations }, options)
  }

  async function stagePackedItem(item: Omit<PackedItem, 'packedAt'>, options?: { autoComplete?: boolean }) {
    if (!packingConfig || !sourceContainer) return
    const { productId, quantity, orderId } = item
    const packedItem: PackedItem = { ...item, packedAt: new Date() }
    const nextStagedItems = [...stagedItems, packedItem]
    const nextRequiredItems = requiredItems.map(req =>
      req.productId === productId ? { ...req, qtyPacked: req.qtyPacked + quantity } : req
    )

    // Stage item in memory (no API call yet)
    setStagedItems(nextStagedItems)

    // Update requirements (visual only - not committed)
    setRequiredItems(nextRequiredItems)

    // Show carton UI after first item
    if (!isPacking) {
      setIsPacking(true)
    }

    if (
      packingMode === 'mixed_tote' &&
      orderId &&
      options?.autoComplete &&
      isSingleLineOrderComplete(orderId, nextStagedItems)
    ) {
      const destinationId =
        packingConfig.post_carton_close.destination.default_location_id || packingConfig.movement.pack_to_location_id
      await finalizeCarton(destinationId, undefined, nextStagedItems, nextRequiredItems)
    }
  }

  // Serials already scanned for this product in the carton; the server
  // rejects a repeat, so catch it at the scan (case-insensitively).
  function cartonSerialKeys(productId: string, items = stagedItems) {
    return new Set(
      items.filter(item => item.productId === productId).flatMap(item => (item.serialNumbers || []).map(serialKey))
    )
  }

  async function handleSerialScan() {
    if (!serialPrompt) return
    const serial = serialInput.trim()
    setSerialInput('')
    if (!serial) return
    const key = serialKey(serial)
    if (serialPrompt.serials.some(s => serialKey(s) === key) || cartonSerialKeys(serialPrompt.productId).has(key)) {
      setSerialError(`Serial ${serial} has already been scanned`)
      return
    }
    setSerialError(null)
    const serials = [...serialPrompt.serials, serial]
    if (serials.length < serialPrompt.units) {
      setSerialPrompt({ ...serialPrompt, serials })
      return
    }
    const prompt = serialPrompt
    setSerialPrompt(null)
    await stagePackedItem(
      {
        productId: prompt.productId,
        productName: prompt.productName,
        quantity: prompt.quantity,
        orderId: prompt.orderId,
        allocations: prompt.allocations,
        serialNumbers: serials,
      },
      { autoComplete: prompt.autoComplete }
    )
    scanInputRef.current?.focus()
  }

  function updatePendingItems(items: PackedItem[]) {
    setStagedItems(items)
    const pending = pendingCartonRef.current
    if (pending) {
      pending.items = items
      savePendingCarton(pending)
    }
  }

  async function handleSerialRescan() {
    const pending = pendingCartonRef.current
    if (!serialProblem || !pending) return
    const serial = serialInput.trim()
    setSerialInput('')
    if (!serial) return
    const wrong = serialProblem.rescan[0]
    const item = pending.items.find(it => it.serialNumbers?.some(s => serialKey(s) === serialKey(wrong)))
    const others = new Set(
      pending.items
        .filter(it => it.productId === item?.productId)
        .flatMap(it => it.serialNumbers || [])
        .filter(s => serialKey(s) !== serialKey(wrong))
        .map(serialKey)
    )
    if (others.has(serialKey(serial))) {
      setSerialError(`Serial ${serial} has already been scanned`)
      return
    }
    setSerialError(null)
    updatePendingItems(replaceSerial(pending.items, wrong, serial))
    const rescan = serialProblem.rescan.slice(1)
    if (rescan.length) {
      setSerialProblem({ ...serialProblem, rescan })
      return
    }
    setSerialProblem(null)
    await retrySerialClose()
  }

  async function handleSerialOverride() {
    const pending = pendingCartonRef.current
    const reason = overrideReason.trim()
    if (!pending || !reason) {
      setSerialError('Enter the reason for the override')
      return
    }
    // The override is part of the close request; the server checks the
    // supervisor permission and records who approved it.
    pending.serialOverride = { reason }
    savePendingCarton(pending)
    setOverrideReason('')
    setSerialProblem(null)
    await retrySerialClose()
  }

  async function retrySerialClose() {
    const pending = pendingCartonRef.current
    if (!pending) return
    try {
      setLastError(null)
      await finalizeCarton(pending.destinationId, pending.weight)
    } catch (err: any) {
      setLastError(err.message || 'Failed to complete carton')
    }
  }

  function abandonSerialClose() {
    // Nothing was saved: the server rejected the whole close. Return to
    // staging with the scans kept, as for any other rejected close.
    localStorage.removeItem(`packing_close_${pageName}`)
    pendingCartonRef.current = null
    setCartonProgress(null)
    setSerialProblem(null)
    setSerialError(null)
    setOverrideReason('')
    setWorkflowStep('packing')
    setScanMode('product')
    scanInputRef.current?.focus()
  }

  // The server rejected the serials of these allocations as a whole (a wrong
  // count, say): drop the close and unstage the items, so the operator packs
  // them again and scans every serial afresh.
  function reenterSerials(message: string, allocations: (number | 'all')[]) {
    const pending = pendingCartonRef.current
    const items = pending?.items || stagedItems
    const all = allocations.includes('all')
    const affected = items.filter(
      item =>
        item.serialNumbers?.length &&
        (all || item.allocations.some(allocation => allocations.includes(allocation.allocationId)))
    )
    abandonSerialClose()
    if (!affected.length) {
      setLastError(message)
      return
    }
    setStagedItems(items.filter(item => !affected.includes(item)))
    setRequiredItems(prev =>
      prev.map(req => {
        const removed = affected.filter(item => item.productId === req.productId)
        return removed.length
          ? { ...req, qtyPacked: req.qtyPacked - removed.reduce((sum, item) => sum + item.quantity, 0) }
          : req
      })
    )
    const names = [...new Set(affected.map(item => item.productName))].join(', ')
    setLastError(`${message.replace(/\.$/, '')}. Pack ${names} again to scan its serials.`)
  }

  // Find the scans a rejected close blames. Messages that name no serial (an
  // unreadable scan, a GTIN mismatch) are checked against the serial lookup.
  async function serialsToRescan(message: string, items: PackedItem[]) {
    const scans = items.flatMap(item => item.serialNumbers || [])
    if (!scans.length || !/serial|gtin/i.test(message)) return []
    const named = serialsNamedInError(message, scans)
    if (named.length) return /more than once/i.test(message) ? named.slice(-1) : named
    const invalid: string[] = []
    for (const item of items) {
      for (const serial of item.serialNumbers || []) {
        try {
          await http.get(`/api/serials/${encodeURIComponent(item.productId)}/${encodeURIComponent(serial)}`)
        } catch (err: any) {
          if (err?.status === 422) invalid.push(serial)
        }
      }
    }
    return invalid
  }

  function handleRemoveStagedItem(index: number) {
    if (pendingCartonRef.current || cartonBusyRef.current || cartonScanRequest) return
    const item = stagedItems[index]
    setRequiredItems(prev =>
      prev.map(req => (req.productId === item.productId ? { ...req, qtyPacked: req.qtyPacked - item.quantity } : req))
    )
    setStagedItems(prev => prev.filter((_, i) => i !== index))
  }

  function handleEditStagedQty(index: number, newQty: number) {
    if (pendingCartonRef.current || cartonBusyRef.current || cartonScanRequest) return
    const item = stagedItems[index]
    if (item.serialNumbers?.length) {
      setLastError(
        `Remove ${item.productName} and pack it again to change the quantity; its serials are scanned per unit`
      )
      return
    }
    const requirement = requiredItems.find(req => req.productId === item.productId)
    try {
      const allocations = assignPackingAllocations(
        requirement?.allocations || [],
        stagedItems.filter((_, i) => i !== index),
        newQty,
        item.orderId
      )
      const diff = newQty - item.quantity
      setRequiredItems(prev =>
        prev.map(req => (req.productId === item.productId ? { ...req, qtyPacked: req.qtyPacked + diff } : req))
      )
      setStagedItems(prev => prev.map((it, i) => (i === index ? { ...it, quantity: newQty, allocations } : it)))
    } catch (err: any) {
      setLastError(err.message)
    }
  }

  async function handleLocationScan(locationId: string) {
    if (!packingConfig) return

    // Validate location exists (direct ID lookup)
    try {
      await http.get<{ data: any }>(`/api/locations/${encodeURIComponent(locationId)}`)
    } catch (err: any) {
      if (err.status === 404) {
        throw new Error(`Location ${locationId} not found`)
      }
      throw err
    }

    // Check allowed locations if configured
    if (
      packingConfig.post_carton_close.destination.allowed_location_ids.length > 0 &&
      !packingConfig.post_carton_close.destination.allowed_location_ids.includes(locationId)
    ) {
      throw new Error(`Location ${locationId} not allowed`)
    }

    // Complete the carton with this destination (pass collected weight)
    await finalizeCarton(locationId, collectedWeight)
    setCollectedWeight(undefined)
  }

  // ============================================================================
  // Carton Completion
  // ============================================================================

  function assertCartonReady(items = stagedItems, requirements = requiredItems) {
    if (
      packingConfig &&
      !packingConfig.cartons.multi_carton &&
      requirements.some(req => req.qtyPacked < req.qtyRequired)
    ) {
      throw new Error('Single-carton packing requires all tote contents to be staged before completing the carton')
    }
    assertCartonOrder(items[0]?.orderId, items)
  }

  async function handleCompleteCarton() {
    if (
      cartonScanRequest ||
      scanBusyRef.current ||
      cartonBusyRef.current ||
      qtyPrompt ||
      serialPrompt ||
      serialProblem ||
      productCandidates.length ||
      mixedOrderCandidates.length ||
      editingIndex !== null
    )
      return
    if (!packingConfig || !sourceContainer) return

    if (stagedItems.length === 0) {
      setLastError('No items in carton')
      return
    }

    setCompletingCarton(true)

    try {
      setLastError(null)
      const pending = pendingCartonRef.current
      if (pending) {
        await finalizeCarton(pending.destinationId, pending.weight)
        return
      }
      assertCartonReady()
      // Weight prompt if required
      if (packingConfig.cartons.weight.mode === 'required_manual') {
        setWeightPrompt(true)
        setTimeout(() => weightInputRef.current?.focus(), 100)
        return
      }

      // Destination prompt if required
      if (
        packingConfig.post_carton_close.destination.mode === 'scan_location_or_confirm' ||
        packingConfig.post_carton_close.destination.mode === 'scan_location'
      ) {
        setScanMode('location')
        setWorkflowStep('carton_destination')
        setCompletingCarton(false)
        return
      }

      // Use default destination
      const destinationId =
        packingConfig.post_carton_close.destination.default_location_id || packingConfig.movement.pack_to_location_id

      await finalizeCarton(destinationId)
    } catch (err: any) {
      setLastError(err.message || 'Failed to complete carton')
    } finally {
      setCompletingCarton(false)
    }
  }

  async function handleWeightSubmit() {
    if (!weightPrompt || !packingConfig) return

    const weight = parseFloat(weightInput)
    if (isNaN(weight) || weight <= 0) {
      setLastError('Invalid weight')
      return
    }

    if (packingConfig.cartons.weight.min && weight < packingConfig.cartons.weight.min) {
      setLastError(`Weight must be at least ${packingConfig.cartons.weight.min}`)
      return
    }

    if (packingConfig.cartons.weight.max && weight > packingConfig.cartons.weight.max) {
      setLastError(`Weight cannot exceed ${packingConfig.cartons.weight.max}`)
      return
    }

    setWeightInput('')
    setWeightPrompt(false)

    // Continue with destination prompt
    if (
      packingConfig.post_carton_close.destination.mode === 'scan_location_or_confirm' ||
      packingConfig.post_carton_close.destination.mode === 'scan_location'
    ) {
      setCollectedWeight(weight)
      setScanMode('location')
      setWorkflowStep('carton_destination')
      setCompletingCarton(false)
      scanInputRef.current?.focus()
    } else {
      const destinationId =
        packingConfig.post_carton_close.destination.default_location_id || packingConfig.movement.pack_to_location_id
      await finalizeCarton(destinationId, weight)
    }
  }

  function savePendingCarton(pending: PendingCarton) {
    localStorage.setItem(
      `packing_close_${pageName}`,
      JSON.stringify({
        sourceContainer,
        pending: { ...pending, moves: [...pending.moves] },
      })
    )
  }

  async function printCartonLabel(carton: CompletedCarton) {
    if (!packingConfig) return
    const labelConfig = packingConfig.post_carton_close.printing.label
    if (!labelConfig.enabled) return
    if (!printers.label || !labelConfig.page_name?.trim()) {
      throw new Error(
        `Carton ${carton.cartonId} is closed. Configure a label printer and template, then retry printing this carton.`
      )
    }
    const params = new URLSearchParams({
      carton_id: carton.cartonId,
      source_tote: carton.sourceTote || sourceContainer?.id || '',
    })
    const orders = carton.orderIds || ([...new Set(carton.items.map(item => item.orderId).filter(Boolean))] as string[])
    if (orders.length === 1) params.set('order_id', orders[0])
    if (carton.weight != null) params.set('weight', String(carton.weight))
    try {
      const label = await api.renderLabelPage(labelConfig.page_name, params)
      await api.queuePrintJob({
        job_type: 'raw',
        printer_id: printers.label.id,
        content_type: 'application/zpl',
        raw_content: label.zpl,
        copies: labelConfig.copies,
        metadata: { page_name: labelConfig.page_name, parameters: label.parameters, media: label.media },
      })
    } catch (err: any) {
      throw new Error(
        `Carton ${carton.cartonId} is closed, but label printing was not confirmed. Check the print queue before retrying. ${err.message || ''}`
      )
    }
  }

  function serialWarnings() {
    return (
      serialNotices.length > 0 && (
        <div
          className="p-3 bg-amber-50 border rounded text-amber-800 text-sm"
          role="status"
          aria-label="Serial warnings"
        >
          {serialNotices.map(notice => (
            <div key={notice}>{notice}</div>
          ))}
        </div>
      )
    )
  }

  async function printDeliveryNotes(carton: CompletedCarton) {
    const pageName = packingConfig?.post_carton_close.printing.packing_slip.page_name?.trim() || 'packing_slip'
    const orders = new Set(carton.orderIds || (carton.items.map(item => item.orderId).filter(Boolean) as string[]))
    try {
      for (const orderId of orders) {
        await printReportPage(pageName, new URLSearchParams({ order_id: orderId, container_id: carton.cartonId }))
      }
    } catch (err: any) {
      throw new Error(
        `Carton ${carton.cartonId} is packed, but its delivery note did not print. ${err?.message || ''}`.trim()
      )
    }
  }

  function cartonHistory() {
    return (
      completedCartons.length > 0 && (
        <div className="p-4 border rounded bg-slate-50 space-y-2" aria-label="Closed cartons">
          <p className="font-semibold">Closed cartons — keep these IDs with the physical cartons</p>
          {completedCartons.map(carton => (
            <div key={carton.cartonId} className="flex items-center gap-3">
              <span className="font-mono">{carton.cartonId}</span>
              {packingConfig?.post_carton_close.printing.label.enabled && (
                <button
                  className="text-indigo-700 underline"
                  onClick={async () => {
                    try {
                      setLastError(null)
                      await printCartonLabel(carton)
                    } catch (err: any) {
                      setLastError(err.message)
                    }
                  }}
                >
                  Print label for {carton.cartonId}
                </button>
              )}
              <button
                className="text-indigo-700 underline"
                onClick={async () => {
                  try {
                    setLastError(null)
                    await printDeliveryNotes(carton)
                  } catch (err: any) {
                    setLastError(err.message)
                  }
                }}
              >
                Print delivery note for {carton.cartonId}
              </button>
            </div>
          ))}
          {lastError && (
            <p role="alert" className="text-red-700">
              {lastError}
            </p>
          )}
        </div>
      )
    )
  }

  async function finalizeCarton(
    destinationId: string,
    weight?: number,
    cartonItems: PackedItem[] = stagedItems,
    requirementSnapshot: PackingRequirement[] = requiredItems,
    scannedCartonId?: string
  ) {
    if (!packingConfig || !sourceContainer) return

    if (cartonBusyRef.current) return
    if (!pendingCartonRef.current) {
      assertCartonReady(cartonItems, requirementSnapshot)
      if (packingConfig.cartons.carton_id.mode === 'scan_only' && !scannedCartonId) {
        setCartonScanRequest({ destinationId, weight, items: cartonItems, requirements: requirementSnapshot })
        setScanMode('carton')
        setWorkflowStep('carton_identifier')
        scanInputRef.current?.focus()
        return
      }
    }
    cartonBusyRef.current = true
    try {
      setCompletingCarton(true)
      let pending = pendingCartonRef.current
      if (!pending) {
        // Freeze the work before moving stock. A retry must use the same carton
        // and skip every relocation already acknowledged by the server.
        const moves = new Map<number, number>()
        for (const item of cartonItems) {
          if (item.allocations.reduce((sum, alloc) => sum + alloc.quantity, 0) !== item.quantity) {
            throw new Error(`Allocated quantity does not match ${item.productName}. Scan the tote again.`)
          }
          for (const alloc of item.allocations) {
            moves.set(alloc.allocationId, (moves.get(alloc.allocationId) || 0) + alloc.quantity)
          }
        }
        let cartonId: string
        if (packingConfig.cartons.carton_id.mode === 'sequence_or_scan') {
          if (!packingConfig.cartons.carton_id.sequence_code) throw new Error('Sequence code not configured')
          const response = await api.getNextSequenceValues(packingConfig.cartons.carton_id.sequence_code, 1, true)
          if (!response.data.formatted?.length) throw new Error('Failed to generate carton ID')
          cartonId = response.data.formatted[0]
        } else {
          if (!scannedCartonId?.trim()) throw new Error('Scan the carton barcode before completing it')
          cartonId = scannedCartonId.trim()
        }
        pending = {
          cartonId,
          destinationId,
          weight,
          items: cartonItems,
          requirements: requirementSnapshot,
          moves,
          typeId: packingConfig.cartons.carton_type.default_type_id || 'carton',
          weightUom: packingConfig.cartons.weight.uom || null,
        }
        // Persist the intent before the first stock-changing request. Keep this
        // identity even if the response is lost or the browser is restarted.
        savePendingCarton(pending)
        pendingCartonRef.current = pending
        setCartonScanRequest(null)
      }
      const { cartonId } = pending
      cartonItems = pending.items
      requirementSnapshot = pending.requirements
      destinationId = pending.destinationId
      weight = pending.weight
      const total = [...pending.moves.values()].reduce((sum, qty) => sum + qty, 0)
      setCartonProgress({ cartonId, moved: pending.closed ? total : 0, total })
      if (!pending.closed) {
        const closeResult = await http.post<{
          data?: { packing_close?: { serial_warnings?: { message?: string; serial_number?: string }[] } }
        }>(`/api/containers/${encodeURIComponent(cartonId)}/packing-completion`, {
          type_id: pending.typeId,
          source_container_id: sourceContainer.id,
          destination_id: destinationId,
          moves: cartonMoves(pending.moves, pending.items),
          weight: weight ?? null,
          weight_uom: pending.weightUom,
          ...(pending.serialOverride ? { serial_override: pending.serialOverride } : {}),
        })
        // Warnings never block: the carton is closed with the serials accepted.
        setSerialNotices(
          (closeResult?.data?.packing_close?.serial_warnings || []).map(
            warning =>
              `${warning.serial_number ? `Serial ${warning.serial_number}: ` : ''}${warning.message || 'Check this serial'}`
          )
        )
        pending.closed = true
        savePendingCarton(pending)
        setCartonProgress({ cartonId, moved: total, total })
      }
      const loadContainerStock = (id: string) =>
        loadAllPackingRows<InventoryRow>(
          url => http.get(url),
          `/api/inventory?filter[container_id]=${encodeURIComponent(id)}&include=product,allocations`
        )
      // Fetch authoritative remainder IDs after all moves. Keep the recovery
      // state if this read fails, so a retry cannot revive old allocation IDs.
      const toteStock = await loadContainerStock(sourceContainer.id)
      setRequiredItems(
        requirementSnapshot.map(req => ({
          ...req,
          allocations: toteStock
            .filter(row => row.product_id === req.productId)
            .flatMap(row =>
              (row.allocations || [])
                .filter(
                  alloc =>
                    ['ALLOCATED', 'COMMITTED'].includes(alloc.status) && req.orderlineIds.includes(alloc.orderline_id)
                )
                .map(alloc => ({
                  id: alloc.id,
                  quantity: alloc.quantity,
                  orderlineId: alloc.orderline_id,
                  orderId: alloc.order_id || alloc.orderline?.order_id || alloc.orderline?.orderid || null,
                  serialNumber: row.serial_number ?? null,
                }))
            ),
        }))
      )

      // A printer failure leaves the same closed carton recoverable. Retrying
      // printing must not allocate another ID or move its contents again.
      if (packingConfig.post_carton_close.printing.label.enabled && !pending.labelQueued) {
        await printCartonLabel({ cartonId, items: cartonItems, weight, sourceTote: sourceContainer.id })
        pending.labelQueued = true
        savePendingCarton(pending)
      }

      const orderByAllocation = new Map(
        requirementSnapshot.flatMap(req => req.allocations.map(alloc => [alloc.id, alloc.orderId] as const))
      )
      const orderIds = [
        ...new Set(
          cartonItems
            .flatMap(item =>
              item.orderId ? [item.orderId] : item.allocations.map(alloc => orderByAllocation.get(alloc.allocationId))
            )
            .filter(Boolean) as string[]
        ),
      ]
      if (packingConfig.post_carton_close.printing.packing_slip.enabled) {
        try {
          await printDeliveryNotes({ cartonId, items: cartonItems, orderIds })
        } catch (err: any) {
          // The carton is closed; only the paper is missing, and it can be printed again below.
          setLastError(err.message)
        }
      }

      // Add to completed cartons
      setCompletedCartons(prev => [
        ...prev.filter(carton => carton.cartonId !== cartonId),
        {
          cartonId,
          items: [...cartonItems],
          weight,
          orderIds,
        },
      ])

      localStorage.removeItem(`packing_close_${pageName}`)
      pendingCartonRef.current = null
      setCartonProgress(null)
      // Clear staged items
      setStagedItems([])
      setIsPacking(false)

      // Check if all requirements complete
      const allPacked = requirementSnapshot.every(req => req.qtyPacked >= req.qtyRequired)
      if (allPacked) {
        setCompletingCarton(false)
        setWorkflowStep('complete')
      } else {
        setCurrentCartonNumber(prev => prev + 1)
        setScanMode('product')
        setWorkflowStep('packing')
        setCompletingCarton(false)
        scanInputRef.current?.focus()
      }
    } catch (err: any) {
      const rejected = pendingCartonRef.current
      if (rejected && !rejected.closed && (err.status === 422 || (err.status === 403 && rejected.serialOverride))) {
        // A rejected close saved nothing, so the same carton can be retried
        // with corrected serials or a supervisor override.
        const message = String(err.data?.message || err.message || 'Carton close was rejected')
        const refused = err.status === 403
        if (refused) {
          delete rejected.serialOverride
          savePendingCarton(rejected)
        }
        // errors.serial_numbers says which scan each rejection is about; older
        // responses without it fall back to the message and the serial lookup.
        const entries = refused ? null : serialErrorEntries(err.data)
        const targets = entries ? serialErrorTargets(entries, cartonMoves(rejected.moves, rejected.items)) : null
        if (targets?.reenter.length) {
          reenterSerials(message, targets.reenter)
          setCompletingCarton(false)
          return
        }
        const rescan = targets ? targets.rescan : refused ? [] : await serialsToRescan(message, rejected.items)
        const canOverride = refused || Boolean(targets?.override)
        if (rescan.length || canOverride) {
          setSerialProblem({
            message: refused ? `Supervisor override refused: ${message}` : message,
            rescan,
            canOverride,
          })
          setSerialInput('')
          setSerialError(null)
          setCompletingCarton(false)
          return
        }
      }
      if (err.status === 422 && !pendingCartonRef.current?.closed) {
        localStorage.removeItem(`packing_close_${pageName}`)
        pendingCartonRef.current = null
        setCartonProgress(null)
        setWorkflowStep('packing')
        setScanMode('product')
      }
      setCompletingCarton(false)
      throw err
    } finally {
      cartonBusyRef.current = false
    }
  }

  function handlePackNext() {
    // Reset state
    setCartonScanRequest(null)
    setSourceContainer(null)
    setSourceLocationId(null)
    setSourceInventory([])
    setRequiredItems([])
    setStagedItems([])
    setCompletedCartons([])
    setCurrentCartonNumber(1)
    setIsPacking(false)
    setScanInput('')
    setScanMode('tote')
    setPackingMode('standard')
    setMixedOrderCandidates([])
    setProductCandidates([])
    setOrderLineCounts({})
    setLastError(null)
    setSerialPrompt(null)
    setSerialProblem(null)
    setSerialNotices([])
    setWorkflowStep('scan_tote')
    setTimeout(() => scanInputRef.current?.focus(), 100)
  }

  async function handleChangeTote() {
    if (pendingCartonRef.current || cartonBusyRef.current) {
      setLastError('Finish the current carton before changing totes. Saved stock is already in the carton shown.')
      return
    }
    if (stagedItems.length > 0) {
      const confirmed = await confirmDialog(
        'This tote is not fully packed. Any items staged in the current carton have NOT been committed and will remain in the tote.\n\nAre you sure you want to switch to a different tote?'
      )
      if (!confirmed) return
    }
    handlePackNext()
  }

  // ============================================================================
  // Helpers
  // ============================================================================

  function getScanPrompt(): string {
    if (!packingConfig) return 'Scan...'

    if (scanMode === 'tote') {
      return packingConfig.source.prompt || 'Scan tote'
    } else if (scanMode === 'product') {
      if (packingMode === 'mixed_tote') return 'Scan SKU from mixed tote'
      return 'Scan product'
    } else if (scanMode === 'carton') {
      return packingConfig.cartons.carton_id.scan_prompt || 'Scan carton barcode'
    } else if (scanMode === 'location') {
      return packingConfig.post_carton_close.destination.scan_prompt || 'Scan destination'
    }

    return 'Scan...'
  }

  const remainingCount = requiredItems.reduce((sum, req) => sum + (req.qtyRequired - req.qtyPacked), 0)

  // Column definitions for the requirements table
  const allColumns: Record<
    string,
    { key: string; label: string; align: 'left' | 'center'; render: (req: PackingRequirement) => React.ReactNode }
  > = {
    product_id: {
      key: 'product_id',
      label: 'Code',
      align: 'left',
      render: req => <span className="font-mono text-sm text-slate-600">{req.productId}</span>,
    },
    product_name: {
      key: 'product_name',
      label: 'Product',
      align: 'left',
      render: req => <span className="font-medium">{req.productName}</span>,
    },
    required: {
      key: 'required',
      label: 'Required',
      align: 'center',
      render: req => <>{req.qtyRequired}</>,
    },
    packed: {
      key: 'packed',
      label: 'Packed',
      align: 'center',
      render: req => <span className="font-semibold text-blue-600">{req.qtyPacked}</span>,
    },
    remaining: {
      key: 'remaining',
      label: 'Remaining',
      align: 'center',
      render: req => (
        <span className={req.qtyPacked < req.qtyRequired ? 'text-orange-600 font-semibold' : 'text-green-600'}>
          {req.qtyRequired - req.qtyPacked}
        </span>
      ),
    },
  }

  const configuredColumns = packingConfig?.requirements.table_columns || [
    'product_id',
    'product_name',
    'required',
    'packed',
    'remaining',
  ]
  const tableColumns = configuredColumns.map(key => allColumns[key]).filter(Boolean)
  const showMixedTotePrompt = packingMode === 'mixed_tote' && requiredItems.length > 0 && stagedItems.length === 0

  // ============================================================================
  // Render
  // ============================================================================

  if (loading) {
    return (
      <div className="h-full flex items-center justify-center">
        <div className="text-center">
          <Loader2 className="w-12 h-12 animate-spin text-indigo-600 mx-auto mb-4" />
          <p className="text-slate-600">Loading packing bench...</p>
        </div>
      </div>
    )
  }

  if (error) {
    return (
      <div className="h-full flex items-center justify-center">
        <div className="max-w-md p-6 bg-red-50 border border-red-200 rounded-lg">
          <AlertCircle className="w-12 h-12 text-red-600 mx-auto mb-4" />
          <h3 className="text-lg font-semibold text-red-900 mb-2">Configuration Error</h3>
          <p className="text-red-700">{error}</p>
        </div>
      </div>
    )
  }

  if (workflowStep === 'complete') {
    return (
      <div className="h-full flex items-center justify-center">
        <div className="max-w-md p-8 bg-white border rounded-lg shadow-lg text-center">
          <CheckCircle className="w-16 h-16 text-green-600 mx-auto mb-4" />
          <h2 className="text-2xl font-bold text-slate-900 mb-4">Packing Complete!</h2>
          <div className="space-y-2 text-slate-700 mb-6">
            <p>
              <span className="font-semibold">{requiredItems.reduce((sum, req) => sum + req.qtyPacked, 0)}</span> items
              packed
            </p>
            <p>
              <span className="font-semibold">{completedCartons.length}</span> carton(s) created
            </p>
          </div>
          {cartonHistory()}
          {serialWarnings()}
          <button
            onClick={handlePackNext}
            className="w-full py-3 bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 font-semibold"
          >
            Pack Next Tote
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className="h-full flex">
      {/* Main Column: Requirements List + Scan Input */}
      <div className="flex flex-col flex-1">
        {/* Scan Input */}
        <div className="p-4 bg-slate-50 border-b">
          <div className="flex items-center gap-2">
            {sourceContainer && (
              <button
                onClick={handleChangeTote}
                className="p-2 rounded-lg hover:bg-slate-200 text-slate-500 hover:text-slate-700 transition-colors flex-shrink-0"
                title="Change tote"
              >
                <ArrowLeft className="w-6 h-6" />
              </button>
            )}
            <input
              ref={scanInputRef}
              value={scanInput}
              onChange={e => setScanInput(e.target.value)}
              onKeyDown={e => {
                if (e.key === 'Enter') {
                  e.preventDefault()
                  handleScan()
                }
              }}
              className="flex-1 text-2xl font-mono p-3 border-2 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:outline-none"
              placeholder={getScanPrompt()}
              autoFocus
              disabled={
                qtyPrompt !== null ||
                serialPrompt !== null ||
                serialProblem !== null ||
                weightPrompt ||
                productCandidates.length > 0 ||
                scanning ||
                completingCarton ||
                cartonProgress !== null
              }
            />
          </div>
          {lastError && (
            <div className="mt-2 p-3 bg-red-100 border border-red-300 rounded text-red-800 flex items-start gap-2">
              <AlertCircle className="w-5 h-5 flex-shrink-0 mt-0.5" />
              <span>{lastError}</span>
            </div>
          )}
        </div>

        {cartonHistory()}
        {cartonScanRequest && (
          <div className="p-4 bg-yellow-50 border-b flex items-center justify-between">
            <span>Scan the barcode on the carton to save its contents.</span>
            <button
              className="px-4 py-2 bg-slate-200 rounded-lg"
              onClick={() => {
                setCartonScanRequest(null)
                setScanMode('product')
                setWorkflowStep('packing')
                setLastError(null)
                scanInputRef.current?.focus()
              }}
            >
              Cancel carton scan
            </button>
          </div>
        )}

        {/* Mixed Tote Order Selection */}
        {productCandidates.length > 0 && (
          <div role="dialog" aria-label="Select scanned product" className="m-4 p-4 bg-white border rounded-lg">
            <h3 className="font-semibold mb-2">Multiple products match this code. Select the product scanned.</h3>
            <div className="flex flex-col gap-2">
              {productCandidates.map(product => (
                <button
                  key={product.id}
                  className="px-3 py-2 border rounded text-left hover:bg-indigo-50"
                  onClick={() => stageScannedProduct(product).catch(err => setLastError(err.message))}
                >
                  {product.id} — {product.description || product.name || product.id}
                </button>
              ))}
              <button onClick={() => setProductCandidates([])} className="px-3 py-2 border rounded">
                Cancel
              </button>
            </div>
          </div>
        )}

        {mixedOrderCandidates.length > 0 && (
          <div className="p-4 bg-amber-50 border-b">
            <div className="text-sm font-medium text-slate-800 mb-2">
              Select order for {mixedOrderCandidates[0].productName}
            </div>
            <div className="flex flex-wrap gap-2">
              {mixedOrderCandidates.map(candidate => (
                <button
                  key={candidate.orderId}
                  onClick={() => startMixedOrderPack(candidate).catch(err => setLastError(err.message))}
                  className="px-4 py-2 bg-white border border-amber-300 rounded-lg hover:bg-amber-100 text-sm font-medium"
                >
                  {candidate.orderId} · {candidate.remaining}
                </button>
              ))}
              <button
                onClick={() => {
                  setMixedOrderCandidates([])
                  scanInputRef.current?.focus()
                }}
                className="px-4 py-2 bg-slate-200 text-slate-700 rounded-lg hover:bg-slate-300 text-sm"
              >
                Cancel
              </button>
            </div>
          </div>
        )}

        {/* Quantity Prompt */}
        {qtyPrompt && (
          <div className="p-4 bg-yellow-50 border-b">
            <label className="block text-sm font-medium text-slate-700 mb-2">
              {packingMode === 'mixed_tote'
                ? `Confirm contents${qtyPrompt.orderId ? ` for ${qtyPrompt.orderId}` : ''} and hit Enter`
                : `Enter quantity${qtyPrompt.orderId ? ` for ${qtyPrompt.orderId}` : ''} (max ${qtyPrompt.max}):`}
            </label>
            <div className="flex gap-2">
              <input
                ref={qtyInputRef}
                type="number"
                value={qtyInput}
                onChange={e => setQtyInput(e.target.value)}
                onKeyDown={e => {
                  if (e.key === 'Enter') {
                    e.preventDefault()
                    handleQtySubmit().catch(err => setLastError(err.message))
                  }
                }}
                className="flex-1 text-xl font-mono p-2 border-2 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:outline-none"
                min="1"
                max={qtyPrompt.max}
                autoFocus
              />
              <button
                onClick={() => handleQtySubmit().catch(err => setLastError(err.message))}
                className="px-6 py-2 bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 font-semibold"
              >
                {packingMode === 'mixed_tote' ? 'Confirm' : 'OK'}
              </button>
              <button
                onClick={() => {
                  setQtyPrompt(null)
                  setQtyInput('')
                  scanInputRef.current?.focus()
                }}
                className="px-6 py-2 bg-slate-300 text-slate-700 rounded-lg hover:bg-slate-400"
              >
                Cancel
              </button>
            </div>
          </div>
        )}

        {/* Serial Prompt: one scan per unit without a serial */}
        {serialPrompt && (
          <div role="dialog" aria-label="Scan serials" className="p-4 bg-yellow-50 border-b">
            <label className="block text-sm font-medium text-slate-700 mb-2">
              Scan serial {serialPrompt.serials.length + 1} of {serialPrompt.units} for {serialPrompt.productName}
            </label>
            <div className="flex gap-2">
              <input
                ref={serialInputRef}
                value={serialInput}
                aria-label="Serial number"
                onChange={e => setSerialInput(e.target.value)}
                onKeyDown={e => {
                  if (e.key === 'Enter') {
                    e.preventDefault()
                    handleSerialScan().catch(err => setLastError(err.message))
                  }
                }}
                className="flex-1 text-xl font-mono p-2 border-2 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:outline-none"
                autoFocus
              />
              <button
                onClick={() => {
                  setSerialPrompt({ ...serialPrompt, serials: serialPrompt.serials.slice(0, -1) })
                  setSerialError(null)
                  serialInputRef.current?.focus()
                }}
                disabled={serialPrompt.serials.length === 0}
                className="px-4 py-2 bg-white border rounded-lg hover:bg-slate-100 disabled:opacity-50"
              >
                Undo last
              </button>
              <button
                onClick={() => {
                  setSerialPrompt(null)
                  setSerialError(null)
                  scanInputRef.current?.focus()
                }}
                className="px-6 py-2 bg-slate-300 text-slate-700 rounded-lg hover:bg-slate-400"
              >
                Cancel
              </button>
            </div>
            {serialPrompt.serials.length > 0 && (
              <div className="text-xs text-slate-600 mt-2 font-mono">Scanned: {serialPrompt.serials.join(', ')}</div>
            )}
            {serialError && (
              <p role="alert" className="text-sm text-red-700 mt-2">
                {serialError}
              </p>
            )}
          </div>
        )}

        {/* Serial problem: the server rejected a serial in the close */}
        {serialProblem && (
          <div role="dialog" aria-label="Serial problem" className="p-4 bg-red-50 border-b space-y-3">
            <p className="text-red-800 font-medium">{serialProblem.message}</p>
            {serialProblem.rescan.length > 0 && (
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1">
                  Rescan the unit labelled {serialProblem.rescan[0]}
                </label>
                <input
                  value={serialInput}
                  aria-label="Replacement serial"
                  onChange={e => setSerialInput(e.target.value)}
                  onKeyDown={e => {
                    if (e.key === 'Enter') {
                      e.preventDefault()
                      handleSerialRescan().catch(err => setLastError(err.message))
                    }
                  }}
                  className="w-full text-xl font-mono p-2 border-2 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:outline-none"
                  autoFocus
                />
              </div>
            )}
            {serialProblem.canOverride && (
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-1">Supervisor override reason</label>
                <div className="flex gap-2">
                  <input
                    value={overrideReason}
                    aria-label="Override reason"
                    onChange={e => setOverrideReason(e.target.value)}
                    className="flex-1 p-2 border-2 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:outline-none"
                  />
                  <button
                    onClick={() => handleSerialOverride().catch(err => setLastError(err.message))}
                    className="px-4 py-2 bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 font-semibold"
                  >
                    Supervisor override
                  </button>
                </div>
              </div>
            )}
            {serialError && (
              <p role="alert" className="text-sm text-red-700">
                {serialError}
              </p>
            )}
            <button onClick={abandonSerialClose} className="px-4 py-2 bg-slate-200 rounded-lg">
              Back to carton
            </button>
          </div>
        )}

        {serialWarnings()}

        {/* Weight Prompt */}
        {weightPrompt && packingConfig && (
          <div className="p-4 bg-yellow-50 border-b">
            <label className="block text-sm font-medium text-slate-700 mb-2">
              Enter carton weight ({packingConfig.cartons.weight.uom || 'kg'}):
            </label>
            <div className="flex gap-2">
              <input
                ref={weightInputRef}
                type="number"
                value={weightInput}
                onChange={e => setWeightInput(e.target.value)}
                onKeyDown={e => {
                  if (e.key === 'Enter') {
                    e.preventDefault()
                    handleWeightSubmit().catch(err => setLastError(err.message))
                  }
                }}
                className="flex-1 text-xl font-mono p-2 border-2 rounded-lg focus:ring-2 focus:ring-indigo-500 focus:outline-none"
                step="0.1"
                autoFocus
              />
              <button
                onClick={() => handleWeightSubmit().catch(err => setLastError(err.message))}
                className="px-6 py-2 bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 font-semibold"
              >
                OK
              </button>
            </div>
          </div>
        )}

        {/* Requirements Table */}
        <div className="flex-1 overflow-auto">
          {showMixedTotePrompt ? (
            <div className="flex items-center justify-center h-full min-h-64 text-slate-600">
              <div className="max-w-lg text-center bg-white border rounded-lg p-8 shadow-sm">
                <Package className="w-14 h-14 mx-auto mb-4 text-indigo-600" />
                <div className="text-2xl font-bold text-slate-900 mb-2">Multi order tote</div>
                <div className="text-lg text-slate-700">Scan any item</div>
                <div className="text-sm text-slate-500 mt-3">
                  {sourceContainer?.id ? `Tote ${sourceContainer.id}` : 'Mixed tote'} · {remainingCount} item(s)
                  remaining
                </div>
              </div>
            </div>
          ) : requiredItems.length > 0 ? (
            <table className="w-full">
              <thead className="bg-slate-100 sticky top-0">
                <tr>
                  {tableColumns.map(col => (
                    <th key={col.key} className={`p-3 ${col.align === 'left' ? 'text-left' : 'text-center'}`}>
                      {col.label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {requiredItems.map(req => (
                  <tr key={req.productId} className={req.qtyPacked === req.qtyRequired ? 'bg-green-50' : ''}>
                    {tableColumns.map(col => (
                      <td key={col.key} className={`p-3 ${col.align === 'left' ? '' : 'text-center'}`}>
                        {col.render(req)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <div className="flex items-center justify-center h-64 text-slate-400">
              <div className="text-center">
                <Package className="w-16 h-16 mx-auto mb-4 opacity-50" />
                <p>Scan a tote to begin</p>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Right Column: Carton Summary (only show when packing) */}
      {isPacking && (
        <div className="w-2/5 bg-slate-50 border-l flex flex-col">
          {/* Carton Header */}
          <div className="p-4 border-b bg-white">
            <div className="text-sm text-slate-600">Carton {currentCartonNumber}</div>
            <div className="text-lg font-semibold">{stagedItems.length} item(s) staged</div>
            <div className="text-xs text-orange-600 mt-1" role="status">
              {cartonProgress
                ? cartonProgress.moved === cartonProgress.total
                  ? `Carton ${cartonProgress.cartonId} is closed. Retry to finish confirmation or label printing.`
                  : `Carton ${cartonProgress.cartonId}: close not confirmed. Retry this same carton; its contents save together.`
                : 'Not committed yet - complete carton to save'}
            </div>
          </div>

          {/* Items in carton */}
          <div className="flex-1 overflow-auto p-4 space-y-2">
            {stagedItems.length > 0 ? (
              stagedItems.map((item, idx) => {
                const req = requiredItems.find(r => r.productId === item.productId)
                const maxQty = req ? req.qtyRequired - req.qtyPacked + item.quantity : item.quantity

                return (
                  <div key={idx} className="bg-white p-3 rounded border relative group">
                    <button
                      onClick={() => handleRemoveStagedItem(idx)}
                      className="absolute top-2 right-2 p-0.5 rounded hover:bg-red-100 text-slate-400 hover:text-red-600 opacity-0 group-hover:opacity-100 transition-opacity"
                      disabled={completingCarton || cartonProgress !== null || cartonScanRequest !== null}
                      title="Remove item"
                    >
                      <X className="w-4 h-4" />
                    </button>
                    <div className="flex justify-between items-start pr-6">
                      <span className="font-medium">{item.productName}</span>
                      {editingIndex === idx ? (
                        <div className="flex items-center gap-1">
                          <input
                            type="number"
                            value={editQtyInput}
                            onChange={e => setEditQtyInput(e.target.value)}
                            onKeyDown={e => {
                              if (e.key === 'Enter') {
                                const val = parseInt(editQtyInput, 10)
                                if (!isNaN(val) && val >= 1 && val <= maxQty) {
                                  handleEditStagedQty(idx, val)
                                }
                                setEditingIndex(null)
                              } else if (e.key === 'Escape') {
                                setEditingIndex(null)
                              }
                            }}
                            onBlur={() => {
                              const val = parseInt(editQtyInput, 10)
                              if (!isNaN(val) && val >= 1 && val <= maxQty) {
                                handleEditStagedQty(idx, val)
                              }
                              setEditingIndex(null)
                            }}
                            className="w-16 text-sm font-mono px-1 py-0.5 border rounded text-center focus:ring-1 focus:ring-indigo-500 focus:outline-none"
                            min={1}
                            max={maxQty}
                            autoFocus
                          />
                        </div>
                      ) : (
                        <button
                          onClick={() => {
                            setEditingIndex(idx)
                            setEditQtyInput(String(item.quantity))
                          }}
                          className="text-slate-600 font-semibold hover:text-indigo-600 hover:bg-indigo-50 px-1.5 py-0.5 rounded cursor-pointer transition-colors"
                          disabled={completingCarton || cartonProgress !== null || cartonScanRequest !== null}
                          title="Click to edit quantity"
                        >
                          ×{item.quantity}
                        </button>
                      )}
                    </div>
                    <div className="text-xs text-slate-500 mt-1">
                      {item.orderId ? `${item.orderId} · ` : ''}
                      {item.packedAt.toLocaleTimeString()}
                    </div>
                  </div>
                )
              })
            ) : (
              <div className="text-slate-400 text-center py-8">
                <Package className="w-12 h-12 mx-auto mb-2 opacity-50" />
                <p className="text-sm">No items packed yet</p>
              </div>
            )}
          </div>

          {/* Complete Button */}
          {stagedItems.length > 0 && (
            <div className="p-4 border-t bg-white">
              <button
                onClick={handleCompleteCarton}
                disabled={
                  cartonScanRequest !== null ||
                  completingCarton ||
                  scanning ||
                  qtyPrompt !== null ||
                  serialPrompt !== null ||
                  serialProblem !== null ||
                  productCandidates.length > 0 ||
                  mixedOrderCandidates.length > 0 ||
                  editingIndex !== null
                }
                className="w-full py-3 bg-indigo-600 text-white rounded-lg hover:bg-indigo-700 font-semibold disabled:opacity-50 flex items-center justify-center gap-2"
              >
                {completingCarton ? (
                  <>
                    <Loader2 className="w-5 h-5 animate-spin" />
                    Completing...
                  </>
                ) : cartonProgress ? (
                  'Retry Carton'
                ) : (
                  'Complete Carton'
                )}
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
