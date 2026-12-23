/**
 * An image URL safe to show from page data: absolute http(s) or a relative
 * path. Anything else (javascript:, data:, protocol-relative "//host") is
 * refused and returns null.
 */
export function safeImageUrl(value: unknown): string | null {
  if (typeof value !== 'string') return null
  const url = value.trim()
  if (!url || url.includes('\\') || [...url].some(ch => ch.charCodeAt(0) < 32)) return null
  if (/^https?:\/\/[^/]/i.test(url)) return url
  if (url.startsWith('//')) return null
  // Relative: no scheme before the first "/", "?" or "#".
  if (/^[^/?#]*:/.test(url)) return null
  return url
}
