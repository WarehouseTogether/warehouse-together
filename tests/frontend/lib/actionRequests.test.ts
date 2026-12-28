import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { executePageButtonAction } from '../../../gui/src/lib/api'
import { http, HttpError } from '../../../gui/src/lib/http'
import { newRequestId } from '../../../gui/src/lib/requestId'

let post: any
const key = (call: number) => (post.mock.calls[call][2] as any).headers['Idempotency-Key']
const send = (rows: string[]) =>
  executePageButtonAction('wave_orders', 'add', { selected_rows: rows.map(id => ({ id })) }, new URLSearchParams('wave_id=1'))
    .catch(error => ({ error: String(error) }))

beforeEach(() => {
  vi.useFakeTimers()
  post = vi.spyOn(http, 'post').mockResolvedValue({ success: true } as any)
})
afterEach(() => vi.useRealTimers())

describe('repeating an action', () => {
  it.each([['a lost connection', new TypeError('Failed to fetch')], ['a gateway error', new HttpError(502, 'Bad gateway')]])(
    'uses the same key after %s, so the work is not done twice',
    async (_name, error) => {
      post.mockRejectedValueOnce(error)
      await send(['A', String(error)])
      await send(['A', String(error)])
      await send(['A', String(error)])
      expect(key(1)).toBe(key(0))
      // Answered: pressing the button again is a new request.
      expect(key(2)).not.toBe(key(1))
    }
  )

  it('uses a new key after an answer, for other rows, and after ten minutes', async () => {
    post.mockRejectedValueOnce(new HttpError(400, 'Refused', { error: 'Refused' }))
    await send(['B'])
    await send(['B'])
    expect(key(1)).not.toBe(key(0))

    post.mockRejectedValueOnce(new TypeError('Failed to fetch'))
    await send(['C'])
    await send(['D'])
    expect(key(3)).not.toBe(key(2))
    vi.advanceTimersByTime(10 * 60 * 1000 + 1)
    await send(['C'])
    expect(key(4)).not.toBe(key(2))
  })

  it('has keys on plain HTTP, where crypto.randomUUID is missing', () => {
    vi.stubGlobal('crypto', { getRandomValues: (bytes: Uint8Array) => bytes.map((_, index) => index) })
    expect(newRequestId()).toBe('000102030405060708090a0b0c0d0e0f')
    vi.unstubAllGlobals()
  })
})
