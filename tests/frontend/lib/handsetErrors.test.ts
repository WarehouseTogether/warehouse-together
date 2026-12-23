import { describe, expect, it } from 'vitest'

import { parseHandsetError } from '../../../gui/src/lib/handsetErrors'

describe('parseHandsetError', () => {
  it('returns a stable fallback for an empty error', () => {
    expect(parseHandsetError('')).toEqual({ message: 'Unknown error' })
  })

  it('separates query details from the user-facing summary', () => {
    const raw = 'Database error: container was not found\nQuery content: select * from containers'

    expect(parseHandsetError(raw)).toEqual({
      message: 'container was not found',
      details: raw,
    })
  })

  it('preserves explicitly supplied details', () => {
    expect(parseHandsetError('Unable to complete move', 'HTTP 409')).toEqual({
      message: 'Unable to complete move',
      details: 'HTTP 409',
    })
  })
})
