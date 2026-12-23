import React, { act, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it } from 'vitest'
import BehaviorEditor from '../../../gui/src/components/core/BehaviorEditor'
import { matchesCondition, type ConditionalBehavior } from '../../../gui/src/lib/pageConditions'

it('authors, edits and removes a conditional rule through the editor', () => {
  (globalThis as any).IS_REACT_ACT_ENVIRONMENT = true
  const container = document.createElement('div')
  document.body.appendChild(container)
  const root = createRoot(container)
  let current: ConditionalBehavior = {}
  function Editor() {
    const [value, setValue] = useState<ConditionalBehavior>({})
    current = value
    return <BehaviorEditor value={value} references={[{ source: 'form', field: 'status', label: 'Status' }]} onChange={updates => setValue(old => ({ ...old, ...updates }))} />
  }
  try {
    act(() => root.render(<Editor />))
    const toggle = container.querySelector('input[type="checkbox"]') as HTMLInputElement
    act(() => toggle.click())
    const input = container.querySelector('[aria-label="Comparison value"]') as HTMLInputElement
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, 'OPEN')
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    expect(matchesCondition(current.visible_when!, { form: { status: 'OPEN' } })).toBe(true)
    expect(matchesCondition(current.visible_when!, { form: { status: 'CLOSED' } })).toBe(false)
    act(() => toggle.click())
    expect(current.visible_when).toBeUndefined()
    expect(container.querySelector('[aria-label="Comparison value"]')).toBeNull()
  } finally {
    act(() => root.unmount())
    container.remove()
  }
})
