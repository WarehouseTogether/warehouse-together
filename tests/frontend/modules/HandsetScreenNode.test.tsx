import React, { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it } from 'vitest'
import type { HandsetFlowNode, HandsetFlowScreen } from '../../../gui/src/lib/api'
import HandsetScreenNode, {
  COMPACT_NODE_HEIGHT,
  SCREEN_NODE_HEIGHT,
  SCREEN_NODE_WIDTH,
  screenNodeSize,
} from '../../../gui/src/modules/HandsetScreenNode'

;(globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
let container: HTMLDivElement | null = null

afterEach(() => {
  act(() => root?.unmount())
  container?.remove()
  root = null
  container = null
})

function render(node: HandsetFlowNode, screens: HandsetFlowScreen[] = [], extra: { selected?: boolean; badges?: React.ReactNode } = {}) {
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  act(() => root!.render(<HandsetScreenNode node={node} screens={screens} selected={!!extra.selected} badges={extra.badges} />))
  return container
}

const stage = (screens: HandsetFlowScreen[], extra: Partial<HandsetFlowNode> = {}): HandsetFlowNode => ({
  id: 'start/s',
  kind: 'stage',
  label: 'scan_location',
  screens: screens.map(s => s.id),
  ...extra,
})

const scan: HandsetFlowScreen = {
  id: 'a', kind: 'input', function: 'start', stage: 's', line: 1, input_type: 'input', options: ['back'],
  text: { kind: 'literal', text: 'Scan FROM Location' },
}
const confirm: HandsetFlowScreen = {
  id: 'b', kind: 'input', function: 'start', stage: 's', line: 2, input_type: 'buttons', options: ['Confirm', 'Back'],
  text: { kind: 'template', text: 'Move {qty} to {location}?', placeholders: ['qty', 'location'] },
}
const alert = (id: string, severity = 'error', text: HandsetFlowScreen['text'] = { kind: 'literal', text: 'Location not found' }): HandsetFlowScreen => ({
  id, kind: 'alert', function: 'start', stage: 's', line: 3, severity, text,
})

const q = (el: HTMLElement, id: string) => el.querySelectorAll(`[data-testid="${id}"]`)

describe('HandsetScreenNode', () => {
  it('shows an input prompt with its text, a scan box and back', () => {
    const el = render(stage([scan]), [scan])
    expect(q(el, 'handset-frame')).toHaveLength(1)
    expect(el.textContent).toContain('scan_location')
    expect(el.textContent).toContain('Scan FROM Location')
    expect(q(el, 'screen-input')).toHaveLength(1)
    expect(q(el, 'screen-back')).toHaveLength(1)
    expect(el.textContent).toContain('Continue')
  })

  it('shows button options with back moved to the action bar, and runtime values as chips', () => {
    const el = render(stage([confirm]), [confirm])
    const options = [...q(el, 'screen-option')].map(o => o.textContent)
    expect(options).toEqual(['Confirm'])
    expect(q(el, 'screen-back')).toHaveLength(1)
    expect(q(el, 'screen-input')).toHaveLength(0)
    expect([...el.querySelectorAll('code')].map(c => c.textContent)).toEqual(['qty', 'location'])
    expect(el.textContent).toContain('Move qty to location?')
  })

  it('shows the first alert when there is no prompt', () => {
    const el = render(stage([alert('x')]), [alert('x')])
    const prompt = q(el, 'screen-prompt')[0]
    expect(prompt.textContent).toBe('Location not found')
    expect(prompt.className).toContain('bg-red-50')
    expect(el.textContent).toContain('Error')

    act(() => root!.unmount())
    const info = alert('y', 'info', { kind: 'literal', text: 'Moved' })
    const el2 = render(stage([info]), [info])
    expect(q(el2, 'screen-prompt')[0].className).not.toContain('bg-red-50')
    expect(el2.textContent).toContain('Info')
  })

  it('shows the fallback for runtime text, or what the script puts there', () => {
    const withFallback = alert('f', 'info', {
      kind: 'dynamic', source: "msg or 'Done'", fallback: { kind: 'literal', text: 'Done' },
    })
    const el = render(stage([withFallback]), [withFallback])
    expect(q(el, 'screen-prompt')[0].textContent).toBe('Done')

    act(() => root!.unmount())
    const bare = alert('g', 'info', { kind: 'dynamic', source: 'msg' })
    const el2 = render(stage([bare]), [bare])
    expect(q(el2, 'screen-prompt')[0].textContent).toBe('msg')
  })

  it('shows a placeholder for options built at runtime', () => {
    const pick: HandsetFlowScreen = { ...confirm, id: 'p', input_type: 'select', options: { dynamic: 'choices' } }
    const el = render(stage([pick]), [pick])
    expect(el.textContent).toContain('(options built at runtime)')
  })

  it('counts the screens it does not draw', () => {
    const screens = [alert('x'), scan, alert('y')]
    const el = render(stage(screens), screens)
    expect(q(el, 'screen-prompt')[0].textContent).toBe('Scan FROM Location')
    expect(q(el, 'more-screens')[0].textContent).toBe('+2 alerts')
  })

  it('draws internal steps and exits as compact nodes without a handset frame', () => {
    const step = stage([], { label: 'fetch_stock' })
    const el = render(step)
    expect(q(el, 'handset-frame')).toHaveLength(0)
    expect(q(el, 'compact-node')[0].className).toContain('border-dashed')
    expect(el.textContent).toContain('Internal step')
    expect(screenNodeSize(step)).toEqual({ width: expect.any(Number), height: COMPACT_NODE_HEIGHT })

    act(() => root!.unmount())
    const el2 = render({ id: 'start/<exit>', kind: 'exit', label: 'exit', screens: [] })
    expect(q(el2, 'handset-frame')).toHaveLength(0)
    expect(q(el2, 'compact-node')[0].className).toContain('bg-slate-800')
    expect(el2.textContent).toBe('End')
  })

  it('warns on flagged nodes', () => {
    const el = render(stage([], { unreachable: true }))
    expect(q(el, 'compact-node')[0].className).toContain('amber')
    expect(el.querySelector('[aria-label="Unreachable"]')).not.toBeNull()
  })

  it('draws a ring when selected, renders badges, and sizes phone nodes', () => {
    const el = render(stage([scan]), [scan], { selected: true, badges: <span>back</span> })
    expect(q(el, 'handset-frame')[0].className).toContain('ring-2')
    expect(el.textContent).toContain('back')
    expect(screenNodeSize(stage([scan]))).toEqual({ width: SCREEN_NODE_WIDTH, height: SCREEN_NODE_HEIGHT })
  })
})
