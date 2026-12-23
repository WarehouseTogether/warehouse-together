import { roleDisplayName } from '../../../lib/roles'
import React, { useEffect, useRef, useState } from 'react'
import type { RoleSummary } from '../../../lib/api'

type PermissionsTabProps = {
  pageId: number
  loadAllRoles: () => Promise<RoleSummary[]>
  loadAssignedRoleIds: () => Promise<number[]>
  onSave: (roleIds: number[]) => Promise<void>
}

export default function PermissionsTab({ pageId, loadAllRoles, loadAssignedRoleIds, onSave }: PermissionsTabProps) {
  const [allRoles, setAllRoles] = useState<RoleSummary[]>([])
  const [available, setAvailable] = useState<RoleSummary[]>([])
  const [assigned, setAssigned] = useState<RoleSummary[]>([])
  const [leftSel, setLeftSel] = useState<number[]>([])
  const [rightSel, setRightSel] = useState<number[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const [initialized, setInitialized] = useState(false)
  const saveTimer = useRef<number | null>(null)

  // Load roles and current assignments
  useEffect(() => {
    let mounted = true
    const run = async () => {
      try {
        setError(null)
        const [roles, assignedIds] = await Promise.all([loadAllRoles(), loadAssignedRoleIds()])
        if (!mounted) return
        setAllRoles(roles)
        const assignedSet = new Set(assignedIds)
        const assignedRoles = roles.filter(r => assignedSet.has(r.id))
        const availableRoles = roles.filter(r => !assignedSet.has(r.id))
        setAssigned(assignedRoles)
        setAvailable(availableRoles)
        setLeftSel([])
        setRightSel([])
        setInitialized(true)
      } catch (e: any) {
        if (!mounted) return
        setError(e?.message || 'Failed to load permissions')
      }
    }
    run()
    return () => {
      mounted = false
    }
  }, [pageId])

  const moveRight = () => {
    if (leftSel.length === 0) return
    const sel = new Set(leftSel)
    const toAssign = available.filter(r => sel.has(r.id))
    const remain = available.filter(r => !sel.has(r.id))
    setAssigned(prev => [...prev, ...toAssign].sort((a, b) => a.name.localeCompare(b.name)))
    setAvailable(remain)
    setLeftSel([])
  }
  const moveLeft = () => {
    if (rightSel.length === 0) return
    const sel = new Set(rightSel)
    const toAvail = assigned.filter(r => sel.has(r.id))
    const remain = assigned.filter(r => !sel.has(r.id))
    setAvailable(prev => [...prev, ...toAvail].sort((a, b) => a.name.localeCompare(b.name)))
    setAssigned(remain)
    setRightSel([])
  }

  // Auto-save with debounce whenever assignments change (after initial load)
  useEffect(() => {
    if (!initialized) return
    if (saveTimer.current) {
      window.clearTimeout(saveTimer.current)
    }
    const timer = window.setTimeout(async () => {
      try {
        setBusy(true)
        setError(null)
        await onSave(assigned.map(r => r.id))
      } catch (e: any) {
        setError(e?.message || 'Failed to save')
      } finally {
        setBusy(false)
      }
    }, 300)
    saveTimer.current = timer as unknown as number
    return () => {
      if (saveTimer.current) window.clearTimeout(saveTimer.current)
    }
  }, [assigned, initialized, onSave])

  return (
    <div className="grid grid-cols-1 md:grid-cols-[1fr_120px_1fr] gap-3">
      <div>
        <div className="text-sm text-slate-700 mb-2">Available groups</div>
        <div className="border rounded-xl overflow-hidden">
          <ul className="max-h-72 overflow-auto">
            {available.map(r => (
              <li
                key={r.id}
                className={`px-3 py-2 text-sm cursor-pointer ${leftSel.includes(r.id) ? 'bg-indigo-50' : ''}`}
                onClick={() =>
                  setLeftSel(prev => (prev.includes(r.id) ? prev.filter(id => id !== r.id) : [...prev, r.id]))
                }
              >
                <span className="font-medium">{roleDisplayName(r.name)}</span>
                {r.description ? <span className="text-slate-500 ml-2">{r.description}</span> : null}
              </li>
            ))}
            {available.length === 0 && <li className="px-3 py-2 text-sm text-slate-500">No roles</li>}
          </ul>
        </div>
      </div>

      <div className="flex flex-col items-center justify-center gap-2">
        <button className="border rounded px-3 py-1.5 text-sm" onClick={moveRight} disabled={leftSel.length === 0}>
          →
        </button>
        <button className="border rounded px-3 py-1.5 text-sm" onClick={moveLeft} disabled={rightSel.length === 0}>
          ←
        </button>
      </div>

      <div>
        <div className="text-sm text-slate-700 mb-2">Assigned groups</div>
        <div className="border rounded-xl overflow-hidden">
          <ul className="max-h-72 overflow-auto">
            {assigned.map(r => (
              <li
                key={r.id}
                className={`px-3 py-2 text-sm cursor-pointer ${rightSel.includes(r.id) ? 'bg-indigo-50' : ''}`}
                onClick={() =>
                  setRightSel(prev => (prev.includes(r.id) ? prev.filter(id => id !== r.id) : [...prev, r.id]))
                }
              >
                <span className="font-medium">{roleDisplayName(r.name)}</span>
                {r.description ? <span className="text-slate-500 ml-2">{r.description}</span> : null}
              </li>
            ))}
            {assigned.length === 0 && <li className="px-3 py-2 text-sm text-slate-500">No roles</li>}
          </ul>
        </div>
      </div>

      <div className="md:col-span-3 flex items-center gap-2 mt-2">
        {busy && <span className="text-sm text-slate-500">Saving…</span>}
        {error && <span className="text-sm text-red-600">{error}</span>}
      </div>
    </div>
  )
}
