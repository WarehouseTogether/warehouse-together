/** Small declarative predicates. No scripts, queries, or implicit field mutation. */
export type Condition =
  | { all: Condition[] }
  | { any: Condition[] }
  | { not: Condition }
  | {
      source: 'form' | 'params' | 'row' | 'selection' | 'record'
      field: string
      op: 'eq' | 'ne' | 'in' | 'not_in' | 'gt' | 'gte' | 'lt' | 'lte' | 'empty' | 'not_empty'
      value?: string | number | boolean | null | Array<string | number | boolean | null>
    }
export type ConditionalBehavior = {
  visible_when?: Condition
  required_when?: Condition
  disabled_when?: Condition
  disabled_reason?: string
}
export type ConditionContext = Partial<
  Record<'form' | 'params' | 'row' | 'selection' | 'record', Record<string, unknown>>
>
/** The record a page is shown in: its page, that page's parameters, and the row on screen. */
export type RecordContext = { page: string; params: Record<string, string>; row: Record<string, unknown> }
const empty = (v: unknown) => v === null || v === undefined || (typeof v === 'string' && !v.trim())
const scalar = (v: unknown) => v !== null && ['string', 'boolean', 'number'].includes(typeof v)
const equal = (a: unknown, b: unknown) => scalar(a) && scalar(b) && String(a) === String(b)
const numeric = (v: unknown) =>
  (typeof v === 'number' ||
    (typeof v === 'string' && /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/.test(v.trim()))) &&
  Number.isFinite(Number(v))

export function matchesCondition(rule: Condition, context: ConditionContext, depth = 0): boolean {
  if (!rule || typeof rule !== 'object' || depth > 5) return false
  if ('all' in rule)
    return (
      Array.isArray(rule.all) && rule.all.length > 0 && rule.all.every(r => matchesCondition(r, context, depth + 1))
    )
  if ('any' in rule) return Array.isArray(rule.any) && rule.any.some(r => matchesCondition(r, context, depth + 1))
  if ('not' in rule) return !matchesCondition(rule.not, context, depth + 1)
  const source = context[rule.source]
  const actual = source && Object.prototype.hasOwnProperty.call(source, rule.field) ? source[rule.field] : undefined
  if (rule.op === 'empty') return empty(actual)
  if (rule.op === 'not_empty') return !empty(actual)
  if (empty(actual)) return false
  switch (rule.op) {
    case 'eq':
      return equal(actual, rule.value)
    case 'ne':
      return !equal(actual, rule.value)
    case 'in':
      return Array.isArray(rule.value) && rule.value.some(v => equal(actual, v))
    case 'not_in':
      return Array.isArray(rule.value) && !rule.value.some(v => equal(actual, v))
    default: {
      if (!numeric(actual) || !numeric(rule.value)) return false
      const a = Number(actual),
        b = Number(rule.value)
      if (rule.op === 'gt') return a > b
      if (rule.op === 'gte') return a >= b
      if (rule.op === 'lt') return a < b
      if (rule.op === 'lte') return a <= b
      return false
    }
  }
}
/** True for settings that need a record. Mirrors uses_record in Web/page_system/conditions.py. */
export function usesRecord(value: unknown): boolean {
  if (Array.isArray(value)) return value.some(usesRecord)
  if (!value || typeof value !== 'object') return false
  const item = value as Record<string, unknown>
  if (item.type === 'record_field' || (item.source === 'record' && 'op' in item)) return true
  return Object.values(item).some(usesRecord)
}
export function behaviorState(
  config: ConditionalBehavior & { required?: boolean; readOnly?: boolean },
  context: ConditionContext
) {
  // Opened on its own, a section page has no record, so what depends on one is hidden.
  const missingRecord = !context.record && usesRecord(config)
  return {
    visible: !missingRecord && (!config.visible_when || matchesCondition(config.visible_when, context)),
    required: !!config.required || (!!config.required_when && matchesCondition(config.required_when, context)),
    disabled: !!config.readOnly || (!!config.disabled_when && matchesCondition(config.disabled_when, context)),
  }
}
