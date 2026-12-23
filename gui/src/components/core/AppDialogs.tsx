import React, { useEffect, useId, useState, useSyncExternalStore } from 'react'
import { dialogStore, type DialogRequest } from '../../lib/dialogs'
import { Modal } from './Modal'

function AppDialog({ request }: { request: DialogRequest }) {
  const [value, setValue] = useState(request.defaultValue)
  const inputId = useId()
  const isPrompt = request.kind === 'prompt'
  const isAlert = request.kind === 'alert'
  const acknowledge = isAlert ? request.acknowledge : undefined
  const [acknowledged, setAcknowledged] = useState(!acknowledge)
  const cancel = () => {
    if (acknowledged) dialogStore.finish(request, null)
  }
  const accept = () => dialogStore.finish(request, isPrompt ? value : true)
  const [copied, setCopied] = useState<boolean | null>(null)
  const copyText = isAlert ? request.copyText : undefined
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(copyText || '')
      setCopied(true)
    } catch {
      setCopied(false)
    }
  }
  return (
    <Modal
      isOpen
      title={request.title || (isPrompt ? 'Enter a value' : isAlert ? 'Notice' : 'Confirm action')}
      onClose={cancel}
      maxWidth="max-w-lg"
      footer={
        <>
          {copyText !== undefined && (
            <button
              type="button"
              className="px-4 py-2 text-sm border rounded-lg hover:bg-slate-100"
              onClick={copy}
              aria-live="polite"
            >
              {copied === true ? 'Copied' : copied === false ? 'Copy failed' : 'Copy'}
            </button>
          )}
          {!isAlert && (
            <button
              type="button"
              className="px-4 py-2 text-sm border rounded-lg hover:bg-slate-100"
              onClick={() => dialogStore.finish(request, request.kind === 'choice' ? false : null)}
            >
              {request.cancelLabel || 'Cancel'}
            </button>
          )}
          <button
            type="button"
            className="px-4 py-2 text-sm rounded-lg bg-indigo-600 text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50"
            disabled={!acknowledged}
            onClick={accept}
          >
            {request.confirmLabel || (isAlert ? 'OK' : isPrompt ? 'Save' : 'Confirm')}
          </button>
        </>
      }
    >
      {isPrompt ? (
        <form
          onSubmit={event => {
            event.preventDefault()
            accept()
          }}
        >
          <label htmlFor={inputId} className="block text-sm text-slate-700 whitespace-pre-wrap mb-3">
            {request.message}
          </label>
          <input
            id={inputId}
            className="w-full border rounded-lg px-3 py-2 text-sm"
            value={value}
            onChange={event => setValue(event.target.value)}
          />
        </form>
      ) : (
        <>
          <p className="text-sm text-slate-700 whitespace-pre-wrap break-words">{request.message}</p>
          {acknowledge && (
            <label className="mt-4 flex items-center gap-2 text-sm text-slate-700">
              <input
                type="checkbox"
                className="h-4 w-4"
                checked={acknowledged}
                onChange={event => setAcknowledged(event.target.checked)}
              />
              {acknowledge}
            </label>
          )}
        </>
      )}
    </Modal>
  )
}

/** One host for confirmations, messages and text entry, including nested page overlays. */
export function AppDialogs() {
  const request = useSyncExternalStore(dialogStore.subscribe, dialogStore.getSnapshot)
  useEffect(() => {
    const cancel = () => dialogStore.cancel()
    window.addEventListener('hashchange', cancel)
    window.addEventListener('popstate', cancel)
    return () => {
      window.removeEventListener('hashchange', cancel)
      window.removeEventListener('popstate', cancel)
      cancel()
    }
  }, [])
  return request ? <AppDialog key={request.message + request.kind} request={request} /> : null
}
