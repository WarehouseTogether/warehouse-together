import { promptDialog, confirmDialog } from '../../../lib/dialogs'
import React, { useEffect, useState } from 'react'
import type { ChangeEntry } from '../types'
import { stringifyShort } from '../utils'
import {
  listVersions,
  setLiveVersion,
  duplicateVersion,
  renameVersion,
  deleteVersion,
  revertVersion,
  type PageVersion,
} from '../../../lib/api'

type VersionsTabProps = {
  diffEntries: ChangeEntry[]
  onCopyChangeLog: () => void
  onDeployRemotely: () => void
  pageId?: number
  pageName?: string
}

export default function VersionsTab({
  diffEntries,
  onCopyChangeLog,
  onDeployRemotely,
  pageId,
  pageName,
}: VersionsTabProps) {
  const [versions, setVersions] = useState<PageVersion[] | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    const load = async () => {
      if (!pageId) return
      setLoading(true)
      setError(null)
      try {
        const res = await listVersions(pageId)
        setVersions(res.versions)
      } catch (e: any) {
        setError(e?.message || 'Failed to load versions')
      } finally {
        setLoading(false)
      }
    }
    load()
  }, [pageId])

  return (
    <div className="space-y-4">
      <div>
        <div className="text-sm text-slate-700">Changes since opening editor</div>
        <div className="text-[11px] text-slate-500">
          Saving creates a new page version and makes it live. Use actions below to manage versions.
        </div>
        <div className="flex items-center gap-3 text-xs text-slate-600 mt-1">
          <span>Added: {diffEntries.filter(d => d.type === 'added').length}</span>
          <span>Changed: {diffEntries.filter(d => d.type === 'changed').length}</span>
          <span>Removed: {diffEntries.filter(d => d.type === 'removed').length}</span>
        </div>
        <div className="flex items-center gap-2 mt-2">
          <button className="text-sm border rounded px-3 py-1.5" onClick={onCopyChangeLog}>
            Copy Change Log
          </button>
          <button className="text-sm border rounded px-3 py-1.5" onClick={onDeployRemotely}>
            Deploy Remotely
          </button>
        </div>
      </div>

      <div>
        <div className="text-sm font-semibold text-slate-800 mb-1">Versions{pageName ? ` for ${pageName}` : ''}</div>
        {loading && <div className="text-sm text-slate-500">Loading…</div>}
        {error && <div className="text-sm text-red-600">{error}</div>}
        {versions && versions.length === 0 && <div className="text-sm text-slate-500">No versions</div>}
        {versions && versions.length > 0 && (
          <div className="space-y-1">
            {versions.map(v => (
              <div key={v.id} className="flex items-center justify-between border rounded px-2 py-1.5 text-sm">
                <div className="flex items-center gap-2">
                  <span className={v.live ? 'text-emerald-700' : 'text-slate-600'}>{v.version}</span>
                  {v.live && (
                    <span className="text-[10px] bg-emerald-50 text-emerald-700 border border-emerald-200 rounded px-1">
                      LIVE
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-1">
                  {!v.live && (
                    <button
                      className="text-xs border rounded px-2 py-0.5"
                      onClick={async () => {
                        if (!pageId) return
                        await setLiveVersion(pageId, v.id)
                        const res = await listVersions(pageId)
                        setVersions(res.versions)
                      }}
                    >
                      Set Live
                    </button>
                  )}
                  <button
                    className="text-xs border rounded px-2 py-0.5"
                    onClick={async () => {
                      if (!pageId) return
                      const nn = (await promptDialog('New version name', v.version + ' copy')) || ''
                      if (!nn) return
                      await duplicateVersion(pageId, v.id, nn)
                      const res = await listVersions(pageId)
                      setVersions(res.versions)
                    }}
                  >
                    Duplicate
                  </button>
                  <button
                    className="text-xs border rounded px-2 py-0.5"
                    onClick={async () => {
                      if (!pageId) return
                      const nn = (await promptDialog('Rename to', v.version)) || ''
                      if (!nn) return
                      await renameVersion(pageId, v.id, nn)
                      const res = await listVersions(pageId)
                      setVersions(res.versions)
                    }}
                  >
                    Rename
                  </button>
                  {!v.live && (
                    <button
                      className="text-xs border rounded px-2 py-0.5"
                      onClick={async () => {
                        if (!pageId) return
                        if (!(await confirmDialog('Delete version?'))) return
                        await deleteVersion(pageId, v.id)
                        const res = await listVersions(pageId)
                        setVersions(res.versions)
                      }}
                    >
                      Delete
                    </button>
                  )}
                  {!v.live && (
                    <button
                      className="text-xs border rounded px-2 py-0.5"
                      onClick={async () => {
                        if (!pageId) return
                        const name = await promptDialog('Name for revert version', `Revert to ${v.version}`)
                        if (name === null) return
                        await revertVersion(pageId, v.id, name || undefined)
                        const res = await listVersions(pageId)
                        setVersions(res.versions)
                      }}
                    >
                      Revert
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
