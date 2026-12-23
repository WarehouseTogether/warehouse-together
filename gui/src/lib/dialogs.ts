export type DialogOptions = {
  title?: string
  confirmLabel?: string
  cancelLabel?: string
  /** Alerts only: show a Copy button that copies this text (e.g. a key shown once). */
  copyText?: string
  /** Alerts only: text of a tick box that must be ticked before the dialog can close. */
  acknowledge?: string
}

export type DialogRequest = DialogOptions & {
  kind: 'confirm' | 'alert' | 'prompt' | 'choice'
  message: string
  defaultValue: string
  resolve: (value: string | boolean | null) => void
}

let current: DialogRequest | null = null
const notices: DialogRequest[] = []
const listeners = new Set<() => void>()
const emit = () => listeners.forEach(listener => listener())

export const dialogStore = {
  subscribe(listener: () => void) {
    listeners.add(listener)
    return () => {
      listeners.delete(listener)
    }
  },
  getSnapshot: () => current,
  finish(request: DialogRequest, value: string | boolean | null) {
    if (current !== request) return
    current = notices.shift() || null
    emit()
    request.resolve(value)
  },
  cancel() {
    const pending = current ? [current, ...notices] : [...notices]
    current = null
    notices.length = 0
    emit()
    pending.forEach(request => request.resolve(null))
  },
}

function requestDialog(kind: DialogRequest['kind'], message: string, options: DialogOptions, defaultValue = '') {
  // A double click must not queue a second destructive action behind the first.
  if (current && kind !== 'alert') return Promise.resolve(null)
  return new Promise<string | boolean | null>(resolve => {
    const request = { ...options, kind, message, defaultValue, resolve }
    // Background failures must still be shown after the current decision.
    if (current) {
      notices.push(request)
      return
    }
    current = request
    emit()
  })
}

export async function confirmDialog(message: string, options: DialogOptions = {}): Promise<boolean> {
  return (await requestDialog('confirm', message, options)) === true
}

export function confirmDiscardLayout() {
  return confirmDialog('Your layout changes have not been saved.', {
    title: 'Discard layout changes?',
    confirmLabel: 'Discard changes',
    cancelLabel: 'Keep editing',
  })
}

/** Explicit yes/no choices; closing the dialog cancels the entire operation. */
export async function choiceDialog(message: string, options: DialogOptions): Promise<boolean | null> {
  const value = await requestDialog('choice', message, options)
  return typeof value === 'boolean' ? value : null
}

export async function alertDialog(message: string, options: DialogOptions = {}): Promise<void> {
  await requestDialog('alert', message, options)
}

export async function promptDialog(
  message: string,
  defaultValue = '',
  options: DialogOptions = {}
): Promise<string | null> {
  const value = await requestDialog('prompt', message, options, defaultValue)
  return typeof value === 'string' ? value : null
}
