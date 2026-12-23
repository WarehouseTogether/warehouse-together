import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const expiredHtml = '<!doctype html><title>400 Bad Request</title><p>The CSRF token has expired.</p>'
const response = (body: string, status = 200) => new Response(body, { status })

beforeEach(() => vi.resetModules())
afterEach(() => vi.unstubAllGlobals())

describe('HTTP CSRF recovery', () => {
  it.each([expiredHtml, JSON.stringify({ error: 'The CSRF token has expired.' })])(
    'refreshes the token and retries a CSRF rejection once: %s',
    async (body) => {
      const fetch = vi.fn()
        .mockResolvedValueOnce(response('{"csrf_token":"expired"}'))
        .mockResolvedValueOnce(response(body, 400))
        .mockResolvedValueOnce(response('{"csrf_token":"fresh"}'))
        .mockResolvedValueOnce(response('{"success":true}'))
      vi.stubGlobal('fetch', fetch)
      const { http } = await import('../../../gui/src/lib/http')
      await expect(http.post('/wave_management/api/orders/available', { wave_id: 98 })).resolves.toEqual({ success: true })
      expect(fetch).toHaveBeenCalledTimes(4)
      expect(fetch.mock.calls[2][0]).toBe('/api/csrf-token')
      expect(fetch.mock.calls[1][1].headers.get('X-CSRFToken')).toBe('expired')
      expect(fetch.mock.calls[3][1].headers.get('X-CSRFToken')).toBe('fresh')
      expect(fetch.mock.calls[3][1].body).toBe('{"wave_id":98}')
    },
  )

  it('does not retry unrelated 400 responses', async () => {
    const fetch = vi.fn()
      .mockResolvedValueOnce(response('{"csrf_token":"token"}'))
      .mockResolvedValueOnce(response('{"error":"Invalid wave"}', 400))
    vi.stubGlobal('fetch', fetch)
    const { http } = await import('../../../gui/src/lib/http')
    await expect(http.post('/example', {})).rejects.toThrow('Invalid wave')
    expect(fetch).toHaveBeenCalledTimes(2)
  })

  it('stops after one retry if the new token is also rejected', async () => {
    const fetch = vi.fn()
      .mockResolvedValueOnce(response('{"csrf_token":"expired"}'))
      .mockResolvedValueOnce(response(expiredHtml, 400))
      .mockResolvedValueOnce(response('{"csrf_token":"fresh"}'))
      .mockResolvedValueOnce(response(expiredHtml, 400))
    vi.stubGlobal('fetch', fetch)
    const { http } = await import('../../../gui/src/lib/http')
    await expect(http.post('/example', {})).rejects.toThrow('The CSRF token has expired.')
    expect(fetch).toHaveBeenCalledTimes(4)
  })

  it('does not replace an explicitly supplied token', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(response(expiredHtml, 400))
    vi.stubGlobal('fetch', fetch)
    const { http } = await import('../../../gui/src/lib/http')
    await expect(http.post('/example', {}, { headers: { 'X-CSRFToken': 'explicit' } })).rejects.toThrow('CSRF token')
    expect(fetch).toHaveBeenCalledTimes(1)
  })
})

describe('HTTP error messages', () => {
  it('uses the messages of structured serial entries and keeps the body', async () => {
    const body = { code: 422, message: 'Serial S1 is unknown', errors: { serial_numbers: [
      { index: 0, serial: 'S1', message: 'Serial S1 is unknown', code: 'SERIAL_OVERRIDE_REQUIRED' },
      { index: 1, serial: 'S2', message: 'Serial S1 is unknown' },
    ] } }
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(response('{"csrf_token":"token"}'))
      .mockResolvedValueOnce(response(JSON.stringify(body), 422)))
    const { http } = await import('../../../gui/src/lib/http')
    const error: any = await http.post('/api/containers/C/packing-completion', {}).catch(err => err)
    expect(error.message).toBe('Serial S1 is unknown')
    expect(error.status).toBe(422)
    expect(error.data.errors.serial_numbers[0].code).toBe('SERIAL_OVERRIDE_REQUIRED')
  })
})

describe('HTTP after the session ends', () => {
  const signInForm = () => {
    const res = response('{"meta":{"code":200},"response":{"csrf_token":"new"}}')
    Object.defineProperty(res, 'redirected', { value: true })
    Object.defineProperty(res, 'url', { value: 'https://wms.example.com/login?next=%2Fgui%2Fpage' })
    return res
  }

  it('reports the sign-in form as an error, not as data', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(signInForm()))
    const { http } = await import('../../../gui/src/lib/http')
    await expect(http.get('/gui/page/warehouse_control/widgets')).rejects.toMatchObject({
      status: 401,
      message: 'You have been signed out. Refresh the page to sign in again.',
    })
  })

  it('does not report a save as successful, even after renewing the CSRF token', async () => {
    const fetch = vi.fn()
      .mockResolvedValueOnce(response('{"csrf_token":"expired"}'))
      .mockResolvedValueOnce(response(expiredHtml, 400))
      .mockResolvedValueOnce(response('{"csrf_token":"fresh"}'))
      .mockResolvedValueOnce(signInForm())
    vi.stubGlobal('fetch', fetch)
    const { http } = await import('../../../gui/src/lib/http')
    await expect(http.post('/example', {})).rejects.toMatchObject({ status: 401 })
  })
})
