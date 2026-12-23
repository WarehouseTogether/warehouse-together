import { expect, it } from 'vitest'
import { addIsoDays, fieldDefault, parseIsoDate, resolveDateWord } from '../../../gui/src/lib/dateWords'

const tuesday = new Date(2026, 11, 22, 23, 30)
const sunday = new Date(2026, 11, 27, 9)

it('resolves date words in local time and leaves other values alone', () => {
  expect(['today', 'tomorrow', 'monday', 'next_monday'].map(word => resolveDateWord(word, tuesday))).toEqual([
    '2026-12-22',
    '2026-12-23',
    '2026-12-21',
    '2026-12-28',
  ])
  // Sunday belongs to the week that started the Monday before.
  expect(resolveDateWord('monday', sunday)).toBe('2026-12-21')
  expect(resolveDateWord('next_monday', sunday)).toBe('2026-12-28')
  expect(resolveDateWord('2026-01-05', tuesday)).toBe('2026-01-05')
  expect(resolveDateWord('', tuesday)).toBe('')
})

it('steps days across month ends and clock changes, and rejects impossible dates', () => {
  expect(addIsoDays('2026-12-31', 1)).toBe('2027-01-01')
  expect(addIsoDays('2027-03-28', 1)).toBe('2027-03-29')
  expect(parseIsoDate('2026-02-31')).toBeNull()
})

it('applies words to date and datetime form fields only', () => {
  expect(fieldDefault({ type: 'date', defaultValue: 'tomorrow' }, tuesday)).toBe('2026-12-23')
  expect(fieldDefault({ type: 'datetime', defaultValue: 'today' }, tuesday)).toBe('2026-12-22T00:00')
  expect(fieldDefault({ type: 'text', defaultValue: 'today' }, tuesday)).toBe('today')
})
