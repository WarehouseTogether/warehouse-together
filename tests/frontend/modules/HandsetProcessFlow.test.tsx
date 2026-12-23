import React, { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'

vi.mock('reactflow', () => ({
  default: ({ nodes = [], edges = [], onNodeClick }: { nodes?: any[]; edges?: any[]; onNodeClick: (event: unknown, node: any) => void }) => (
    <div data-testid="flow-canvas">
      {nodes.map(node => (
        <div key={node.id}>
          <button data-node={node.id} onClick={event => onNodeClick(event, node)}>
            {node.data.name}
          </button>
          <div data-label={node.id}>{node.data.label}</div>
        </div>
      ))}
      {edges.map(edge => (
        <i key={edge.id} data-edge={`${edge.source}->${edge.target}`} data-from-control={edge.sourceHandle} />
      ))}
    </div>
  ),
  Background: () => null,
  Controls: () => null,
  MiniMap: () => null,
  MarkerType: { ArrowClosed: 'arrowclosed' },
  Position: { Left: 'left', Right: 'right', Bottom: 'bottom' },
  Handle: ({ id }: { id?: string }) => <i data-handle={id || 'in'} />,
}))

const flow = {
  script_location: 'Processes/Move/example.py',
  name: 'Example Move',
  style: 'stages' as const,
  screens: [
    { id: 'start:5', kind: 'input' as const, function: 'start', stage: 'scan', line: 5, input_type: 'input', options: ['back'],
      text: { kind: 'literal' as const, text: 'Scan item', span: { line: 5, col: 40, end_line: 5, end_col: 51 } } },
    { id: 'start:9', kind: 'input' as const, function: 'start', stage: 'confirm', line: 9, input_type: 'buttons', options: ['Confirm', 'Back'],
      text: { kind: 'template' as const, text: 'Move {code}?', placeholders: ['code'] } },
    { id: 'start:12', kind: 'alert' as const, function: 'start', stage: 'confirm', line: 12, severity: 'error',
      text: { kind: 'dynamic' as const, source: "error or 'Failed'", fallback: { kind: 'literal' as const, text: 'Failed' } } },
  ],
  nodes: [
    { id: 'start', kind: 'function' as const, label: 'start', line: 1, screens: [] },
    { id: 'start/scan', kind: 'stage' as const, label: 'scan', line: 4, screens: ['start:5'] },
    { id: 'start/confirm', kind: 'stage' as const, label: 'confirm', line: 8, screens: ['start:9', 'start:12'] },
    { id: 'start/orphan', kind: 'stage' as const, label: 'orphan', line: 14, screens: [], unreachable: true },
    { id: 'start/<exit>', kind: 'exit' as const, label: 'exit', line: null, screens: [] },
  ],
  edges: [
    { from: 'start', to: 'start/scan', kind: 'entry' as const, lines: [2] },
    { from: 'start/scan', to: 'start/confirm', kind: 'transition' as const, lines: [7] },
    { from: 'start/scan', to: 'start/<exit>', kind: 'exit' as const, lines: [6], triggers: ['back'] },
    { from: 'start/confirm', to: 'start/scan', kind: 'transition' as const, lines: [10], triggers: ['Back'] },
  ],
  summary: { screens: 3, editable: 2, stages: 3, functions: 1, shared_flows: 0 },
}

vi.mock('../../../gui/src/lib/api', () => ({
  getHandsetProcessFlow: vi.fn(async () => flow),
  updateHandsetProcessFlowText: vi.fn(),
  forkHandsetProcessInstall: vi.fn(),
  getHandsetProcessFlowSource: vi.fn(),
}))

import {
  forkHandsetProcessInstall,
  getHandsetProcessFlow,
  getHandsetProcessFlowSource,
  updateHandsetProcessFlowText,
} from '../../../gui/src/lib/api'
import { flowEdgeRole, layoutHandsetFlow, rankHandsetFlow } from '../../../gui/src/lib/handsetFlowLayout'
import HandsetProcessFlow from '../../../gui/src/modules/HandsetProcessFlow'

;(globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
let container: HTMLDivElement | null = null

async function render() {
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  await act(async () => {
    root!.render(<HandsetProcessFlow processId={7} />)
  })
}

async function clickNode(id: string) {
  await act(async () => {
    container!.querySelector<HTMLButtonElement>(`[data-node="${id}"]`)!.click()
  })
}

afterEach(() => {
  sessionStorage.clear()
  act(() => root?.unmount())
  container?.remove()
  root = container = null
})

describe('layoutHandsetFlow', () => {
  it('ranks stages by distance from the start and puts the end last', () => {
    const positions = layoutHandsetFlow(flow)
    expect(positions['start'].x).toBeLessThan(positions['start/scan'].x)
    expect(positions['start/scan'].x).toBeLessThan(positions['start/confirm'].x)
    expect(positions['start/<exit>'].x).toBeGreaterThan(positions['start/confirm'].x)
    expect(Object.keys(positions)).toHaveLength(flow.nodes.length)
  })
})

describe('flowEdgeRole', () => {
  const rank = rankHandsetFlow(flow)
  const edge = (from: string, to: string, kind: 'entry' | 'transition' | 'exit' | 'call' = 'transition') => ({ from, to, kind, lines: [1] })

  it('picks out exits, repeats and steps back to an earlier column', () => {
    expect(flowEdgeRole(edge('start/scan', 'start/<exit>', 'exit'), rank)).toBe('exit')
    expect(flowEdgeRole(edge('start/scan', 'start/scan'), rank)).toBe('loop')
    expect(flowEdgeRole(edge('start/confirm', 'start/scan'), rank)).toBe('back')
  })

  it('leaves forward steps, entries and calls alone', () => {
    expect(flowEdgeRole(edge('start/scan', 'start/confirm'), rank)).toBeNull()
    expect(flowEdgeRole(edge('start', 'start/scan', 'entry'), rank)).toBeNull()
    expect(flowEdgeRole(edge('start/confirm', 'start', 'call'), rank)).toBeNull()
  })
})

describe('HandsetProcessFlow', () => {
  const drawnEdges = () => [...container!.querySelectorAll('[data-edge]')].map(edge => edge.getAttribute('data-edge'))
  const chooseView = async (name: string) => {
    await act(async () => {
      ;[...container!.querySelectorAll<HTMLButtonElement>('[aria-label="Diagram view"] button')].find(button => button.textContent === name)!.click()
    })
  }

  it('opens tidy: back steps and exits become badges instead of arrows', async () => {
    await render()
    expect(drawnEdges()).toEqual(['start->start/scan', 'start/scan->start/confirm'])
    expect(container!.querySelector('[data-node="start/<exit>"]')).toBeNull()
    expect(container!.querySelector('[data-label="start/scan"]')!.textContent).toContain('exit')
    expect(container!.querySelector('[data-label="start/confirm"]')!.textContent).toContain('← scan')
  })

  it('draws the hidden routes of the selected stage', async () => {
    await render()
    await clickNode('start/scan')
    expect(drawnEdges()).toContain('start/scan->start/<exit>')
    expect(container!.querySelector('[data-node="start/<exit>"]')).not.toBeNull()
  })

  it('draws every arrow in the full view and remembers the choice', async () => {
    await render()
    await chooseView('All arrows')
    expect(drawnEdges()).toHaveLength(flow.edges.length)
    expect(container!.querySelector('[data-node="start/<exit>"]')).not.toBeNull()
    expect(container!.querySelector('[data-testid="handset-flow-badges"]')).toBeNull()
    expect(sessionStorage.getItem('handsetFlowView')).toBe('full')
  })

  it('still lists back steps and exits under Goes to', async () => {
    await render()
    await clickNode('start/confirm')
    const goesTo = [...container!.querySelectorAll('aside button')].map(button => button.textContent)
    expect(goesTo.some(text => text!.includes('scan') && text!.includes('back') && text!.includes('line 10'))).toBe(true)
    await clickNode('start/scan')
    expect([...container!.querySelectorAll('aside button')].some(button => button.textContent!.includes('exit'))).toBe(true)
  })

  it('folds shared flows into the calling stage in the tidy view only', async () => {
    const withShared = structuredClone(flow) as any
    withShared.nodes.push({ id: 'Common/Flows/scan.py:call', kind: 'external', label: 'scan.call', line: 1, screens: [], folded: true })
    withShared.edges.push({ from: 'start/scan', to: 'Common/Flows/scan.py:call', kind: 'call', lines: [5] })
    withShared.screens.push({
      id: 'start/scan@5.0', kind: 'alert', function: 'call', stage: 'scan', line: 9, severity: 'error',
      text: { kind: 'literal', text: 'Cannot be blank.', file: 'Common/Flows/scan.py' },
      origin: { file: 'Common/Flows/scan.py', function: 'call', call_line: 5 },
    })
    withShared.nodes[1].screens.push('start/scan@5.0')
    vi.mocked(getHandsetProcessFlow).mockResolvedValueOnce(withShared)
    await render()
    expect(container!.querySelector('[data-node="Common/Flows/scan.py:call"]')).toBeNull()
    await clickNode('start/scan')
    const cards = container!.querySelectorAll('[data-testid="handset-flow-screen"]')
    expect(cards).toHaveLength(2)
    expect(cards[1].textContent).toContain('Shared text from Common/Flows/scan.py')
    expect(cards[1].querySelector('[aria-label="Edit text"]')).toBeNull()
    await act(async () => {
      ;[...container!.querySelectorAll('button')].find(button => button.textContent === 'All arrows')!.click()
    })
    expect(container!.querySelector('[data-node="Common/Flows/scan.py:call"]')).not.toBeNull()
  })

  it('shows what one app uses, and everything possible on request', async () => {
    const forApp = structuredClone(flow) as any
    forApp.title = 'Receive RMA'
    forApp.settings_applied = { allow_listing: true, label: 'RMA' }
    forApp.screens[0].text.preview = 'Scan RMA item'
    vi.mocked(getHandsetProcessFlow).mockResolvedValueOnce(forApp)
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
    await act(async () => {
      root!.render(<HandsetProcessFlow processId={7} installId={3} />)
    })
    expect(getHandsetProcessFlow).toHaveBeenLastCalledWith(7, 3)
    const settings = container.querySelector('[data-testid="handset-flow-settings"]')!
    expect(settings.textContent).toContain('allow_listing')
    expect(settings.textContent).toContain('on')
    expect(container.querySelector('[data-label="start/scan"]')!.textContent).toContain('Scan RMA item')
    expect(container.querySelector('[data-label="start/scan"]')!.textContent).toContain('Receive RMA')

    const everything = structuredClone(flow) as any
    everything.screens[0].option_conditions = { back: [{ setting: 'allow_back', default: true, op: 'truthy', value: null }] }
    everything.screens[1].conditions = [{ setting: 'mode', default: 'FULL', op: 'ne', value: 'QUICK' }]
    vi.mocked(getHandsetProcessFlow).mockResolvedValueOnce(everything)
    await act(async () => {
      ;[...container!.querySelectorAll('button')].find(button => button.textContent === 'Everything possible')!.click()
    })
    expect(getHandsetProcessFlow).toHaveBeenLastCalledWith(7, undefined)
    await clickNode('start/scan')
    expect(container.textContent).toContain('“back” only when allow_back is on')
    await clickNode('start/confirm')
    expect(container.textContent).toContain('Only shown when mode is not QUICK')
  })

  it('draws each step from the control that causes it', async () => {
    const withConfirm = structuredClone(flow) as any
    withConfirm.nodes.push({ id: 'start/done', kind: 'stage', label: 'done', line: 20, screens: [] })
    withConfirm.edges.push({ from: 'start/confirm', to: 'start/done', kind: 'transition', lines: [11], triggers: ['not:Back'] })
    vi.mocked(getHandsetProcessFlow).mockResolvedValueOnce(withConfirm)
    await render()
    await act(async () => {
      ;[...container!.querySelectorAll('button')].find(button => button.textContent === 'All arrows')!.click()
    })
    const control = (edge: string) => container!.querySelector(`[data-edge="${edge}"]`)!.getAttribute('data-from-control')
    expect(control('start/scan->start/<exit>')).toBe('back')
    expect(control('start/scan->start/confirm')).toBe('continue')
    expect(control('start/confirm->start/scan')).toBe('back')
    expect(control('start/confirm->start/done')).toBe('option:0')
    expect(control('start->start/scan')).toBe('out')
    expect(container!.querySelector('[data-label="start/scan"] [data-handle="back"]')).not.toBeNull()
    await clickNode('start/confirm')
    expect(container!.textContent).toContain('on Back')
  })

  it('summarises the process and lists stages that cannot run', async () => {
    await render()
    expect(getHandsetProcessFlow).toHaveBeenCalledWith(7, undefined)
    expect(container!.textContent).toContain('3 screens, 2 with text')
    expect(container!.textContent).toContain('Nothing moves to this stage')
  })

  it('shows the screens and onward steps of a selected stage', async () => {
    await render()
    await clickNode('start/confirm')
    const screens = container!.querySelectorAll('[data-testid="handset-flow-screen"]')
    expect(screens).toHaveLength(2)
    expect(screens[0].textContent).toContain('Move code?')
    expect(screens[0].textContent).toContain('Confirm')
    expect(screens[1].textContent).toContain("error or 'Failed'")
    expect(screens[1].textContent).toContain('Worked out while the process runs')
    expect(container!.textContent).toContain('Goes to')
    expect(container!.textContent).toContain('line 10')
  })

  async function editScanText(value: string) {
    await clickNode('start/scan')
    await act(async () => {
      container!.querySelector<HTMLButtonElement>('[aria-label="Edit text"]')!.click()
    })
    const textarea = container!.querySelector<HTMLTextAreaElement>('textarea')!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(textarea, value)
      textarea.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await act(async () => {
      ;[...container!.querySelectorAll('button')].find(button => button.textContent === 'Save to script')!.click()
    })
  }

  it('saves edited text to the script and shows the re-read flow', async () => {
    const edited = structuredClone(flow)
    edited.screens[0].text.text = 'Scan the item label'
    vi.mocked(updateHandsetProcessFlowText).mockResolvedValueOnce(edited)
    await render()
    await editScanText('Scan the item label')
    expect(updateHandsetProcessFlowText).toHaveBeenCalledWith(7, {
      span: { line: 5, col: 40, end_line: 5, end_col: 51 },
      expected_text: 'Scan item',
      text: 'Scan the item label',
      install_id: undefined,
      file: undefined,
    })
    expect(container!.querySelector('textarea')).toBeNull()
    expect(container!.querySelector('[data-testid="handset-flow-screen"]')!.textContent).toContain('Scan the item label')
  })

  it('keeps the editor open and explains a refused edit', async () => {
    vi.mocked(updateHandsetProcessFlowText).mockRejectedValueOnce(new Error('The script has changed since this screen was loaded.'))
    await render()
    await editScanText('Something else')
    expect(container!.querySelector('textarea')!.value).toBe('Something else')
    expect(container!.textContent).toContain('The script has changed')
  })

  it('offers no editor for text built at runtime', async () => {
    await render()
    await clickNode('start/confirm')
    const cards = container!.querySelectorAll('[data-testid="handset-flow-screen"]')
    expect(cards[1].querySelector('[aria-label="Edit text"]')).toBeNull()
  })

  async function renderForApp(props: Record<string, unknown> = {}) {
    container = document.createElement('div')
    document.body.appendChild(container)
    root = createRoot(container)
    await act(async () => {
      root!.render(<HandsetProcessFlow processId={7} installId={3} appsOnProcess={3} {...props} />)
    })
  }
  const press = async (label: string) => {
    await act(async () => {
      ;[...container!.querySelectorAll('button')].find(button => button.textContent!.startsWith(label))!.click()
    })
  }

  it('asks whether a first edit is for the base process or just this app', async () => {
    const onForked = vi.fn()
    vi.mocked(updateHandsetProcessFlowText).mockClear()
    vi.mocked(updateHandsetProcessFlowText).mockResolvedValue(structuredClone(flow))
    vi.mocked(forkHandsetProcessInstall).mockResolvedValueOnce({ id: 3, process_id: 99 } as any)
    await renderForApp({ onForked })
    await editScanText('Scan the label')
    expect(container!.textContent).toContain('2 other apps also use')
    expect(updateHandsetProcessFlowText).not.toHaveBeenCalled()

    await press('Just this app')
    expect(forkHandsetProcessInstall).toHaveBeenCalledWith(3)
    expect(vi.mocked(updateHandsetProcessFlowText).mock.calls[0][0]).toBe(99)
    expect(onForked).toHaveBeenCalledWith({ id: 3, process_id: 99 })
  })

  it('edits the base when asked, and does not ask again', async () => {
    vi.mocked(updateHandsetProcessFlowText).mockClear()
    vi.mocked(forkHandsetProcessInstall).mockClear()
    vi.mocked(updateHandsetProcessFlowText).mockResolvedValue(structuredClone(flow))
    await renderForApp()
    await editScanText('Scan the label')
    await press('The base process')
    expect(forkHandsetProcessInstall).not.toHaveBeenCalled()
    expect(vi.mocked(updateHandsetProcessFlowText).mock.calls[0][0]).toBe(7)
    await editScanText('Scan again')
    expect(container!.querySelector('[role="dialog"]')).toBeNull()
    expect(updateHandsetProcessFlowText).toHaveBeenCalledTimes(2)
  })

  it('does not ask for an app that already has its own copy, or for shared text', async () => {
    vi.mocked(updateHandsetProcessFlowText).mockClear()
    vi.mocked(updateHandsetProcessFlowText).mockResolvedValue(structuredClone(flow))
    const forked = structuredClone(flow) as any
    forked.script_location = 'Processes/Forks/Move/example__app_3.py'
    vi.mocked(getHandsetProcessFlow).mockResolvedValueOnce(forked)
    await renderForApp()
    await editScanText('Scan the label')
    expect(container!.querySelector('[role="dialog"]')).toBeNull()
    expect(updateHandsetProcessFlowText).toHaveBeenCalledTimes(1)
    act(() => root?.unmount())
    container?.remove()

    const shared = structuredClone(flow) as any
    shared.screens[0].text.file = 'Common/Flows/scan.py'
    vi.mocked(getHandsetProcessFlow).mockResolvedValueOnce(shared)
    await renderForApp()
    await clickNode('start/scan')
    await act(async () => {
      container!.querySelector<HTMLButtonElement>('[aria-label="Edit text"]')!.click()
    })
    expect(container!.textContent).toContain('applies to every process that uses it')
    const textarea = container!.querySelector<HTMLTextAreaElement>('textarea')!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(textarea, 'Scan it')
      textarea.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await press('Save to script')
    expect(container!.querySelector('[role="dialog"]')).toBeNull()
    expect(vi.mocked(updateHandsetProcessFlowText).mock.calls[1][1].file).toBe('Common/Flows/scan.py')
  })

  it('shows the code behind a stage on request', async () => {
    const withLines = structuredClone(flow) as any
    withLines.nodes[1].end_line = 7
    vi.mocked(getHandsetProcessFlow).mockResolvedValueOnce(withLines)
    vi.mocked(getHandsetProcessFlowSource).mockResolvedValueOnce({ line: 4, end_line: 7, lines: ['if stage == "scan":', '    code = await scan()'] })
    await render()
    await clickNode('start/scan')
    await press('View code')
    expect(getHandsetProcessFlowSource).toHaveBeenCalledWith(7, { line: 4, end_line: 7, file: undefined })
    const code = container!.querySelector('[data-testid="handset-flow-code"]')!
    expect(code.textContent).toContain('code = await scan()')
    expect(code.textContent).toContain('5')
    await press('Hide code')
    expect(container!.querySelector('[data-testid="handset-flow-code"]')).toBeNull()
  })

  it('reports a load failure', async () => {
    vi.mocked(getHandsetProcessFlow).mockRejectedValueOnce(new Error('Script not found'))
    await render()
    expect(container!.textContent).toContain('Script not found')
  })
})
