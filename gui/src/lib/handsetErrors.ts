export type ParsedHandsetError = {
  message: string
  details?: string
}

const extractDetails = (raw: string) => {
  const marker = 'Query content:'
  if (!raw.includes(marker)) return null
  const [before] = raw.split(marker)
  let summary = before.trim()
  const errorIndex = summary.toLowerCase().lastIndexOf('error:')
  if (errorIndex !== -1) {
    summary = summary.slice(errorIndex + 'error:'.length).trim()
  }
  return {
    summary: summary || raw.trim(),
    details: raw.trim(),
  }
}

export const parseHandsetError = (rawMessage: string, rawDetails?: string): ParsedHandsetError => {
  const message = (rawMessage || '').trim()
  const details = (rawDetails || '').trim()

  if (!message && details) {
    return { message: details, details: details }
  }

  if (details && details !== message) {
    return { message, details }
  }

  if (!message) {
    return { message: 'Unknown error' }
  }

  const parsed = extractDetails(message)
  if (parsed && parsed.details !== parsed.summary) {
    return { message: parsed.summary, details: parsed.details }
  }

  return { message }
}
