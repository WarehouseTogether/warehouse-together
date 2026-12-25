import { confirmDialog } from '../lib/dialogs'
import { DelayedLoading } from '../components/core/DelayedLoading'
import React, { useState, useMemo, useCallback, useEffect, useRef } from 'react'
import ReactFlow, {
  Node,
  Edge,
  Background,
  Controls,
  MiniMap,
  MarkerType,
  Panel,
  addEdge,
  Connection,
  useNodesState,
  useEdgesState,
  NodeMouseHandler,
  OnConnect,
  Handle,
  Position,
  useReactFlow,
  ReactFlowProvider,
  NodeChange,
  EdgeChange,
  ConnectionLineType,
  ConnectionMode,
} from 'reactflow'
import { Edit3, Save, X, Trash2, Smartphone, Monitor, Clock } from 'lucide-react'
import 'reactflow/dist/style.css'
import { savePageConfig } from '../lib/api'
import { buildPageHash, VIEW_NONE_VALUE } from '../lib/linkBuilder'
import type { HandsetHandoffStep } from './HandsetProcessHandoff'

type ProcessNode = {
  id: string
  label: string
  description?: string
  hover_text?: string
  type?: 'page' | 'process' | 'decision' | 'start' | 'end' | 'data' | 'text' | 'handheld' | 'desktop' | 'scheduler'
  display?: 'dot' | 'box'
  position?: { x: number; y: number }
  link_page?: string
  link_url?: string
  handset_process_key?: string
  handset_script_location?: string
  style?: {
    backgroundColor?: string
    borderColor?: string
    color?: string
    width?: number
    height?: number
  }
}

type ProcessEdge = {
  id?: string
  from: string
  to: string
  source_handle?: string
  target_handle?: string
  label?: string
  type?: 'default' | 'step' | 'smoothstep' | 'straight' | 'bezier'
  animated?: boolean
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
      description?: string
    }
    flow_config?: {
      fit_view?: boolean
      interactive?: boolean
      zoom_on_scroll?: boolean
      pan_on_drag?: boolean
      viewport?: { x: number; y: number; zoom: number }
    }
    nodes: ProcessNode[]
    edges: ProcessEdge[]
  }
}

type ProcessFlowViewerProps = {
  pageName: string
  urlParams: URLSearchParams
  pageConfig?: PageConfig
  designMode?: boolean
  onOpenHandset?: (step: HandsetHandoffStep) => void
}

// Custom node styles based on type - Modern dot style
const getNodeStyle = (nodeType: string, customStyle?: ProcessNode['style'], isEditing?: boolean) => {
  const baseStyle = {
    cursor: isEditing ? 'grab' : 'pointer',
    transition: 'all 0.2s',
    ...customStyle,
  }

  // Color mapping for different node types
  const colors = {
    page: { bg: '#3b82f6', border: '#2563eb' },
    process: { bg: '#3b82f6', border: '#2563eb' }, // legacy alias
    text: { bg: '#ffffff', border: '#e2e8f0' },
    handheld: { bg: '#06b6d4', border: '#0891b2' }, // cyan for handheld
    desktop: { bg: '#475569', border: '#334155' }, // slate for desktop
    scheduler: { bg: '#ec4899', border: '#db2777' }, // pink for scheduler
  }

  const color = colors[nodeType as keyof typeof colors] || colors.process

  return {
    ...baseStyle,
    backgroundColor: customStyle?.backgroundColor || color.bg,
    borderColor: customStyle?.borderColor || color.border,
    color: customStyle?.color,
  }
}

const cloneNodes = (nodes: Node[]): Node[] => JSON.parse(JSON.stringify(nodes)) as Node[]
const cloneEdges = (edges: Edge[]): Edge[] => JSON.parse(JSON.stringify(edges)) as Edge[]

const serializeNodesForCompare = (nodes: Node[]) =>
  JSON.stringify(
    nodes.map(node => ({
      id: node.id,
      position: node.position,
      label: node.data?.label,
      description: node.data?.description,
      hover_text: node.data?.hover_text,
      link_page: node.data?.link_page,
      link_url: node.data?.link_url,
      handset_process_key: node.data?.handset_process_key,
      handset_script_location: node.data?.handset_script_location,
      nodeType: node.data?.nodeType,
      displayType: node.data?.displayType,
      customStyle: node.data?.customStyle,
    }))
  )

const serializeEdgesForCompare = (edges: Edge[]) =>
  JSON.stringify(
    edges.map(edge => ({
      id: edge.id,
      source: edge.source,
      target: edge.target,
      label: edge.label,
      type: edge.type,
      animated: edge.animated,
    }))
  )

const sanitizeExternalLink = (rawUrl: string): string | null => {
  const trimmed = String(rawUrl || '').trim()
  if (!trimmed) return null

  try {
    const parsed = new URL(trimmed, window.location.origin)
    if (!['http:', 'https:', 'mailto:', 'tel:'].includes(parsed.protocol)) {
      return null
    }
    return parsed.toString()
  } catch {
    return null
  }
}

const baseEdgeStyle = {
  markerEnd: {
    type: MarkerType.ArrowClosed,
    width: 16,
    height: 16,
    color: '#94a3b8',
  },
  style: {
    strokeWidth: 2,
    stroke: '#94a3b8',
  },
  labelStyle: {
    fontSize: 11,
    fontWeight: 500,
    fill: '#64748b',
    backgroundColor: 'white',
    padding: '4px 8px',
    borderRadius: '4px',
    border: '1px solid #e2e8f0',
  },
  labelBgStyle: {
    fill: 'white',
    fillOpacity: 0.9,
  },
} as const

