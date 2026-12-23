import type { FormField, ChangeEntry } from './types'

export function cls(...args: Array<string | false | null | undefined>): string {
  return args.filter(Boolean).join(' ')
}

function cloneConfig<T>(value: T): T {
  return JSON.parse(JSON.stringify(value))
}

function slugifyActionId(value: string): string {
  const cleaned = value
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
  return cleaned || 'action'
}

function deriveButtonId(field: Record<string, any>, index: number, usedIds: Set<string>): string {
  const candidates = [field.id, field.name, field._id, field.button_label, field.label, `action_${index + 1}`]

  let base = 'action'
  for (const candidate of candidates) {
    if (typeof candidate === 'string' && candidate.trim()) {
      base = slugifyActionId(candidate)
      break
    }
  }

  let nextId = base
  let suffix = 2
  while (usedIds.has(nextId)) {
    nextId = `${base}_${suffix}`
    suffix += 1
  }
  usedIds.add(nextId)
  return nextId
}

export function ensureFormStructure(config: any): FormField[] {
  config.form_structure = Array.isArray(config.form_structure) ? config.form_structure : []
  const arr = config.form_structure as FormField[]
  // Ensure stable IDs for DnD
  arr.forEach((field, idx) => {
    if (!field._id) {
      field._id = `${field.type || 'field'}_${idx}_${Math.random().toString(36).slice(2, 8)}`
    }
  })
  return arr
}

export function createNewField(type: FormField['type']): FormField {
  const timestamp = Date.now()
  const baseField: FormField = {
    type,
    name: `${type}_${timestamp}`,
    label: type.charAt(0).toUpperCase() + type.slice(1),
    _id: `new_${timestamp}_${Math.random().toString(36).slice(2, 6)}`,
  }

  // Type-specific defaults
  switch (type) {
    case 'select':
      baseField.options = [
        { value: 'A', label: 'Option A' },
        { value: 'B', label: 'Option B' },
      ]
      break
    case 'guid':
      // Typical GUID field name
      baseField.name = `guid_${timestamp}`
      baseField.placeholder = 'xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx'
      break
    case 'radio':
      baseField.options = [
        { value: 'yes', label: 'Yes' },
        { value: 'no', label: 'No' },
      ]
      break
    case 'button':
      baseField.id = `action_${timestamp}`
      baseField.button_label = 'Submit'
      break
    case 'autogen_id':
      // Hidden-ish field; server will generate UUID if missing
      baseField.name = `id_${timestamp}`
      break
  }

  return baseField
}

export function stringifyShort(value: any): string {
  try {
    return JSON.stringify(value)
  } catch {
    return String(value)
  }
}

export function buildDiff(before: any, after: any, basePath = ''): ChangeEntry[] {
  const changes: ChangeEntry[] = []
  const beforeKeys = before && typeof before === 'object' ? Object.keys(before) : []
  const afterKeys = after && typeof after === 'object' ? Object.keys(after) : []
  const allKeys = Array.from(new Set([...beforeKeys, ...afterKeys])).sort()

  for (const key of allKeys) {
    const path = basePath ? `${basePath}.${key}` : key
    const beforeValue = before ? before[key] : undefined
    const afterValue = after ? after[key] : undefined
    const beforeIsObject = beforeValue && typeof beforeValue === 'object'
    const afterIsObject = afterValue && typeof afterValue === 'object'

    if (beforeValue === undefined && afterValue !== undefined) {
      changes.push({ path, type: 'added', after: afterValue })
    } else if (beforeValue !== undefined && afterValue === undefined) {
      changes.push({ path, type: 'removed', before: beforeValue })
    } else if (beforeIsObject || afterIsObject) {
      changes.push(...buildDiff(beforeValue, afterValue, path))
    } else if (beforeValue !== afterValue) {
      changes.push({ path, type: 'changed', before: beforeValue, after: afterValue })
    }
  }

  return changes
}

export function serializeConfigForPersistence(config: any): any {
  const next = cloneConfig(config || {})
  if (!Array.isArray(next.form_structure)) return next

  const usedButtonIds = new Set<string>()
  next.form_structure = next.form_structure.map((field: any, index: number) => {
    if (!field || typeof field !== 'object') return field
    const normalized = { ...field }
    delete normalized._id

    if (normalized.type === 'button') {
      normalized.id =
        typeof field.id === 'string' && field.id.trim() ? field.id : deriveButtonId(field, index, usedButtonIds)
      usedButtonIds.add(normalized.id)
    }

    return normalized
  })

  return next
}
