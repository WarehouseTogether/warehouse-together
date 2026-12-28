import type { PageButtonActionResponse } from './api'
import { alertDialog } from './dialogs'

/**
 * Show a page action's success message: a toast, or with
 * `on_success.message_mode: "dialog"` a dialog the user closes, with a Copy
 * button. The server has already filled placeholders such as
 * `{result.raw_key}`. The text may be a secret shown once, so it stays in
 * memory only: never in the URL, storage or the console.
 */
export async function showActionMessage(
  response: PageButtonActionResponse,
  showFlash: (message: string) => void,
  options: { fallback?: string; title?: string } = {}
): Promise<void> {
  if (response.message_mode === 'dialog' && response.message) {
    await alertDialog(response.message, {
      title: options.title || 'Done',
      confirmLabel: 'Close',
      copyText: response.copy_text ?? response.message,
      acknowledge: response.acknowledge,
    })
    return
  }
  const message = response.message || options.fallback
  if (message) showFlash(message)
}

// Mirrors render_message_template in Web/page_system/rendering/helpers/button_actions.py.
const MESSAGE_PLACEHOLDER = /\{(result|form|row|params|record)\.([^{}]+)\}/g

function messageText(value: unknown): string {
  if (value === undefined || value === null) return ''
  if (typeof value === 'boolean') return value ? 'true' : 'false'
  if (Array.isArray(value) && value.every(item => item === null || typeof item !== 'object')) {
    return value.map(messageText).join(', ')
  }
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

/**
 * Fill `{row.column}`, `{form.field}`, `{params.name}`, `{record.field}` (and `{result.key}`)
 * placeholders, as the server does for `on_success.message`. Dotted paths reach
 * into objects; a missing value renders as empty text; other braces stay.
 * Used for `confirm` and `disabled_reason` text, which is shown before the action runs.
 */
export function renderMessageTemplate(template: string, values: Record<string, unknown>): string {
  return String(template).replace(MESSAGE_PLACEHOLDER, (_, namespace: string, path: string) => {
    let current: unknown = values[namespace]
    for (const part of path.trim().split('.')) {
      if (!current || typeof current !== 'object' || Array.isArray(current)) return ''
      current = (current as Record<string, unknown>)[part]
    }
    return messageText(current)
  })
}
