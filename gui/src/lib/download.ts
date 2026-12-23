import { HttpError } from './http'

/** A file an action returns in its response. */
export type DownloadFile = { name: string; type: string; content: string }

function saveBlob(blob: Blob, name: string) {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(blob)
  link.download = name
  document.body.appendChild(link)
  link.click()
  link.remove()
  // Some browsers read the file after the click returns.
  setTimeout(() => URL.revokeObjectURL(link.href), 60_000)
}

export function saveFile(file: DownloadFile) {
  const bytes = Uint8Array.from(atob(file.content), character => character.charCodeAt(0))
  saveBlob(new Blob([bytes], { type: file.type }), file.name)
}

function nameFrom(header: string | null): string | null {
  const encoded = header?.match(/filename\*=UTF-8''([^;]+)/i)?.[1]
  if (encoded) return decodeURIComponent(encoded)
  return header?.match(/filename="?([^";]+)"?/i)?.[1] || null
}

/** Fetch a file and save it. A refusal is thrown with the server's own message. */
export async function downloadFrom(url: string) {
  const response = await fetch(url, { credentials: 'same-origin' })
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    throw new HttpError(response.status, data?.error || 'The download failed', data)
  }
  saveBlob(await response.blob(), nameFrom(response.headers.get('Content-Disposition')) || 'download')
}

/** Read a chosen file for a form's `file` field. */
export function readFile(file: File): Promise<{ name: string; size: number; content: string }> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(new Error('The file could not be read'))
    reader.onload = () =>
      resolve({ name: file.name, size: file.size, content: String(reader.result).split(',', 2)[1] || '' })
    reader.readAsDataURL(file)
  })
}
