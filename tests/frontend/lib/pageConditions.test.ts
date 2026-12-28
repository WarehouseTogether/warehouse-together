import { describe, expect, it } from 'vitest'
import fixtures from '../../fixtures/page_conditions.json'
import { behaviorState, matchesCondition, usesRecord, type Condition } from '../../../gui/src/lib/pageConditions'
describe('page conditions shared contract', () => {
  for (const test of fixtures) it(test.name, () => expect(matchesCondition(test.rule as Condition, test.context)).toBe(test.result))
  it('conditional required adds to permanent required', () => {
    expect(behaviorState({ required: true, required_when: { source: 'form', field: 'x', op: 'eq', value: 1 } }, {}).required).toBe(true)
  })
  it('hides what needs a record when there is none', () => {
    const button = { action: { input: { id: { type: 'record_field', value: 'id' } } } } as any
    expect(usesRecord(button)).toBe(true)
    expect(usesRecord({ source: 'record', value: 'a form field named source' })).toBe(false)
    expect(behaviorState(button, { row: {} }).visible).toBe(false)
    expect(behaviorState(button, { record: {} }).visible).toBe(true)
  })
})
