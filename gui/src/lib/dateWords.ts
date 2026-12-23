import { localDateInputValue } from './formValidation'

const pad = (value: number) => String(value).padStart(2, '0')

/** Local midnight for YYYY-MM-DD, or null when it is not a real date. */
export function parseIsoDate(value: unknown): Date | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(value ?? ''))
  if (!match) return null
  const date = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]))
  return pad(date.getDate()) === match[3] ? date : null
}

/** `days` later, as YYYY-MM-DD. */
export function addIsoDays(value: string, days: number, now = new Date()): string {
  const date = parseIsoDate(value) || new Date(now)
  date.setDate(date.getDate() + days)
  return localDateInputValue(date)
}

/**
 * The date a word stands for: today, tomorrow, monday (this week's) or
 * next_monday. Anything else is returned unchanged. Mirrors
 * resolve_date_word in Web/page_system/rendering/helpers/param_utils.py.
 */
export function resolveDateWord<T>(value: T, now = new Date()): T | string {
  const monday = -((now.getDay() + 6) % 7)
  const offset = new Map<unknown, number>([
    ['today', 0],
    ['tomorrow', 1],
    ['monday', monday],
    ['next_monday', monday + 7],
  ]).get(value)
  return offset === undefined ? value : addIsoDays('', offset, now)
}

/** A form field's defaultValue, with date words resolved for date and datetime fields. */
export function fieldDefault(field: { type?: string; defaultValue?: unknown }, now = new Date()) {
  if (field.type !== 'date' && field.type !== 'datetime') return field.defaultValue
  const value = resolveDateWord(field.defaultValue, now)
  return field.type === 'datetime' && value !== field.defaultValue ? `${value}T00:00` : value
}