const nodeLabelTextStyle = {
  fontSize: '12px',
  fontWeight: 600,
  lineHeight: '1.35',
}

const nodeSecondaryTextStyle = {
  fontSize: '11px',
  fontWeight: 400,
  lineHeight: '1.35',
}

const normalizeNodeType = (rawType?: string): 'page' | 'text' | 'handheld' | 'desktop' | 'scheduler' => {
  const type = String(rawType || '').toLowerCase()
  if (
    type === 'text' ||
    type === 'handheld' ||
    type === 'scheduler' ||
    type === 'desktop' ||
    type === 'desktop_process'
  )
    return type === 'desktop_process' ? 'desktop' : type
  // Legacy process-flow types are now treated as page nodes
  return 'page'
}

const normalizeDisplayType = (
  rawDisplay: string | undefined,
  nodeType: 'page' | 'text' | 'handheld' | 'desktop' | 'scheduler'
): 'dot' | 'box' => {
  // Keep dot mode for page nodes to preserve existing visual maps.
  if (nodeType === 'page' && rawDisplay === 'dot') return 'dot'
  if (nodeType === 'page' && rawDisplay === 'box') return 'box'
  // Non-page nodes use box display.
  return 'box'
}

// Custom Node Component - Can render as dot or box
const CustomNode = ({ data, selected }: { data: any; selected: boolean }) => {
  const isEditMode = data.isEditMode || false
  const nodeType = data.nodeType || 'page'
  const displayType = data.displayType || 'box'
  const textBoxRef = useRef<HTMLDivElement | null>(null)

  const handles = (
    <>
      <Handle
        id="target-left"
        type="target"
        position={Position.Left}
        style={{
          width: '10px',
          height: '10px',
          backgroundColor: '#6366f1',
          border: '2px solid white',
          left: '-5px',
          opacity: isEditMode ? 1 : 0,
          pointerEvents: isEditMode ? 'auto' : 'none',
        }}
      />
      <Handle
        id="source-right"
        type="source"
        position={Position.Right}
        style={{
          width: '10px',
          height: '10px',
          backgroundColor: '#6366f1',
          border: '2px solid white',
          right: '-5px',
          opacity: isEditMode ? 1 : 0,
          pointerEvents: isEditMode ? 'auto' : 'none',
        }}
      />
      <Handle
        id="source-top"
        type="source"
        position={Position.Top}
        style={{
          width: '10px',
          height: '10px',
          backgroundColor: '#6366f1',
          border: '2px solid white',
          top: '-5px',
          opacity: isEditMode ? 1 : 0,
          pointerEvents: isEditMode ? 'auto' : 'none',
        }}
      />
      <Handle
        id="source-bottom"
        type="source"
        position={Position.Bottom}
        style={{
          width: '10px',
          height: '10px',
          backgroundColor: '#6366f1',
          border: '2px solid white',
          bottom: '-5px',
          opacity: isEditMode ? 1 : 0,
          pointerEvents: isEditMode ? 'auto' : 'none',
        }}
      />
    </>
  )

  useEffect(() => {
    if (nodeType !== 'text' || !isEditMode || !data.onTextResize || !textBoxRef.current) return
    if (typeof ResizeObserver === 'undefined') return

    const observer = new ResizeObserver(entries => {
      for (const entry of entries) {
        // Persist border-box dimensions so CSS resize doesn't drift from content-box math.
        const borderBox = Array.isArray(entry.borderBoxSize) ? entry.borderBoxSize[0] : entry.borderBoxSize
        const measuredWidth =
          borderBox && typeof borderBox.inlineSize === 'number'
            ? borderBox.inlineSize
            : (entry.target as HTMLElement).offsetWidth
        const measuredHeight =
          borderBox && typeof borderBox.blockSize === 'number'
            ? borderBox.blockSize
            : (entry.target as HTMLElement).offsetHeight
        const width = Math.round(measuredWidth)
        const height = Math.round(measuredHeight)
        data.onTextResize(String(data.nodeId), width, height)
      }
    })
    observer.observe(textBoxRef.current)
    return () => observer.disconnect()
  }, [nodeType, isEditMode, data.onTextResize, data.nodeId])

  useEffect(() => {
    if (nodeType !== 'text' || !isEditMode || !data.onTextResizeStateChange) return
    const releaseResize = () => data.onTextResizeStateChange(false)
    window.addEventListener('mouseup', releaseResize)
    window.addEventListener('dragend', releaseResize)
    return () => {
      window.removeEventListener('mouseup', releaseResize)
      window.removeEventListener('dragend', releaseResize)
      data.onTextResizeStateChange(false)
    }
  }, [nodeType, isEditMode, data.onTextResizeStateChange])

  const onTextMouseDownCapture = useCallback(
    (event: React.MouseEvent<HTMLDivElement>) => {
      if (nodeType !== 'text' || !isEditMode || !data.onTextResizeStateChange || !textBoxRef.current) return

      const rect = textBoxRef.current.getBoundingClientRect()
      const resizeCornerSize = 18
      const inResizeCorner =
        event.clientX >= rect.right - resizeCornerSize && event.clientY >= rect.bottom - resizeCornerSize

      if (!inResizeCorner) return
      // Keep browser resize behavior, but prevent ReactFlow from starting a node drag.
      event.stopPropagation()
      data.onTextResizeStateChange(true)
    },
    [nodeType, isEditMode, data.onTextResizeStateChange]
  )

  // Dot Display
  if (displayType === 'dot') {
    return (
      <div
        style={{ position: 'relative', display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '8px' }}
        title={data.hover_text || ''}
      >
        {handles}
        {/* Dot/Circle */}
        <div
          style={{
            width: '16px',
            height: '16px',
            borderRadius: '50%',
            backgroundColor: data.style?.backgroundColor || '#3b82f6',
            border: `3px solid ${data.style?.borderColor || '#2563eb'}`,
            boxShadow: selected ? '0 0 0 3px rgba(79, 70, 229, 0.3)' : '0 2px 4px rgba(0,0,0,0.1)',
            cursor: data.style?.cursor || 'pointer',
            transition: 'all 0.2s',
            flexShrink: 0,
          }}
        />
        {/* Label - below the dot */}
        <div
          style={{
            backgroundColor: 'white',
            padding: '4px 10px',
            borderRadius: '6px',
            border: '1px solid #e2e8f0',
            color: '#334155',
            boxShadow: '0 1px 3px rgba(0,0,0,0.08)',
            whiteSpace: 'nowrap',
            textAlign: 'center',
          }}
        >
          <div style={nodeLabelTextStyle}>{data.label}</div>
          {data.description && (
            <div style={{ ...nodeSecondaryTextStyle, color: '#64748b', marginTop: '2px' }}>{data.description}</div>
          )}
        </div>
      </div>
    )
  }

  // Text annotation (optionally connectable in edit mode)
  if (nodeType === 'text') {
    return (
      <div
        ref={textBoxRef}
        onMouseDownCapture={onTextMouseDownCapture}
        style={{
          position: 'relative',
          padding: '8px 12px',
          backgroundColor: 'rgba(255, 255, 255, 0.95)',
          color: '#475569',
          borderRadius: '6px',
          border: '1px dashed #cbd5e1',
          boxShadow: selected ? '0 0 0 2px rgba(99, 102, 241, 0.3)' : '0 1px 3px rgba(0,0,0,0.08)',
          cursor: data.style?.cursor || 'default',
          transition: 'all 0.2s',
          width: Number(data.style?.width || 220),
          height: Number(data.style?.height || 120),
          minWidth: '80px',
          minHeight: '34px',
          resize: isEditMode ? 'both' : 'none',
          overflow: 'auto',
        }}
        title={data.hover_text || ''}
      >
        {handles}
        <div style={{ ...nodeLabelTextStyle, whiteSpace: 'pre-wrap' }}>{data.label}</div>
        {data.description && (
          <div style={{ ...nodeSecondaryTextStyle, marginTop: '4px', color: '#64748b' }}>{data.description}</div>
        )}
      </div>
    )
  }

  // Box Display with icons
  const isHandheld = nodeType === 'handheld'
  const isDesktop = nodeType === 'desktop'
  const isScheduler = nodeType === 'scheduler'
  const showIcon = isHandheld || isDesktop || isScheduler

  return (
    <div style={{ position: 'relative' }} title={data.hover_text || ''}>
      {handles}
      <div
        style={{
          padding: '8px 12px',
          backgroundColor: data.style?.backgroundColor || '#3b82f6',
          color: 'white',
          borderRadius: nodeType === 'start' || nodeType === 'end' ? '20px' : '6px',
          border: '2px solid',
          borderColor: data.style?.borderColor || '#2563eb',
          boxShadow: selected ? '0 0 0 3px rgba(79, 70, 229, 0.3)' : '0 2px 4px rgba(0,0,0,0.12)',
          cursor: data.style?.cursor || 'pointer',
          transition: 'all 0.2s',
          minWidth: '100px',
          display: 'flex',
          alignItems: 'center',
          gap: showIcon ? '6px' : '0',
        }}
      >
        {isHandheld && <Smartphone size={14} strokeWidth={2.5} />}
        {isDesktop && <Monitor size={14} strokeWidth={2.5} />}
        {isScheduler && <Clock size={14} strokeWidth={2.5} />}
        <div style={{ flex: 1 }}>
          <div style={nodeLabelTextStyle}>{data.label}</div>
          {data.description && (
            <div style={{ ...nodeSecondaryTextStyle, marginTop: '2px', opacity: 0.9 }}>{data.description}</div>
          )}
        </div>
      </div>
    </div>
  )
}

