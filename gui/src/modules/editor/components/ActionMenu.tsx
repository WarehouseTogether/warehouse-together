import React from 'react'
import * as ReactDOM from 'react-dom'
import { MoreHorizontal } from 'lucide-react'
import { useDialogPortalTarget } from '../../../components/core/DialogOverlay'

export type ActionItem = {
  label: string
  onClick?: () => void
  href?: string
  target?: string
  icon?: React.ReactNode
  disabled?: boolean
  children?: ActionItem[]
}

export type ActionGroup = {
  label?: string
  items: ActionItem[]
}

type ActionMenuProps = {
  groups: ActionGroup[]
}

export default function ActionMenu({ groups }: ActionMenuProps) {
  const portalTarget = useDialogPortalTarget()
  const [open, setOpen] = React.useState(false)
  const [position, setPosition] = React.useState({ top: 8, left: 8 })
  const ref = React.useRef<HTMLDivElement | null>(null)
  const menuRef = React.useRef<HTMLDivElement | null>(null)

  const updatePosition = React.useCallback(() => {
    const trigger = ref.current?.querySelector('button')
    const menu = menuRef.current
    if (!trigger || !menu) return

    const triggerRect = trigger.getBoundingClientRect()
    const menuRect = menu.getBoundingClientRect()
    const gap = 4
    const viewportPadding = 8
    const menuWidth = menuRect.width || 200
    const menuHeight = menuRect.height
    const viewportWidth = window.innerWidth
    const viewportHeight = window.innerHeight
    const left = Math.min(
      Math.max(viewportPadding, triggerRect.right - menuWidth),
      Math.max(viewportPadding, viewportWidth - menuWidth - viewportPadding)
    )
    const roomBelow = viewportHeight - triggerRect.bottom - gap - viewportPadding
    const roomAbove = triggerRect.top - gap - viewportPadding
    const top =
      roomBelow >= menuHeight
        ? triggerRect.bottom + gap
        : roomAbove >= menuHeight
          ? triggerRect.top - gap - menuHeight
          : Math.max(viewportPadding, viewportHeight - menuHeight - viewportPadding)

    setPosition({ top, left })
  }, [])

  React.useLayoutEffect(() => {
    if (!open) return
    const frame = window.requestAnimationFrame(updatePosition)
    window.addEventListener('resize', updatePosition)
    window.addEventListener('scroll', updatePosition, true)
    return () => {
      window.cancelAnimationFrame(frame)
      window.removeEventListener('resize', updatePosition)
      window.removeEventListener('scroll', updatePosition, true)
    }
  }, [open, updatePosition])

  React.useEffect(() => {
    const onDoc = (e: MouseEvent) => {
      if (!ref.current) return
      if (e.target instanceof Node && (ref.current.contains(e.target) || menuRef.current?.contains(e.target))) return
      setOpen(false)
    }
    document.addEventListener('mousedown', onDoc)
    return () => document.removeEventListener('mousedown', onDoc)
  }, [])

  const menu = (
    <div
      ref={menuRef}
      role="menu"
      onKeyDown={event => {
        if (event.key !== 'Escape') return
        event.preventDefault()
        event.stopPropagation()
        setOpen(false)
        ref.current?.querySelector('button')?.focus()
      }}
      className="fixed z-50 min-w-[200px] max-w-[calc(100vw-16px)] overflow-y-auto rounded border bg-white shadow"
      style={{ top: position.top, left: position.left, maxHeight: 'calc(100vh - 16px)' }}
    >
      {groups.map((group, gi) => (
        <div key={gi}>
          {group.label && <div className="border-b px-3 py-1.5 text-[11px] text-slate-500">{group.label}</div>}
          {group.items.map((it, ii) =>
            it.href ? (
              <a
                key={ii}
                className={`flex items-center gap-2 px-3 py-2 text-sm hover:bg-slate-50 ${it.disabled ? 'pointer-events-none opacity-50' : ''}`}
                href={it.href}
                target={it.target}
                rel={it.target === '_blank' ? 'noreferrer' : undefined}
                onClick={() => setOpen(false)}
              >
                {it.icon && <span>{it.icon}</span>}
                <span>{it.label}</span>
              </a>
            ) : it.children && it.children.length > 0 ? (
              <details
                key={ii}
                onToggle={updatePosition}
                className={`${it.disabled ? 'pointer-events-none opacity-50' : ''}`}
              >
                <summary className="flex cursor-pointer list-none items-center justify-between gap-2 px-3 py-2 text-sm hover:bg-slate-50">
                  <div className="flex items-center gap-2">
                    {it.icon && <span>{it.icon}</span>}
                    <span>{it.label}</span>
                  </div>
                  <span className="text-slate-400">⌄</span>
                </summary>
                <div className="border-t bg-slate-50 pl-3">
                  {it.children.map((sub, si) =>
                    sub.href ? (
                      <a
                        key={si}
                        className={`flex items-center gap-2 px-3 py-2 text-sm hover:bg-slate-50 ${sub.disabled ? 'pointer-events-none opacity-50' : ''}`}
                        href={sub.href}
                        target={sub.target}
                        rel={sub.target === '_blank' ? 'noreferrer' : undefined}
                        onClick={() => setOpen(false)}
                      >
                        {sub.icon && <span>{sub.icon}</span>}
                        <span>{sub.label}</span>
                      </a>
                    ) : (
                      <button
                        key={si}
                        disabled={sub.disabled}
                        className={`flex w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-slate-50 ${sub.disabled ? 'pointer-events-none opacity-50' : ''}`}
                        onClick={() => {
                          setOpen(false)
                          sub.onClick?.()
                        }}
                      >
                        {sub.icon && <span>{sub.icon}</span>}
                        <span>{sub.label}</span>
                      </button>
                    )
                  )}
                </div>
              </details>
            ) : (
              <button
                key={ii}
                className={`flex w-full items-center gap-2 px-3 py-2 text-left text-sm hover:bg-slate-50 ${it.disabled ? 'pointer-events-none opacity-50' : ''}`}
                onClick={() => {
                  setOpen(false)
                  it.onClick?.()
                }}
              >
                {it.icon && <span>{it.icon}</span>}
                <span>{it.label}</span>
              </button>
            )
          )}
          {gi < groups.length - 1 && <div className="my-1 border-t" />}
        </div>
      ))}
    </div>
  )

  return (
    <div ref={ref}>
      <button
        type="button"
        className="inline-flex h-8 w-8 items-center justify-center rounded border text-slate-600 hover:bg-slate-50"
        onClick={() => setOpen(o => !o)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label="Actions"
        title="Actions"
      >
        <MoreHorizontal className="h-4 w-4" aria-hidden="true" />
      </button>
      {open && ReactDOM.createPortal(menu, portalTarget)}
    </div>
  )
}
