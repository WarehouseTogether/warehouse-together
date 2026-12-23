export type HttpOptions = {
  headers?: Record<string, string>
  body?: any
  credentials?: RequestCredentials
  signal?: AbortSignal
}

export class HttpError extends Error {
  status: number
  data: any
  constructor(status: number, message: string, data?: any) {
    super(message)
    this.name = 'HttpError'
    this.status = status
    this.data = data
  }
}

let csrfTokenCache: string | null = null
let csrfTokenPromise: Promise<string | null> | null = null

function clearCsrfToken() {
  csrfTokenCache = null
  csrfTokenPromise = null
}

function isMutatingMethod(method: string) {
  return method !== 'GET' && method !== 'HEAD' && method !== 'OPTIONS'
}

function isCsrfFailure(status: number, json: any, rawBody: string) {
  // Flask-WTF's default CSRF rejection is HTML, not a JSON API error.
  const message =
    typeof json?.error === 'string'
      ? json.error
      : typeof json?.message === 'string'
        ? json.message
        : !json
          ? rawBody
          : ''
  return status === 400 && message.toLowerCase().includes('csrf token')
}

// Once a session ends, the server answers with the sign-in form, which would look like a success.
function checkSignedIn(res: Response) {
  if (res.redirected && new URL(res.url).pathname === '/login') {
    throw new HttpError(401, 'You have been signed out. Refresh the page to sign in again.')
  }
}

async function getCsrfToken(): Promise<string | null> {
  if (csrfTokenCache) return csrfTokenCache
  if (!csrfTokenPromise) {
    csrfTokenPromise = (async () => {
      try {
        const res = await fetch('/api/csrf-token', { credentials: 'same-origin' })
        if (!res.ok) return null
        const data = await res.json()
        const token = data?.csrf_token || null
        csrfTokenCache = token
        return token
      } catch {
        return null
      } finally {
        csrfTokenPromise = null
      }
    })()
  }
  return csrfTokenPromise
}

export async function fetchCsrfToken(): Promise<string | null> {
  return getCsrfToken()
}

export async function fetchWithCsrf(input: RequestInfo | URL, init: RequestInit = {}): Promise<Response> {
  const method = (init.method || 'GET').toUpperCase()
  const headers = new Headers(init.headers || {})

  if (isMutatingMethod(method) && !headers.has('X-CSRFToken')) {
    const token = await getCsrfToken()
    if (token) headers.set('X-CSRFToken', token)
  }

  return fetch(input, {
    ...init,
    headers,
    credentials: init.credentials || 'same-origin',
  })
}

async function request<T>(method: string, url: string, opts: HttpOptions = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json', ...(opts.headers || {}) }
  const mutates = isMutatingMethod(method)
  if (mutates && !headers['X-CSRFToken']) {
    const token = await getCsrfToken()
    if (token) headers['X-CSRFToken'] = token
  }
  const init: RequestInit = {
    method,
    headers,
    credentials: opts.credentials || 'same-origin',
    signal: opts.signal,
  }
  if (opts.body !== undefined) {
    headers['Content-Type'] = headers['Content-Type'] || 'application/json'
    init.body = typeof opts.body === 'string' ? opts.body : JSON.stringify(opts.body)
  }

  let res = await fetchWithCsrf(url, init)
  checkSignedIn(res)
  const rawBody = await res.text()
  let json: any = null
  try {
    json = rawBody ? JSON.parse(rawBody) : null
  } catch {
    // Non-JSON response; keep json as null
  }
  if (!res.ok && mutates && isCsrfFailure(res.status, json, rawBody) && !opts.headers?.['X-CSRFToken']) {
    clearCsrfToken()
    const retryHeaders = new Headers(init.headers || {})
    retryHeaders.delete('X-CSRFToken')
    const retryInit = { ...init, headers: retryHeaders }
    res = await fetchWithCsrf(url, retryInit)
    checkSignedIn(res)
    const retryRawBody = await res.text()
    try {
      json = retryRawBody ? JSON.parse(retryRawBody) : null
    } catch {
      json = null
    }
    if (res.ok) return json as T

    let retryMessage = (json && (json.error || json.message)) || `HTTP ${res.status}`
    if (!json && retryRawBody) {
      const plain = retryRawBody
        .replace(/<[^>]+>/g, ' ')
        .replace(/\s+/g, ' ')
        .trim()
      if (plain) {
        retryMessage = plain.length > 240 ? `${plain.slice(0, 240)}…` : plain
      }
    }
    throw new HttpError(res.status, retryMessage, json)
  }
  if (!res.ok) {
    let message = (json && (json.error || json.message)) || `HTTP ${res.status}`
    if (!json && rawBody) {
      const plain = rawBody
        .replace(/<[^>]+>/g, ' ')
        .replace(/\s+/g, ' ')
        .trim()
      if (plain) {
        message = plain.length > 240 ? `${plain.slice(0, 240)}…` : plain
      }
    }
    // Flask-Smorest puts field-level validation details in json.errors
    if (json?.errors && typeof json.errors === 'object') {
      const details = Object.entries(json.errors)
        .map(([key, val]) => {
          if (Array.isArray(val) && val.some(item => item && typeof item === 'object')) {
            // Structured entries, such as errors.serial_numbers, carry their own message.
            return [
              ...new Set(val.map(item => (item && typeof item === 'object' ? item.message : item)).filter(Boolean)),
            ].join('; ')
          }
          if (typeof val === 'object' && val !== null) {
            // Nested: { query: { field: ["msg"] } } or { field: ["msg"] }
            return Object.entries(val as Record<string, unknown>)
              .map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(', ') : v}`)
              .join('; ')
          }
          return `${key}: ${val}`
        })
        .join('; ')
      if (details) message = details
    }
    throw new HttpError(res.status, message, json)
  }
  return json as T
}

export const http = {
  get: <T>(url: string, opts?: HttpOptions) => request<T>('GET', url, opts),
  post: <T>(url: string, body?: any, opts?: HttpOptions) => request<T>('POST', url, { ...opts, body }),
  put: <T>(url: string, body?: any, opts?: HttpOptions) => request<T>('PUT', url, { ...opts, body }),
  patch: <T>(url: string, body?: any, opts?: HttpOptions) => request<T>('PATCH', url, { ...opts, body }),
  delete: <T>(url: string, opts?: HttpOptions) => request<T>('DELETE', url, opts),
}
