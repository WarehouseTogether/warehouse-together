import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useDialogPortalTarget } from './DialogOverlay'
import { fetchLookup, type AutocompleteItem } from '../../lib/api'

type Props = {
  id: string
  name: string
  label: string
  value: any
  initialOptions?: Array<{ value: string; label: string }>
  initialDisplay?: string
  lookupSource: string
  lookupParams?: Record<string, string | number | boolean>
  showId?: boolean
  required?: boolean
  readOnly?: boolean
  placeholder?: string
  className: string
  menuClassName: string
  messageClassName: string
  errorId?: string
  onChange: (value: any) => void
  /** Text typed but not matched to a record, or '' once there is a choice or the box is empty. */
  onUnmatched?: (text: string) => void
  /** True while typed text is still being looked up, so a form can wait before saving. */
  onSearching?: (searching: boolean) => void
}

const SEARCH_LIMIT = 8
const empty = (value: any) => value === undefined || value === null || value === ''

/** Search is bounded per request, never to the first page of the underlying records. */
export function FormAutocomplete(props: Props) {
  const { id, name, label, value, initialDisplay, readOnly, required, onChange } = props
  const [query, setQuery] = useState(initialDisplay || (empty(value) ? '' : String(value)))
  const [items, setItems] = useState<AutocompleteItem[]>([])
  const [open, setOpen] = useState(false)
  const [highlight, setHighlight] = useState(-1)
  const [status, setStatus] = useState<'idle' | 'loading' | 'ready' | 'error'>('idle')
  const inputRef = useRef<HTMLInputElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const portalTarget = useDialogPortalTarget()
  const inDialog = portalTarget !== document.body
  const [menuPosition, setMenuPosition] = useState<React.CSSProperties>({})
  const requestId = useRef(0)
  const timer = useRef<ReturnType<typeof setTimeout>>()
  const currentValue = useRef(value)
  const lastInitialDisplay = useRef(initialDisplay)
  const onChangeRef = useRef(onChange)
  onChangeRef.current = onChange
  const onUnmatchedRef = useRef(props.onUnmatched)
  onUnmatchedRef.current = props.onUnmatched
  const unmatched = (text: string) => onUnmatchedRef.current?.(text.trim())
  // Left before the matches arrived: the only match is taken when they do.
  const leftWhileSearching = useRef(false)
  // The line under the box stays until the mouse button is released: if it went
  // on blur, the page would move and the button being clicked would miss it.
  const mouseIsDown = useRef(false)
  const [keptMessage, setKeptMessage] = useState('')
  const sourceKey = JSON.stringify([props.lookupSource, props.lookupParams])
  const previousSource = useRef(sourceKey)
  const display = (item: AutocompleteItem) => (props.showId ? `${item.id} - ${item.name}` : item.name)
  const lookup = (term: string, limit: number) => fetchLookup(props.lookupSource, term, limit, props.lookupParams)

  const invalidate = () => {
    requestId.current += 1
    clearTimeout(timer.current)
    return requestId.current
  }
  /** The record whose code or name was typed in full, or the only one that matches. */
  const theMatch = (typed: string, found: AutocompleteItem[]) => {
    const text = typed.trim().toLowerCase()
    if (!text) return undefined
    const exact = found.filter(item =>
      [String(item.id), item.name, display(item)].some(words => words.toLowerCase() === text)
    )
    return exact.length === 1 ? exact[0] : found.length === 1 ? found[0] : undefined
  }
  const select = (item: AutocompleteItem) => {
    invalidate()
    leftWhileSearching.current = false
    currentValue.current = item.id
    onChangeRef.current(item.id)
    unmatched('')
    setQuery(display(item))
    setOpen(false)
    setHighlight(-1)
    setStatus('idle')
  }
  const search = (term: string, delay = 200) => {
    const request = invalidate()
    setItems([])
    setHighlight(-1)
    setOpen(true)
    setStatus('loading')
    if (!term && props.initialOptions) {
      setItems(props.initialOptions.map(option => ({ id: option.value, name: option.label })))
      setStatus('ready')
      return
    }
    timer.current = setTimeout(async () => {
      try {
        const results = await lookup(term, SEARCH_LIMIT)
        if (request !== requestId.current) return
        if (leftWhileSearching.current) {
          leftWhileSearching.current = false
          const choice = theMatch(term, results)
          if (choice) return select(choice)
          setOpen(false)
          setStatus('idle')
          return
        }
        setItems(results)
        setStatus('ready')
      } catch {
        if (request !== requestId.current) return
        setStatus('error')
      }
    }, delay)
  }

  useEffect(() => {
    const changedExternally = currentValue.current !== value
    const refreshedLabel = lastInitialDisplay.current !== initialDisplay && !empty(value)
    currentValue.current = value
    lastInitialDisplay.current = initialDisplay
    if (changedExternally || refreshedLabel) {
      unmatched('')
      setQuery(initialDisplay || (empty(value) ? '' : String(value)))
    }
  }, [value, initialDisplay])

  useEffect(() => {
    const request = invalidate()
    setItems([])
    setOpen(false)
    setStatus('idle')
    const contextChanged = previousSource.current !== sourceKey
    previousSource.current = sourceKey
    if (contextChanged && !readOnly) {
      currentValue.current = ''
      onChangeRef.current('')
      unmatched('')
      setQuery('')
    }
    // Preserve the convenience of selecting the only eligible required option.
    // Once someone starts typing, this request is invalidated and cannot choose for them.
    if (required && !readOnly && (contextChanged || empty(currentValue.current))) {
      ;(props.initialOptions
        ? Promise.resolve(props.initialOptions.map(option => ({ id: option.value, name: option.label })))
        : lookup('', 2)
      )
        .then(results => {
          if (request !== requestId.current || !empty(currentValue.current) || results.length !== 1) return
          const only = results[0]
          currentValue.current = only.id
          onChangeRef.current(only.id)
          setQuery(display(only))
        })
        .catch(() => {
          if (request === requestId.current) setStatus('error')
        })
    }
    return () => {
      invalidate()
      unmatched('')
    }
    // Source identity, rather than callback/object identity, controls lookup lifecycle.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sourceKey, required, readOnly])

  const searching = status === 'loading' && empty(value) && !!query.trim()
  const onSearchingRef = useRef(props.onSearching)
  onSearchingRef.current = props.onSearching
  useEffect(() => {
    if (!searching) return
    onSearchingRef.current?.(true)
    return () => onSearchingRef.current?.(false)
  }, [searching])

  useEffect(() => {
    const down = () => {
      mouseIsDown.current = true
    }
    const up = () => {
      mouseIsDown.current = false
      setTimeout(() => setKeptMessage(''), 0)
    }
    document.addEventListener('mousedown', down, true)
    document.addEventListener('mouseup', up, true)
    return () => {
      document.removeEventListener('mousedown', down, true)
      document.removeEventListener('mouseup', up, true)
    }
  }, [])

  const visible = open && !readOnly && status === 'ready' && items.length > 0
  useLayoutEffect(() => {
    if (!visible || !inDialog) return
    let frame: number
    const updatePosition = () => {
      const input = inputRef.current
      if (!input) return
      const rect = input.getBoundingClientRect()
      const below = Math.max(0, window.innerHeight - rect.bottom - 12)
      const above = Math.max(0, rect.top - 12)
      const upwards = below < Math.min(224, items.length * 32 + 2) && above > below
      const width = Math.min(rect.width, window.innerWidth - 16)
      const next: React.CSSProperties = {
        position: 'fixed',
        top: upwards ? rect.top - 4 : rect.bottom + 4,
        left: Math.max(8, Math.min(rect.left, window.innerWidth - width - 8)),
        width,
        maxWidth: 'none',
        maxHeight: Math.min(224, upwards ? above : below),
        marginTop: 0,
        transform: upwards ? 'translateY(-100%)' : 'none',
        zIndex: 50,
      }
      setMenuPosition(previous => (JSON.stringify(previous) === JSON.stringify(next) ? previous : next))
      // Follow scrolling and the dialog's opening/closing animation as well as resizing.
      frame = window.requestAnimationFrame(updatePosition)
    }
    updatePosition()
    return () => window.cancelAnimationFrame(frame)
  }, [visible, inDialog, items.length])

  useEffect(() => {
    if (visible && highlight >= 0) {
      menuRef.current?.children[highlight]?.scrollIntoView?.({ block: 'nearest' })
    }
  }, [visible, highlight])

  const message = readOnly
    ? ''
    : status === 'loading'
      ? 'Searching…'
      : status === 'error'
        ? 'Unable to load matches. Try again.'
        : open && status === 'ready' && !items.length
          ? query.trim()
            ? 'No matches found.'
            : 'Type to search for a matching record.'
          : visible && items.length === SEARCH_LIMIT
            ? `Showing the first ${SEARCH_LIMIT} matches. Keep typing to narrow your search.`
            : ''
  const messageId = `${id}-lookup-status`
  const listId = `${id}-options`
  const menu = (
    <div
      ref={menuRef}
      style={inDialog ? menuPosition : undefined}
      id={listId}
      className={props.menuClassName}
      role="listbox"
      aria-label={`${label} options`}
    >
      {items.map((item, index) => (
        <div
          key={String(item.id)}
          id={`${listId}-${index}`}
          role="option"
          aria-selected={index === highlight}
          className={`cursor-pointer px-2.5 py-1.5 text-sm ${index === highlight ? 'bg-indigo-50' : 'hover:bg-slate-50'}`}
          onMouseDown={event => {
            event.preventDefault()
            select(item)
          }}
        >
          {display(item)}
        </div>
      ))}
    </div>
  )
  return (
    <>
      <input
        ref={inputRef}
        id={id}
        name={name}
        className={props.className}
        value={query}
        onFocus={() => {
          leftWhileSearching.current = false
          if (!readOnly) search(empty(currentValue.current) ? query : '', 0)
        }}
        onChange={event => {
          const next = event.target.value
          currentValue.current = ''
          onChangeRef.current('')
          unmatched(next)
          setQuery(next)
          search(next)
        }}
        onBlur={() => {
          if (mouseIsDown.current) setKeptMessage(message)
          // Leaving the box takes the only match, as Enter does.
          if (!readOnly && empty(currentValue.current) && query.trim()) {
            if (status === 'loading') {
              leftWhileSearching.current = true
              return
            }
            const choice = status === 'ready' ? theMatch(query, items) : undefined
            if (choice) return select(choice)
          }
          invalidate()
          setOpen(false)
          setHighlight(-1)
          setStatus(previous => (previous === 'loading' ? 'idle' : previous))
        }}
        placeholder={props.placeholder || (props.initialOptions ? 'Select or type to search…' : 'Type to search…')}
        readOnly={!!readOnly}
        role="combobox"
        aria-autocomplete="list"
        aria-required={required || undefined}
        aria-expanded={visible}
        aria-controls={visible ? listId : undefined}
        aria-activedescendant={visible && highlight >= 0 ? `${listId}-${highlight}` : undefined}
        aria-busy={status === 'loading' || undefined}
        aria-invalid={!!props.errorId || undefined}
        aria-describedby={[props.errorId, message ? messageId : undefined].filter(Boolean).join(' ') || undefined}
        onKeyDown={event => {
          if (readOnly) return
          if (event.key === 'Escape' && (open || status === 'loading')) {
            event.preventDefault()
            event.stopPropagation()
            invalidate()
            setOpen(false)
            setStatus('idle')
            return
          }
          if (!visible) return
          if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault()
            setHighlight(previous =>
              event.key === 'ArrowDown' ? Math.min(previous + 1, items.length - 1) : Math.max(previous - 1, 0)
            )
          } else if (event.key === 'Enter') {
            const onlyMatch = query.trim() && empty(currentValue.current) && items.length === 1 ? 0 : -1
            const choice = items[highlight >= 0 ? highlight : onlyMatch]
            if (!choice) return
            event.preventDefault()
            select(choice)
          }
        }}
      />
      {visible && (inDialog ? createPortal(menu, portalTarget) : menu)}
      {(message || keptMessage) && (
        <div id={messageId} className={props.messageClassName} role={status === 'error' ? 'alert' : 'status'}>
          {message || keptMessage}
          {status === 'error' && (
            <button
              type="button"
              className="ml-2 underline"
              onMouseDown={event => event.preventDefault()}
              onClick={() => search(empty(currentValue.current) ? query : '', 0)}
            >
              Retry search
            </button>
          )}
        </div>
      )}
    </>
  )
}
