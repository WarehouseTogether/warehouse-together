import { behaviorState, type ConditionalBehavior, type ConditionContext } from './pageConditions'

export type ConfiguredFormField = ConditionalBehavior & {
  type?: string
  name?: string
  label?: string
  required?: boolean
  minlength?: number
  maxlength?: number
  min?: number | string
  max?: number | string
  pattern?: string
  placeholder?: string
  multiple?: boolean
}

const isEmptyValue = (value: unknown): boolean =>
  value === undefined || value === null || (typeof value === 'string' && value.trim() === '')

const DATE_ONLY_PATTERN = /^\d{4}-\d{2}-\d{2}$/

export function localDateInputValue(date: Date = new Date()): string {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

export function resolveConfiguredDateBoundary(
  boundary: number | string | undefined,
  now: Date = new Date()
): string | undefined {
  if (boundary === undefined || boundary === null || boundary === '') return undefined
  if (String(boundary).trim().toLowerCase() === 'today') return localDateInputValue(now)
  return String(boundary)
}

export function validateConfiguredForm(
  structure: ConfiguredFormField[],
  values: Record<string, unknown>,
  now: Date = new Date(),
  context: ConditionContext = {}
): Record<string, string> {
  const errors: Record<string, string> = {}

  structure.forEach(field => {
    if (!field.name || ['button', 'header', 'alert', 'image', 'label_preview'].includes(field.type || '')) return

    const behavior = behaviorState(field, { ...context, form: values })
    if (!behavior.visible) return
    const value = values[field.name]
    const label = field.label || field.name
    const valueText = value === undefined || value === null ? '' : String(value)
    const isMultiple = !!field.multiple && (field.type === 'select' || field.type === 'model_select')
    const empty = isEmptyValue(value) || (isMultiple && Array.isArray(value) && value.length === 0)

    if (behavior.required && empty) {
      errors[field.name] = `${label} is required.`
      return
    }

    if (empty || field.type === 'file') return

    if (isMultiple) {
      // A multi-select value is a list of option values; text rules do not apply.
      if (!Array.isArray(value) || value.some(item => item !== null && typeof item === 'object')) {
        errors[field.name] = `${label} must be a list of values.`
      }
      return
    }

    const characterCount = Array.from(valueText).length
    if (field.minlength !== undefined && characterCount < Number(field.minlength)) {
      errors[field.name] = `${label} must be at least ${field.minlength} characters long.`
      return
    }

    if (field.maxlength !== undefined && characterCount > Number(field.maxlength)) {
      errors[field.name] = `${label} must be no more than ${field.maxlength} characters long.`
      return
    }

    if (field.pattern) {
      try {
        if (!new RegExp(field.pattern).test(valueText)) {
          errors[field.name] = field.placeholder
            ? `${label} must look like ${field.placeholder}.`
            : `${label} does not match the required pattern.`
          return
        }
      } catch {
        // Invalid patterns remain a server-side configuration concern.
      }
    }

    if (field.type === 'number') {
      const numericValue = Number(value)
      if (
        (typeof value !== 'string' && typeof value !== 'number') ||
        !/^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$/.test(valueText.trim()) ||
        !Number.isFinite(numericValue)
      ) {
        errors[field.name] = `${label} must be a valid number.`
        return
      }
      if (field.min !== undefined && numericValue < Number(field.min)) {
        errors[field.name] = `${label} must be at least ${field.min}.`
        return
      }
      if (field.max !== undefined && numericValue > Number(field.max)) {
        errors[field.name] = `${label} must be no more than ${field.max}.`
      }
    }

    if (field.type === 'date') {
      const parsed = new Date(`${valueText}T00:00:00Z`)
      if (
        !DATE_ONLY_PATTERN.test(valueText) ||
        !Number.isFinite(parsed.getTime()) ||
        parsed.toISOString().slice(0, 10) !== valueText
      ) {
        errors[field.name] = `${label} must be a valid date.`
        return
      }
      const minimum = resolveConfiguredDateBoundary(field.min, now)
      const maximum = resolveConfiguredDateBoundary(field.max, now)
      if (minimum && valueText < minimum) {
        errors[field.name] =
          field.min === 'today' ? `${label} cannot be before today.` : `${label} must be on or after ${minimum}.`
      } else if (maximum && valueText > maximum) {
        errors[field.name] =
          field.max === 'today' ? `${label} cannot be after today.` : `${label} must be on or before ${maximum}.`
      }
    }
  })

  return errors
}
