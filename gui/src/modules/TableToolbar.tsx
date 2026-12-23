import React, { useId, useLayoutEffect, useRef, useState } from 'react'
import { ChevronDown } from 'lucide-react'
import { toolbarButtonClass } from '../components/core/ToolbarControls'

export type TableToolbarAction = {
  key: string
  label: string
  title: string
  disabled: boolean
  style: React.CSSProperties
  onClick: () => void
}

const buttonClass = toolbarButtonClass

export default function TableToolbar({
  children,
  inline = false,
  actions,
}: {
  children: React.ReactNode
  /** Keep search, filters and views side by side. */
  inline?: boolean
  actions: TableToolbarAction[]
}) {
  const [collapsed, setCollapsed] = useState(false)
  const [open, setOpen] = useState(false)
  const toolbarRef = useRef<HTMLDivElement>(null)
  const controlsRef = useRef<HTMLDivElement>(null)
  const actionsRef = useRef<HTMLDivElement>(null)
  const dropdownRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const menuRef = useRef<HTMLDivElement>(null)
  const menuId = useId()

  useLayoutEffect(() => {
    const toolbar = toolbarRef.current
    const controls = controlsRef.current
    const buttons = actionsRef.current
    if (!toolbar || !controls || !buttons) return
    const measure = () => {
      const controlsWidth = controls.getBoundingClientRect().width
      const requiredWidth = controlsWidth + buttons.getBoundingClientRect().width + (controlsWidth ? 12 : 0)
      setCollapsed(requiredWidth > toolbar.clientWidth)
    }
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(measure)
    observer.observe(toolbar)
    observer.observe(controls)
    observer.observe(buttons)
    return () => observer.disconnect()
  }, [actions, children])

  useLayoutEffect(() => {
    if (!collapsed || actions.length === 0) setOpen(false)
  }, [collapsed, actions.length])

  useLayoutEffect(() => {
    if (!open) return
    menuRef.current?.querySelector<HTMLButtonElement>('button:not(:disabled)')?.focus()
    const dismiss = (event: PointerEvent) => {
      if (!dropdownRef.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('pointerdown', dismiss)
    return () => document.removeEventListener('pointerdown', dismiss)
  }, [open])

  const closeMenu = () => {
    setOpen(false)
    triggerRef.current?.focus()
  }

  return (
    <div className="shrink-0 border-b bg-slate-50/70 px-3 py-2">
      <div ref={toolbarRef} className="relative flex min-w-0 flex-wrap items-center gap-3" data-table-toolbar>
        <div
          ref={controlsRef}
          className={`max-w-full shrink-0 empty:hidden ${inline ? 'flex flex-wrap items-center gap-2' : ''}`}
        >
          {children}
        </div>
        {/* Keep the intrinsic button width measurable without overflowing the page. */}
        <div
          className={collapsed ? 'invisible absolute h-0 w-0 overflow-hidden' : 'ml-auto'}
          aria-hidden={collapsed || undefined}
        >
          <div ref={actionsRef} className="flex w-max items-center gap-2">
            {actions.map(action => (
              <button
                key={action.key}
                type="button"
                className={buttonClass}
                style={action.style}
                disabled={action.disabled}
                title={action.title}
                tabIndex={collapsed ? -1 : undefined}
                onClick={action.onClick}
              >
                {action.label}
              </button>
            ))}
          </div>
        </div>
        {collapsed && actions.length > 0 && (
          <div
            ref={dropdownRef}
            className="relative ml-auto shrink-0"
            onBlur={event => {
              if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOpen(false)
            }}
            onKeyDown={event => {
              if (event.key === 'Escape') {
                event.preventDefault()
                event.stopPropagation()
                closeMenu()
              }
            }}
          >
            <button
              ref={triggerRef}
              type="button"
              className={`${buttonClass} gap-2`}
              aria-haspopup="menu"
              aria-expanded={open}
              aria-controls={open ? menuId : undefined}
              onClick={() => setOpen(value => !value)}
              onKeyDown={event => {
                if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
                  event.preventDefault()
                  setOpen(true)
                }
              }}
            >
              Actions <ChevronDown className="h-4 w-4" aria-hidden="true" />
            </button>
            {open && (
              <div
                ref={menuRef}
                id={menuId}
                role="menu"
                aria-label="Table actions"
                className="absolute right-0 top-[calc(100%+8px)] z-30 max-h-[60vh] w-72 max-w-[calc(100vw-2rem)] space-y-1 overflow-y-auto rounded-xl border border-slate-200 bg-white p-2 shadow-lg"
                onKeyDown={event => {
                  if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return
                  event.preventDefault()
                  const items = Array.from(
                    event.currentTarget.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')
                  )
                  if (!items.length) return
                  const index = items.indexOf(document.activeElement as HTMLButtonElement)
                  const next =
                    event.key === 'Home'
                      ? 0
                      : event.key === 'End'
                        ? items.length - 1
                        : (index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length
                  items[next].focus()
                }}
              >
                {actions.map(action => (
                  <button
                    key={action.key}
                    type="button"
                    role="menuitem"
                    tabIndex={-1}
                    className="block w-full break-words rounded-lg px-3 py-2 text-left text-sm font-medium text-slate-700 transition-colors hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500"
                    style={action.style}
                    disabled={action.disabled}
                    title={action.title}
                    onClick={() => {
                      closeMenu()
                      action.onClick()
                    }}
                  >
                    {action.label}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
