import React, { useEffect, useRef, useState } from 'react'
import { KeyRound, LogOut, PenTool, Settings, UserRound, Info } from 'lucide-react'
import { usePageGuidancePreferences } from '../providers/PageGuidancePreferences'
import type { CurrentUser } from '../lib/api'
import { canUseDesignMode } from '../lib/designMode'

type AccountMenuProps = {
  user: CurrentUser
  onChangePassword: () => void
  onOpenSettings?: () => void
  designMode?: boolean
  onDesignModeChange?: (enabled: boolean) => void
}

export default function AccountMenu({
  user,
  onChangePassword,
  onOpenSettings,
  designMode = false,
  onDesignModeChange,
}: AccountMenuProps) {
  const { showDescriptions, setShowDescriptions } = usePageGuidancePreferences()
  const [open, setOpen] = useState(false)
  const menuRef = useRef<HTMLDivElement>(null)
  const canManageDesign = canUseDesignMode(user) && Boolean(onDesignModeChange)

  useEffect(() => {
    if (!open) return

    const closeOnOutsideClick = (event: MouseEvent) => {
      if (!menuRef.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', closeOnOutsideClick)
    return () => document.removeEventListener('mousedown', closeOnOutsideClick)
  }, [open])

  return (
    <div ref={menuRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen(current => !current)}
        className={
          open
            ? 'rounded-lg bg-indigo-50 p-2 text-indigo-600 transition-colors'
            : 'rounded-lg p-2 text-slate-600 transition-colors hover:bg-slate-50 hover:text-indigo-600'
        }
        aria-label="Account menu"
        aria-haspopup="menu"
        aria-expanded={open}
        title="Account"
      >
        <UserRound className="h-5 w-5" />
      </button>

      {open ? (
        <div
          role="menu"
          className="absolute right-0 top-full z-50 mt-2 w-64 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xl"
        >
          <div className="border-b border-slate-100 px-4 py-3">
            <div className="truncate text-sm font-semibold text-slate-800">{user.username || user.email}</div>
            {user.username && user.email ? <div className="truncate text-xs text-slate-500">{user.email}</div> : null}
          </div>
          <div className="p-1.5">
            {onOpenSettings ? (
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  setOpen(false)
                  onOpenSettings()
                }}
                className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm text-slate-700 hover:bg-slate-50"
              >
                <Settings className="h-4 w-4 text-slate-500" />
                User settings
              </button>
            ) : null}
            <button
              type="button"
              role="menuitemcheckbox"
              aria-checked={showDescriptions}
              onClick={() => setShowDescriptions(!showDescriptions)}
              title="Remembered for your account in this browser"
              className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm text-slate-700 hover:bg-slate-50"
            >
              <Info className="h-4 w-4 text-slate-500" />
              <span className="flex-1">Show page descriptions</span>
              <span className="text-xs text-slate-500">{showDescriptions ? 'On' : 'Off'}</span>
            </button>
            {canManageDesign ? (
              <button
                type="button"
                role="menuitemcheckbox"
                aria-checked={designMode}
                onClick={() => {
                  setOpen(false)
                  onDesignModeChange?.(!designMode)
                }}
                className={
                  designMode
                    ? 'flex w-full items-center gap-3 rounded-lg bg-violet-50 px-3 py-2 text-left text-sm text-violet-800 hover:bg-violet-100'
                    : 'flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm text-slate-700 hover:bg-slate-50'
                }
              >
                <PenTool className={designMode ? 'h-4 w-4 text-violet-600' : 'h-4 w-4 text-slate-500'} />
                <span>{designMode ? 'Exit Design mode' : 'Enter Design mode'}</span>
              </button>
            ) : null}
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                setOpen(false)
                onChangePassword()
              }}
              className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm text-slate-700 hover:bg-slate-50"
            >
              <KeyRound className="h-4 w-4 text-slate-500" />
              Change password
            </button>
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                window.location.href = '/logout'
              }}
              className="flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm text-slate-700 hover:bg-slate-50"
            >
              <LogOut className="h-4 w-4 text-slate-500" />
              Log out
            </button>
          </div>
        </div>
      ) : null}
    </div>
  )
}
