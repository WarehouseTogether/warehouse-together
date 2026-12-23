import React, { createContext, useContext, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

type OpenDialog = { element: HTMLDivElement; layer: number }
const openDialogs: OpenDialog[] = []
let previousBodyOverflow = ''
const topDialog = () =>
  openDialogs.reduce<OpenDialog | undefined>(
    (top, dialog) => (!top || dialog.layer >= top.layer ? dialog : top),
    undefined
  )

const backgroundInert = new Map<HTMLElement, string | null>()
function syncBackground() {
  const top = topDialog()?.element
  if (top) {
    for (const child of Array.from(document.body.children)) {
      if (!(child instanceof HTMLElement) || ['SCRIPT', 'STYLE', 'LINK'].includes(child.tagName)) continue
      if (!backgroundInert.has(child)) backgroundInert.set(child, child.getAttribute('inert'))
      if (child !== top) child.setAttribute('inert', '')
      else child.removeAttribute('inert')
    }
  } else {
    backgroundInert.forEach((value, element) => {
      if (value === null) element.removeAttribute('inert')
      else element.setAttribute('inert', value)
    })
    backgroundInert.clear()
  }
}

const DialogContext = createContext<{ layer: number; root: React.RefObject<HTMLDivElement> } | null>(null)

/** Keep portalled menus inside their owning dialog's focus and stacking boundary. */
export function useDialogPortalTarget() {
  return useContext(DialogContext)?.root.current || document.body
}

type DialogOverlayProps = {
  children: React.ReactNode
  label: string
  onClose: () => void
  dismissible?: boolean
  placement?: 'center' | 'bottom' | 'drawer'
  zIndex?: number
  /** Dynamic pages stay mounted during loading and closing. */
  backdropVisible?: boolean
  ready?: boolean
  closing?: boolean
  initialFocusRef?: React.RefObject<HTMLElement>
}

const focusableSelector = 'button, [href], input, select, textarea, [tabindex], [contenteditable="true"]'

function focusableElements(root: HTMLElement) {
  return Array.from(root.querySelectorAll<HTMLElement>(focusableSelector)).filter(element => {
    if (
      element.tabIndex < 0 ||
      element.matches(':disabled') ||
      element.closest('[inert], [hidden], [aria-hidden="true"]')
    )
      return false
    for (let current: HTMLElement | null = element; current && current !== root; current = current.parentElement) {
      const style = getComputedStyle(current)
      if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false
    }
    return true
  })
}

/** Shared viewport, backdrop, stacking, scroll lock, keyboard and focus behaviour. */
export function DialogOverlay({
  children,
  label,
  onClose,
  dismissible = true,
  placement = 'center',
  zIndex = 50,
  backdropVisible,
  ready = true,
  closing = false,
  initialFocusRef,
}: DialogOverlayProps) {
  const parent = useContext(DialogContext)
  const root = useRef<HTMLDivElement>(null)
  const [layer] = useState(() => Math.max(zIndex, (parent?.layer || 40) + 10, (topDialog()?.layer || 40) + 10))
  const latest = useRef({ onClose, dismissible, closing })
  latest.current = { onClose, dismissible, closing }

  useLayoutEffect(() => {
    const element = root.current!
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null
    const entry = { element, layer }
    if (!openDialogs.length) {
      previousBodyOverflow = document.body.style.overflow
      document.body.style.overflow = 'hidden'
    }
    openDialogs.push(entry)
    const isTop = () => topDialog() === entry
    const focusInside = () => (focusableElements(element)[0] || element).focus({ preventScroll: true })
    const onKeyDown = (event: KeyboardEvent) => {
      if (!isTop() || event.defaultPrevented) return
      if (event.key === 'Escape') {
        event.preventDefault()
        event.stopPropagation()
        if (latest.current.dismissible && !latest.current.closing) latest.current.onClose()
      }
      if (event.key !== 'Tab') return
      const items = focusableElements(element)
      const first = items[0]
      const last = items[items.length - 1]
      if (!first) {
        event.preventDefault()
        element.focus()
      } else if (!element.contains(document.activeElement) || document.activeElement === element) {
        event.preventDefault()
        ;(event.shiftKey ? last : first).focus()
      } else if (event.shiftKey && document.activeElement === first) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault()
        first.focus()
      }
    }
    const onFocus = (event: FocusEvent) => {
      if (isTop() && !element.contains(event.target as Node)) focusInside()
    }
    document.addEventListener('keydown', onKeyDown)
    document.addEventListener('focusin', onFocus)
    if (isTop() && !element.contains(document.activeElement)) element.focus({ preventScroll: true })
    syncBackground()
    return () => {
      const wasTop = isTop()
      openDialogs.splice(openDialogs.indexOf(entry), 1)
      document.removeEventListener('keydown', onKeyDown)
      document.removeEventListener('focusin', onFocus)
      if (!openDialogs.length) document.body.style.overflow = previousBodyOverflow
      syncBackground()
      if (wasTop) {
        const target = opener?.isConnected ? opener : topDialog()?.element
        target?.focus({ preventScroll: true })
      }
    }
  }, [layer])

  useLayoutEffect(() => {
    const element = root.current!
    if (ready && !closing && topDialog()?.element === element && document.activeElement === element) {
      // Wait until the opening animation has started, so hidden loading content is skipped.
      const frame = requestAnimationFrame(() => {
        if (topDialog()?.element === element && document.activeElement === element) {
          ;(initialFocusRef?.current || focusableElements(element)[0] || element).focus({ preventScroll: true })
        }
      })
      return () => cancelAnimationFrame(frame)
    }
  }, [ready, closing, initialFocusRef])

  const dismiss = () => {
    if (topDialog()?.element === root.current && dismissible && !closing) onClose()
  }

  return createPortal(
    <DialogContext.Provider value={{ layer, root }}>
      <div
        ref={root}
        role="dialog"
        aria-modal="true"
        aria-label={label}
        aria-busy={!ready || undefined}
        tabIndex={-1}
        data-dialog-overlay=""
        className={`fixed inset-0 isolate outline-none ${placement === 'drawer' ? '' : placement === 'bottom' ? 'flex items-end justify-center md:items-center' : 'grid place-items-center p-4'}`}
        style={{ zIndex: layer }}
        onClick={event => event.stopPropagation()}
        onSubmit={event => event.stopPropagation()}
      >
        <div
          data-dialog-backdrop=""
          aria-hidden="true"
          onClick={dismiss}
          className={`absolute inset-0 bg-black/30 ${backdropVisible === undefined ? 'motion-safe:animate-modal-backdrop' : `transition-opacity duration-300 motion-reduce:transition-none ease-out ${backdropVisible ? 'opacity-100' : 'opacity-0'}`}`}
        />
        {children}
      </div>
    </DialogContext.Provider>,
    document.body
  )
}

/** Common entrance animation with caller-owned layout and content. */
export const DialogPanel = React.forwardRef<
  HTMLDivElement,
  React.HTMLAttributes<HTMLDivElement> & { animated?: boolean }
>(function DialogPanel({ className = '', animated = true, ...props }, ref) {
  return (
    <div
      ref={ref}
      {...props}
      className={`dialog-panel ${animated ? 'motion-safe:animate-modal-panel' : ''} ${className}`}
    />
  )
})