const nodeTypes = {
  custom: CustomNode,
}

function ProcessFlowViewerInner({ pageName, pageConfig, designMode = false, onOpenHandset }: ProcessFlowViewerProps) {
  const [editMode, setEditMode] = useState(false)
  const authoringActive = designMode && editMode
  const [selectedNode, setSelectedNode] = useState<string | null>(null)
  const [selectedEdge, setSelectedEdge] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [saveMessage, setSaveMessage] = useState<string | null>(null)
  const { setViewport, getViewport } = useReactFlow()
  const editStartNodesRef = useRef<Node[] | null>(null)
  const editStartEdgesRef = useRef<Edge[] | null>(null)
  const editStartNodesSerializedRef = useRef<string | null>(null)
  const editStartEdgesSerializedRef = useRef<string | null>(null)
  const flowContainerRef = useRef<HTMLDivElement | null>(null)
  const toolboxRef = useRef<HTMLDivElement | null>(null)
  const toolboxDragOffsetRef = useRef({ x: 0, y: 0 })
  const [toolboxPosition, setToolboxPosition] = useState({ x: 16, y: 16 })
  const [toolboxDragging, setToolboxDragging] = useState(false)
  const [textResizeActive, setTextResizeActive] = useState(false)

  // Initialize config with defaults if it doesn't exist or is empty
  const config: PageConfig['config'] = pageConfig?.config ?? { nodes: [], edges: [] }
  const { nodes: nodeConfigs = [], edges: edgeConfigs = [] } = config
  const flowConfig = config.flow_config || {}

  // Convert ProcessNode[] to ReactFlow Node[] - memoized to prevent unnecessary recalculations
  const initialNodes: Node[] = useMemo(
    () =>
      nodeConfigs.map(node => {
        const normalizedType = normalizeNodeType(node.type)
        const normalizedDisplay = normalizeDisplayType(node.display, normalizedType)
        return {
          id: node.id,
          type: 'custom',
          position: node.position || { x: 0, y: 0 },
          data: {
            label: node.label,
            description: node.description,
            hover_text: node.hover_text,
            link_page: node.link_page,
            link_url: node.link_url,
            handset_process_key: node.handset_process_key,
            handset_script_location: node.handset_script_location,
            nodeType: normalizedType,
            displayType: normalizedDisplay,
            customStyle: node.style,
            style: getNodeStyle(normalizedType, node.style, false),
            isEditMode: false,
            nodeId: node.id,
          },
        }
      }),
    [nodeConfigs]
  )

  // Convert ProcessEdge[] to ReactFlow Edge[] - Modern style - memoized
  const initialEdges: Edge[] = useMemo(
    () =>
      edgeConfigs.map((edge, index) => ({
        id: edge.id || `edge-${edge.from}-${edge.to}-${index}`,
        source: edge.from,
        target: edge.to,
        sourceHandle: edge.source_handle,
        targetHandle: edge.target_handle,
        label: edge.label,
        type: edge.type || 'bezier',
        animated: edge.animated || false,
        ...baseEdgeStyle,
      })),
    [edgeConfigs]
  )

  const [nodes, setNodes, onNodesChange] = useNodesState(initialNodes)
  const [edges, setEdges, onEdgesChange] = useEdgesState(initialEdges)
  const isInteractive = flowConfig.interactive !== false

  // Determine if we should use fitView or restore saved viewport
  const shouldFitView = !flowConfig.viewport && flowConfig.fit_view !== false

  // Update nodes and edges when pageConfig changes (e.g., navigation or refresh)
  useEffect(() => {
    setNodes(initialNodes)
    setEdges(initialEdges)
  }, [initialNodes, initialEdges, setNodes, setEdges])

  // Restore saved viewport on mount or when page changes
  useEffect(() => {
    const savedViewport = flowConfig.viewport
    if (savedViewport) {
      // Use setTimeout to ensure viewport is set after ReactFlow has rendered
      const timer = window.setTimeout(() => {
        setViewport(savedViewport, { duration: 0 })
      }, 50) // Increased timeout slightly
      return () => window.clearTimeout(timer)
    }
  }, [pageName, flowConfig.viewport, setViewport])

  // Update node styles and edit mode flag when edit mode changes
  useEffect(() => {
    setNodes(nds =>
      nds.map(node => ({
        ...node,
        data: {
          ...node.data,
          isEditMode: authoringActive,
          style: getNodeStyle(node.data.nodeType || 'process', node.data.customStyle, authoringActive),
        },
      }))
    )
  }, [authoringActive, setNodes])

  const hasDraftChanges = useMemo(() => {
    if (!editMode || !editStartNodesSerializedRef.current || !editStartEdgesSerializedRef.current) {
      return false
    }
    return (
      serializeNodesForCompare(nodes) !== editStartNodesSerializedRef.current ||
      serializeEdgesForCompare(edges) !== editStartEdgesSerializedRef.current
    )
  }, [editMode, nodes, edges])

  const enterEditMode = useCallback(() => {
    if (!designMode) return
    editStartNodesRef.current = cloneNodes(nodes)
    editStartEdgesRef.current = cloneEdges(edges)
    editStartNodesSerializedRef.current = serializeNodesForCompare(nodes)
    editStartEdgesSerializedRef.current = serializeEdgesForCompare(edges)
    setSaveMessage(null)
    setEditMode(true)
  }, [designMode, nodes, edges])

  const abandonEditMode = useCallback(() => {
    if (editStartNodesRef.current && editStartEdgesRef.current) {
      setNodes(cloneNodes(editStartNodesRef.current))
      setEdges(cloneEdges(editStartEdgesRef.current))
    }

    setSelectedNode(null)
    setSelectedEdge(null)
    setSaveMessage(null)
    setEditMode(false)
  }, [setNodes, setEdges])

  const cancelEditMode = useCallback(async () => {
    if (hasDraftChanges && !(await confirmDialog('Discard unsaved changes?'))) return
    abandonEditMode()
  }, [abandonEditMode, hasDraftChanges])

  // Design mode is the shell's authoring boundary. Leaving it always restores
  // the last persisted flow and removes every editor affordance.
  useEffect(() => {
    if (!designMode && editMode) abandonEditMode()
  }, [abandonEditMode, designMode, editMode])

  const onNodesChangeTracked = useCallback(
    (changes: NodeChange[]) => {
      onNodesChange(changes)
      if (authoringActive) setSaveMessage(null)
    },
    [authoringActive, onNodesChange]
  )

  const onEdgesChangeTracked = useCallback(
    (changes: EdgeChange[]) => {
      onEdgesChange(changes)
      if (authoringActive) setSaveMessage(null)
    },
    [authoringActive, onEdgesChange]
  )

  const onTextResize = useCallback(
    (nodeId: string, width: number, height: number) => {
      setNodes(nds =>
        nds.map(node => {
          if (node.id !== nodeId || node.data.nodeType !== 'text') return node
          const prevWidth = Number(node.data.customStyle?.width || 0)
          const prevHeight = Number(node.data.customStyle?.height || 0)
          if (prevWidth === width && prevHeight === height) return node
          const customStyle = { ...(node.data.customStyle || {}), width, height }
          return {
            ...node,
            data: {
              ...node.data,
              customStyle,
              style: getNodeStyle(node.data.nodeType || 'text', customStyle, authoringActive),
            },
          }
        })
      )
    },
    [authoringActive, setNodes]
  )

  const onTextResizeStateChange = useCallback((active: boolean) => {
    setTextResizeActive(active)
  }, [])

  useEffect(() => {
    if (!authoringActive) setTextResizeActive(false)
  }, [authoringActive])

  useEffect(() => {
    setNodes(nds =>
      nds.map(node => {
        if (node.data.onTextResize === onTextResize && node.data.nodeId === node.id) return node
        return {
          ...node,
          data: {
            ...node.data,
            nodeId: node.id,
            onTextResize,
            onTextResizeStateChange,
          },
        }
      })
    )
  }, [onTextResize, onTextResizeStateChange, setNodes])

  const startToolboxDrag = useCallback((event: React.MouseEvent<HTMLDivElement>) => {
    const toolbox = toolboxRef.current
    if (!toolbox) return
    const rect = toolbox.getBoundingClientRect()
    toolboxDragOffsetRef.current = {
      x: event.clientX - rect.left,
      y: event.clientY - rect.top,
    }
    setToolboxDragging(true)
    event.preventDefault()
  }, [])

  useEffect(() => {
    if (!toolboxDragging) return

    const handleMove = (event: MouseEvent) => {
      const container = flowContainerRef.current
      const toolbox = toolboxRef.current
      if (!container || !toolbox) return

      const containerRect = container.getBoundingClientRect()
      const rawX = event.clientX - containerRect.left - toolboxDragOffsetRef.current.x
      const rawY = event.clientY - containerRect.top - toolboxDragOffsetRef.current.y
      const maxX = Math.max(8, containerRect.width - toolbox.offsetWidth - 8)
      const maxY = Math.max(8, containerRect.height - toolbox.offsetHeight - 8)

      setToolboxPosition({
        x: Math.min(Math.max(8, rawX), maxX),
        y: Math.min(Math.max(8, rawY), maxY),
      })
    }

    const handleUp = () => setToolboxDragging(false)

    window.addEventListener('mousemove', handleMove)
    window.addEventListener('mouseup', handleUp)
    return () => {
      window.removeEventListener('mousemove', handleMove)
      window.removeEventListener('mouseup', handleUp)
    }
  }, [toolboxDragging])

  // Handle node click - navigate or select
  const onNodeClick: NodeMouseHandler = useCallback(
    (event, node) => {
      if (authoringActive) {
        setSelectedNode(node.id)
        setSelectedEdge(null)
      } else {
        const { link_page, link_url } = node.data
        if (link_page) {
          window.location.hash = buildPageHash(String(link_page), undefined, { defaultView: VIEW_NONE_VALUE })
        } else if (link_url) {
          const safeLink = sanitizeExternalLink(String(link_url))
          if (!safeLink) {
            setSaveMessage('Error: Invalid or unsupported external URL')
            return
          }
          window.open(safeLink, '_blank', 'noopener,noreferrer')
        } else if (node.data.nodeType === 'handheld') {
          if (onOpenHandset) {
            onOpenHandset({
              label: node.data.label,
              description: node.data.description,
              processKey: node.data.handset_process_key,
              scriptLocation: node.data.handset_script_location,
            })
          } else {
            window.location.hash = '#/handset'
          }
        }
      }
    },
    [authoringActive, onOpenHandset]
  )

  // Handle edge click - select in edit mode
  const onEdgeClick = useCallback(
    (event: React.MouseEvent, edge: Edge) => {
      if (authoringActive) {
        setSelectedEdge(edge.id)
        setSelectedNode(null)
      }
    },
    [authoringActive]
  )

  // Handle new connections in edit mode
  const onConnect: OnConnect = useCallback(
    (connection: Connection) => {
      if (authoringActive) {
        setEdges(eds =>
          addEdge(
            {
              ...connection,
              id: `edge-${connection.source}-${connection.sourceHandle || 'default'}-${connection.target}-${connection.targetHandle || 'default'}-${Date.now()}`,
              type: 'bezier',
              ...baseEdgeStyle,
            },
            eds
          )
        )
      }
    },
    [authoringActive, setEdges]
  )

  // Add new node
  const addNode = (
    nodeType: 'page' | 'text' | 'handheld' | 'desktop' | 'scheduler',
    displayType: 'dot' | 'box' = 'box'
  ) => {
    const newId = `node-${Date.now()}`
    const customStyle = nodeType === 'text' ? { width: 220, height: 120 } : undefined
    const newNode: Node = {
      id: newId,
      type: 'custom',
      position: { x: 250, y: 250 },
      data: {
        label:
          nodeType === 'text'
            ? 'Add your text here...'
            : nodeType === 'handheld'
              ? 'Handheld Process'
              : nodeType === 'desktop'
                ? 'Desktop Process'
                : nodeType === 'scheduler'
                  ? 'Scheduler'
                  : 'Page',
        nodeType,
        displayType,
        isEditMode: authoringActive,
        customStyle,
        style: getNodeStyle(nodeType, customStyle, true),
        nodeId: newId,
        onTextResize,
        onTextResizeStateChange,
      },
    }
    setNodes(nds => [...nds, newNode])
    setSelectedNode(newId)
  }

  // Delete selected node
  const deleteNode = () => {
    if (selectedNode) {
      setNodes(nds => nds.filter(n => n.id !== selectedNode))
      setEdges(eds => eds.filter(e => e.source !== selectedNode && e.target !== selectedNode))
      setSelectedNode(null)
    }
  }

  // Delete selected edge
  const deleteEdge = () => {
    if (selectedEdge) {
      setEdges(eds => eds.filter(e => e.id !== selectedEdge))
      setSelectedEdge(null)
    }
  }

  // Update selected node properties
  const updateNodeProperty = (property: string, value: any) => {
    if (!selectedNode) return
    setNodes(nds =>
      nds.map(node => {
        if (node.id === selectedNode) {
          if (
            property === 'label' ||
            property === 'description' ||
            property === 'hover_text' ||
            property === 'link_page' ||
            property === 'link_url' ||
            property === 'handset_process_key' ||
            property === 'handset_script_location'
          ) {
            return { ...node, data: { ...node.data, [property]: value } }
          } else if (property === 'type') {
            const normalizedType = normalizeNodeType(value)
            const normalizedDisplayType =
              normalizedType === 'page' ? (node.data.displayType === 'dot' ? 'dot' : 'box') : 'box'
            return {
              ...node,
              data: {
                ...node.data,
                nodeType: normalizedType,
                displayType: normalizedDisplayType,
                style: getNodeStyle(normalizedType, node.data.customStyle, true),
              },
            }
          }
        }
        return node
      })
    )
  }

  // Update selected edge properties
  const updateEdgeProperty = (property: string, value: any) => {
    if (!selectedEdge) return
    setEdges(eds =>
      eds.map(edge => {
        if (edge.id === selectedEdge) {
          return { ...edge, [property]: value }
        }
        return edge
      })
    )
  }

  // Save changes
  const handleSave = async () => {
    if (!designMode) return
    try {
      setSaving(true)
      setSaveMessage(null)

      // Convert ReactFlow nodes/edges back to ProcessNode/ProcessEdge format
      const savedNodes: ProcessNode[] = nodes.map(node => ({
        id: node.id,
        label: node.data.label || 'Untitled',
        description: node.data.description,
        hover_text: node.data.hover_text,
        type: normalizeNodeType(node.data.nodeType),
        display: normalizeDisplayType(node.data.displayType, normalizeNodeType(node.data.nodeType)),
        position: node.position,
        link_page: node.data.link_page,
        link_url: node.data.link_url,
        handset_process_key: node.data.handset_process_key,
        handset_script_location: node.data.handset_script_location,
        style: node.data.customStyle,
      }))

      const savedEdges: ProcessEdge[] = edges.map(edge => ({
        id: edge.id,
        from: edge.source,
        to: edge.target,
        source_handle: edge.sourceHandle as string | undefined,
        target_handle: edge.targetHandle as string | undefined,
        label: edge.label as string | undefined,
        type: (edge.type as any) || 'bezier',
        animated: edge.animated,
      }))

      // Get current viewport directly from React Flow instance
      const viewport = getViewport()

      // Create updated config
      const updatedConfig = {
        ...config,
        flow_config: {
          ...flowConfig,
          viewport: viewport,
        },
        nodes: savedNodes,
        edges: savedEdges,
      }

      // Save the updated config
      const response = await savePageConfig(pageName, updatedConfig)

      if (!response || response.status !== 'ok') {
        throw new Error('Save failed - server returned unexpected response')
      }

      setSaveMessage('Saved successfully!')
      editStartNodesRef.current = cloneNodes(nodes)
      editStartEdgesRef.current = cloneEdges(edges)
      editStartNodesSerializedRef.current = serializeNodesForCompare(nodes)
      editStartEdgesSerializedRef.current = serializeEdgesForCompare(edges)
      setSelectedNode(null)
      setSelectedEdge(null)
      setEditMode(false)
    } catch (error: any) {
      setSaveMessage(`Error: ${error?.message || 'Failed to save'}`)
    } finally {
      setSaving(false)
    }
  }

  const selectedNodeData = nodes.find(n => n.id === selectedNode)
  const selectedEdgeData = edges.find(e => e.id === selectedEdge)

  if (!pageConfig) {
    return (
      <DelayedLoading>
        <div className="p-4">
          <div className="animate-pulse">
            <div className="h-8 bg-slate-200 rounded mb-4 w-64"></div>
            <div className="h-64 bg-slate-100 rounded"></div>
          </div>
        </div>
      </DelayedLoading>
    )
  }

  return (
    <div className="h-full flex flex-col bg-slate-50">
      {/* Main Content */}
      <div className="flex-1 flex">
        {/* Flow Canvas */}
        <div className="flex-1 relative" ref={flowContainerRef}>
          <ReactFlow
            nodes={nodes}
            edges={edges}
            nodeTypes={nodeTypes}
            connectionMode={ConnectionMode.Loose}
            onNodesChange={onNodesChangeTracked}
            onEdgesChange={onEdgesChangeTracked}
            onNodeClick={onNodeClick}
            onEdgeClick={onEdgeClick}
            onConnect={onConnect}
            connectionLineType={ConnectionLineType.Bezier}
            connectionLineStyle={{ stroke: '#94a3b8', strokeWidth: 2 }}
            fitView={shouldFitView}
            minZoom={0.2}
            defaultViewport={flowConfig.viewport || { x: 0, y: 0, zoom: 1 }}
            nodesConnectable={authoringActive}
            nodesDraggable={authoringActive && !textResizeActive}
            zoomOnScroll={isInteractive && flowConfig.zoom_on_scroll !== false}
            panOnDrag={isInteractive && flowConfig.pan_on_drag !== false}
            attributionPosition="bottom-right"
          >
            <Background color="#cbd5e1" gap={16} />
            <Controls />
            <MiniMap
              position="bottom-right"
              nodeColor={node => {
                const style = node.data?.style || {}
                return style.backgroundColor || '#3b82f6'
              }}
              maskColor="rgba(0, 0, 0, 0.05)"
            />

            {/* Add Node Panel */}
            {authoringActive && (
              <div
                ref={toolboxRef}
                className="absolute z-20 bg-white rounded-lg shadow-lg border p-3 w-64"
                style={{ left: toolboxPosition.x, top: toolboxPosition.y }}
              >
                <div
                  className={`mb-2 -mx-3 -mt-3 px-3 py-2 border-b text-sm font-medium text-slate-700 select-none ${toolboxDragging ? 'cursor-grabbing' : 'cursor-grab'}`}
                  onMouseDown={startToolboxDrag}
                >
                  Editor Toolbox
                </div>

                <div className="text-slate-700 font-medium mb-2 text-sm">Add Boxes</div>
                <div className="grid grid-cols-1 gap-1 mb-3">
                  <button
                    onClick={() => addNode('page', 'dot')}
                    className="px-2 py-1.5 text-xs bg-blue-600 text-white rounded hover:bg-blue-700 transition"
                  >
                    Page (dot)
                  </button>
                  <button
                    onClick={() => addNode('handheld', 'box')}
                    className="px-2 py-1.5 text-xs bg-cyan-600 text-white rounded hover:bg-cyan-700 transition flex items-center justify-center gap-1"
                  >
                    <Smartphone size={12} /> Handheld Process
                  </button>
                  <button
                    onClick={() => addNode('desktop', 'box')}
                    className="px-2 py-1.5 text-xs bg-slate-600 text-white rounded hover:bg-slate-700 transition flex items-center justify-center gap-1"
                  >
                    <Monitor size={12} /> Desktop Process
                  </button>
                  <button
                    onClick={() => addNode('scheduler', 'box')}
                    className="px-2 py-1.5 text-xs bg-pink-600 text-white rounded hover:bg-pink-700 transition flex items-center justify-center gap-1"
                  >
                    <Clock size={12} /> Scheduler
                  </button>
                </div>

                <div className="text-slate-700 font-medium mb-2 text-sm border-t pt-2">Add Text</div>
                <div className="grid grid-cols-1 gap-1">
                  <button
                    onClick={() => addNode('text', 'box')}
                    className="px-2 py-1.5 text-xs bg-slate-600 text-white rounded hover:bg-slate-700 transition"
                  >
                    ✎ Free Text
                  </button>
                </div>
              </div>
            )}

            {/* Control Panel */}
            {(designMode || saveMessage) && (
              <Panel
                position="top-right"
                className="bg-white rounded-lg shadow-lg border p-2 flex items-center gap-2"
                data-authoring-panel="flow-actions"
              >
                {saveMessage && (
                  <span className={`text-xs ${saveMessage.startsWith('Error') ? 'text-red-600' : 'text-green-600'}`}>
                    {saveMessage}
                  </span>
                )}
                {authoringActive ? (
                  <>
                    <button
                      onClick={handleSave}
                      disabled={saving || !hasDraftChanges}
                      className="px-3 py-1.5 bg-green-600 text-white rounded text-xs hover:bg-green-700 transition disabled:opacity-50 flex items-center gap-1.5"
                    >
                      <Save className="w-3.5 h-3.5" />
                      {saving ? 'Saving...' : 'Save'}
                    </button>
                    <button
                      onClick={cancelEditMode}
                      className="px-3 py-1.5 bg-slate-600 text-white rounded text-xs hover:bg-slate-700 transition flex items-center gap-1.5"
                    >
                      <X className="w-3.5 h-3.5" />
                      Cancel
                    </button>
                  </>
                ) : designMode ? (
                  <button
                    onClick={enterEditMode}
                    className="px-3 py-1.5 bg-indigo-600 text-white rounded text-xs hover:bg-indigo-700 transition flex items-center gap-1.5"
                  >
                    <Edit3 className="w-3.5 h-3.5" />
                    Edit Flow
                  </button>
                ) : null}
              </Panel>
            )}
          </ReactFlow>
        </div>

        {/* Property Panel */}
        {authoringActive && (selectedNodeData || selectedEdgeData) && (
          <div className="w-80 bg-white border-l p-4 overflow-y-auto">
            <div className="flex items-center justify-between mb-4">
              <h3 className="font-semibold text-slate-800">
                {selectedNodeData ? 'Node Properties' : 'Edge Properties'}
              </h3>
              <button
                onClick={() => {
                  setSelectedNode(null)
                  setSelectedEdge(null)
                }}
                className="p-1 hover:bg-slate-100 rounded"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {selectedNodeData && (
              <div className="space-y-3">
                <div>
                  <label className="block text-sm text-slate-700 mb-1">Type</label>
                  <select
                    value={normalizeNodeType(selectedNodeData.data.nodeType)}
                    onChange={e => updateNodeProperty('type', e.target.value)}
                    className="w-full border rounded px-3 py-2 text-sm"
                  >
                    <option value="page">Page</option>
                    <option value="handheld">Handheld Process</option>
                    <option value="desktop">Desktop Process</option>
                    <option value="scheduler">Scheduler</option>
                    <option value="text">Text Annotation</option>
                  </select>
                </div>

                <div>
                  <label className="block text-sm text-slate-700 mb-1">Label</label>
                  <input
                    type="text"
                    value={selectedNodeData.data.label || ''}
                    onChange={e => updateNodeProperty('label', e.target.value)}
                    className="w-full border rounded px-3 py-2 text-sm"
                  />
                </div>

                <div>
                  <label className="block text-sm text-slate-700 mb-1">Description</label>
                  <textarea
                    value={selectedNodeData.data.description || ''}
                    onChange={e => updateNodeProperty('description', e.target.value)}
                    className="w-full border rounded px-3 py-2 text-sm"
                    rows={2}
                  />
                </div>

                <div>
                  <label className="block text-sm text-slate-700 mb-1">Hover Text</label>
                  <textarea
                    value={selectedNodeData.data.hover_text || ''}
                    onChange={e => updateNodeProperty('hover_text', e.target.value)}
                    className="w-full border rounded px-3 py-2 text-sm"
                    rows={2}
                    placeholder="Text to show on hover..."
                  />
                  <p className="text-xs text-slate-500 mt-1">Tooltip text that appears when hovering over the node</p>
                </div>

                {selectedNodeData.data.nodeType === 'handheld' && (
                  <>
                    <div>
                      <label className="block text-sm text-slate-700 mb-1">Handset process key</label>
                      <input
                        type="text"
                        value={selectedNodeData.data.handset_process_key || ''}
                        onChange={e => updateNodeProperty('handset_process_key', e.target.value)}
                        className="w-full border rounded px-3 py-2 text-sm"
                        placeholder="inbound.receive_purchase_order"
                      />
                    </div>
                    <div>
                      <label className="block text-sm text-slate-700 mb-1">Handset script location</label>
                      <input
                        type="text"
                        value={selectedNodeData.data.handset_script_location || ''}
                        onChange={e => updateNodeProperty('handset_script_location', e.target.value)}
                        className="w-full border rounded px-3 py-2 text-sm"
                        placeholder="Receive/receive_purchase_order.py"
                      />
                      <p className="text-xs text-slate-500 mt-1">
                        Used for processes without a stable key. Operators only see installations available to their
                        account.
                      </p>
                    </div>
                  </>
                )}

                <div>
                  <label className="block text-sm text-slate-700 mb-1">Link to Page</label>
                  <input
                    type="text"
                    value={selectedNodeData.data.link_page || ''}
                    onChange={e => updateNodeProperty('link_page', e.target.value)}
                    placeholder="page_name"
                    className="w-full border rounded px-3 py-2 text-sm"
                  />
                  <p className="text-xs text-slate-500 mt-1">Internal page name</p>
                </div>

                <div>
                  <label className="block text-sm text-slate-700 mb-1">Link to URL</label>
                  <input
                    type="text"
                    value={selectedNodeData.data.link_url || ''}
                    onChange={e => updateNodeProperty('link_url', e.target.value)}
                    placeholder="https://..."
                    className="w-full border rounded px-3 py-2 text-sm"
                  />
                  <p className="text-xs text-slate-500 mt-1">External URL (opens in new tab)</p>
                </div>

                <button
                  onClick={deleteNode}
                  className="w-full px-3 py-2 bg-red-600 text-white rounded hover:bg-red-700 transition flex items-center justify-center gap-2"
                >
                  <Trash2 className="w-4 h-4" />
                  Delete Node
                </button>
              </div>
            )}

            {selectedEdgeData && (
              <div className="space-y-3">
                <div>
                  <label className="block text-sm text-slate-700 mb-1">Label</label>
                  <input
                    type="text"
                    value={
                      typeof selectedEdgeData.label === 'string'
                        ? selectedEdgeData.label
                        : selectedEdgeData.label != null
                          ? String(selectedEdgeData.label)
                          : ''
                    }
                    onChange={e => updateEdgeProperty('label', e.target.value)}
                    className="w-full border rounded px-3 py-2 text-sm"
                  />
                </div>

                <div>
                  <label className="block text-sm text-slate-700 mb-1">Edge Type</label>
                  <select
                    value={
                      selectedEdgeData.type === 'straight' ||
                      selectedEdgeData.type === 'bezier' ||
                      selectedEdgeData.type === 'smoothstep'
                        ? selectedEdgeData.type
                        : 'bezier'
                    }
                    onChange={e => updateEdgeProperty('type', e.target.value)}
                    className="w-full border rounded px-3 py-2 text-sm"
                  >
                    <option value="smoothstep">Bend</option>
                    <option value="straight">Straight</option>
                    <option value="bezier">Curved</option>
                  </select>
                </div>

                <div>
                  <label className="flex items-center gap-2 text-sm text-slate-700">
                    <input
                      type="checkbox"
                      checked={selectedEdgeData.animated || false}
                      onChange={e => updateEdgeProperty('animated', e.target.checked)}
                      className="rounded"
                    />
                    Animated
                  </label>
                </div>

                <button
                  onClick={deleteEdge}
                  className="w-full px-3 py-2 bg-red-600 text-white rounded hover:bg-red-700 transition flex items-center justify-center gap-2"
                >
                  <Trash2 className="w-4 h-4" />
                  Delete Edge
                </button>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

// Wrapper component with ReactFlowProvider
export default function ProcessFlowViewer(props: ProcessFlowViewerProps) {
  return (
    <ReactFlowProvider>
      <ProcessFlowViewerInner {...props} />
    </ReactFlowProvider>
  )
}
