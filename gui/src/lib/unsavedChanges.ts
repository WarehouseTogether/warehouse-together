import { useEffect, useRef } from 'react'
import { confirmDialog } from './dialogs'

type Unsaved = { message: string; discard: () => void }
let unsaved: Unsaved | null = null

export const hasUnsavedChanges = () => unsaved !== null

/** Ask before unsaved edits are lost. True when there are none, or the user discards them. */
export async function confirmLeave(): Promise<boolean> {
  const pending = unsaved
  if (!pending) return true
  if (!(await confirmDialog(pending.message, { confirmLabel: 'Discard changes', cancelLabel: 'Keep editing' })))
    return false
  if (unsaved === pending) unsaved = null
  pending.discard()
  return true
}

/**
 * While `message` is set, changing page (see useHashRoute), the header's
 * Refresh button and closing or reloading the browser tab all ask first.
 */
export function useUnsavedChanges(message: string | null, discard: () => void) {
  const discardRef = useRef(discard)
  discardRef.current = discard
  useEffect(() => {
    if (!message) return
    const entry = { message, discard: () => discardRef.current() }
    unsaved = entry
    const beforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', beforeUnload)
    return () => {
      if (unsaved === entry) unsaved = null
      window.removeEventListener('beforeunload', beforeUnload)
    }
  }, [message])
}
