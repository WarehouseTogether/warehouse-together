import { describe, expect, it } from 'vitest'
import fixtures from '../../fixtures/page_conditions.json'
import { behaviorState, matchesCondition, type Condition } from '../../../gui/src/lib/pageConditions'
describe('page conditions shared contract', () => {
  for (const test of fixtures) it(test.name, () => expect(matchesCondition(test.rule as Condition, test.context)).toBe(test.result))
  it('conditional required adds to permanent required', () => {
    expect(behaviorState({ required: true, required_when: { source: 'form', field: 'x', op: 'eq', value: 1 } }, {}).required).toBe(true)
  })
})
