/** A random id for one request. crypto.randomUUID is unavailable on plain HTTP, which many warehouse networks use. */
export const newRequestId = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('')
