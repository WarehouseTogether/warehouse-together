import React, { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'

vi.mock('reactflow', async () => {
  const ReactModule = await import('react')

  const passthrough = ({ children }: { children?: React.ReactNode }) => <>{children}</>
  const flow = ({ children, nodes = [], onNodeClick }: { children?: React.ReactNode; nodes?: any[]; onNodeClick: (event: React.MouseEvent, node: any) => void }) => (
    <div data-testid="process-flow-canvas" data-node-count={nodes.length}>
      {nodes.map(node => <button key={node.id} onClick={event => onNodeClick(event, node)}>{node.data.label}</button>)}
      {children}
    </div>
  )
  const panel = ({
    children,
    position,
    ...props
  }: {
    children?: React.ReactNode
    position?: string
    [key: string]: unknown
  }) => (
    <div {...props} data-testid="react-flow-panel" data-position={position}>
      {children}
    </div>
  )
  const miniMap = ({ position }: { position?: string }) => (
    <div data-testid="react-flow-minimap" data-position={position} />
  )
  const useCollectionState = <T,>(initial: T[]) => {
    const [items, setItems] = ReactModule.useState(initial)
    return [items, setItems, vi.fn()] as const
  }

  return {
    default: flow,
    ReactFlowProvider: passthrough,
    Background: () => null,
    Controls: () => null,
    MiniMap: miniMap,
    Panel: panel,
    Handle: () => null,
    Position: { Left: 'left', Right: 'right', Top: 'top', Bottom: 'bottom' },
    MarkerType: { ArrowClosed: 'arrowclosed' },
    ConnectionLineType: { Bezier: 'bezier' },
    ConnectionMode: { Loose: 'loose' },
    addEdge: (edge: unknown, edges: unknown[]) => [...edges, edge],
    useNodesState: useCollectionState,
    useEdgesState: useCollectionState,
    useReactFlow: () => ({ setViewport: vi.fn(), getViewport: () => ({ x: 0, y: 0, zoom: 1 }) }),
  }
})

vi.mock('../../../gui/src/lib/api', () => ({ savePageConfig: vi.fn(async () => ({ status: 'ok' })) }))

import { savePageConfig } from '../../../gui/src/lib/api'
import ProcessFlowViewer from '../../../gui/src/modules/ProcessFlowViewer'

;(globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const pageConfig = {
  page: { name: 'inbound_process', alias: 'Inbound Process', type: 'process_flow' },
  config: {
    flow_config: { fit_view: true, interactive: true },
    nodes: [{ id: 'start', label: 'Start', type: 'start' as const, position: { x: 0, y: 0 } }],
    edges: [],
  },
}

let root: Root | null = null
let container: HTMLDivElement | null = null

function render(designMode: boolean, config: any = pageConfig, onOpenHandset?: (step: any) => void) {
  if (!container) {
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
  }
  act(() => {
    root?.render(
      <ProcessFlowViewer
        pageName="inbound_process"
        urlParams={new URLSearchParams()}
        pageConfig={config}
        onOpenHandset={onOpenHandset}
        designMode={designMode}
      />
    )
  })
  return container
}

afterEach(() => {
  act(() => root?.unmount())
  container?.remove()
  root = null
  container = null
  vi.restoreAllMocks()
  vi.clearAllMocks()
  window.location.hash = ''
})

describe('ProcessFlowViewer Design mode boundary', () => {
  it('shows authoring only in Design mode and abandons it immediately on exit', () => {
    expect(render(false).textContent).not.toContain('Edit Flow')

    const inDesignMode = render(true)
    expect(inDesignMode.querySelector('[data-testid="react-flow-panel"]')?.getAttribute('data-position')).toBe(
      'top-right'
    )
    expect(inDesignMode.querySelector('[data-testid="react-flow-minimap"]')?.getAttribute('data-position')).toBe(
      'bottom-right'
    )
    expect(inDesignMode.querySelector('[data-testid="react-flow-panel"]')?.getAttribute('data-position')).not.toBe(
      inDesignMode.querySelector('[data-testid="react-flow-minimap"]')?.getAttribute('data-position')
    )
    const editButton = Array.from(inDesignMode.querySelectorAll('button')).find(button =>
      button.textContent?.includes('Edit Flow')
    )
    expect(editButton).toBeTruthy()
    act(() => editButton?.dispatchEvent(new MouseEvent('click', { bubbles: true })))
    expect(inDesignMode.textContent).toContain('Editor Toolbox')
    const addPage = Array.from(inDesignMode.querySelectorAll('button')).find(button =>
      button.textContent?.includes('Page (dot)')
    )
    act(() => addPage?.dispatchEvent(new MouseEvent('click', { bubbles: true })))
    expect(inDesignMode.querySelector('[data-testid="process-flow-canvas"]')?.getAttribute('data-node-count')).toBe('2')

    const backInOperations = render(false)
    expect(backInOperations.textContent).not.toContain('Edit Flow')
    expect(backInOperations.textContent).not.toContain('Editor Toolbox')
    expect(backInOperations.textContent).not.toContain('Node Properties')
    expect(backInOperations.querySelector('[data-testid="process-flow-canvas"]')?.getAttribute('data-node-count')).toBe(
      '1'
    )
  })
})


describe('ProcessFlowViewer operational handoff', () => {
  const config = {
    ...pageConfig,
    config: {
      ...pageConfig.config,
      nodes: [
        { id: 'receive', label: 'Receive Purchase Order', type: 'handheld', description: 'Receive against a purchase order.', handset_process_key: 'inbound.receive_purchase_order' },
        { id: 'blind', label: 'Blind Receive', type: 'handheld', handset_script_location: 'Receive/BlindReceive.py' },
        { id: 'orders', label: 'Purchase Orders', type: 'page', link_page: 'purchase_orders?status=OPEN' },
        { id: 'external', label: 'External', type: 'page', link_url: 'https://example.com/help' },
        { id: 'unsafe', label: 'Unsafe', type: 'page', link_url: 'javascript:alert(1)' },
      ],
    },
  }
  function click(text: string) {
    const button = Array.from(container!.querySelectorAll('button')).find(button => button.textContent === text)!
    expect(button).toBeTruthy()
    act(() => button.click())
  }

  it('hands process identity to the shell without guessing a deployment install ID', () => {
    const handoff = vi.fn()
    render(false, config, handoff)
    click('Receive Purchase Order')
    expect(handoff).toHaveBeenCalledWith({ label: 'Receive Purchase Order', description: 'Receive against a purchase order.', processKey: 'inbound.receive_purchase_order', scriptLocation: undefined })
    click('Blind Receive')
    expect(handoff).toHaveBeenLastCalledWith({ label: 'Blind Receive', description: undefined, processKey: undefined, scriptLocation: 'Receive/BlindReceive.py' })
    expect(window.location.hash).toBe('')
  })

  it('keeps page parameters and safe external links working', () => {
    const open = vi.spyOn(window, 'open').mockReturnValue(null)
    render(false, config)
    click('Purchase Orders')
    expect(window.location.hash).toContain('#/pages/purchase_orders?')
    expect(window.location.hash).toContain('status=OPEN')
    click('External')
    expect(open).toHaveBeenCalledWith('https://example.com/help', '_blank', 'noopener,noreferrer')
    click('Unsafe')
    expect(open).toHaveBeenCalledTimes(1)
  })

  it('edits a handset node without launching it and preserves handoff fields on save', async () => {
    const handoff = vi.fn()
    render(true, config, handoff)
    click('Edit Flow')
    click('Receive Purchase Order')
    expect(handoff).not.toHaveBeenCalled()
    click('Page (dot)')
    const save = Array.from(container!.querySelectorAll('button')).find(button => button.textContent?.trim() === 'Save')!
    await act(async () => save.click())
    const saved = vi.mocked(savePageConfig).mock.calls[0][1] as any
    expect(saved.nodes.find((node: any) => node.id === 'receive').handset_process_key).toBe('inbound.receive_purchase_order')
    expect(saved.nodes.find((node: any) => node.id === 'blind').handset_script_location).toBe('Receive/BlindReceive.py')
  })
})
