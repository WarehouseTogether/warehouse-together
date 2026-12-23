import React from 'react'
import { Undo2, Save, RotateCcw } from 'lucide-react'
import { getPageConfig, savePageConfig, type PageConfig } from '../lib/api'
import { confirmDialog } from '../lib/dialogs'
import { usePageSystem } from '../providers/PageSystemContext'

export type LayoutEditing = {
  paused?: boolean
  onDraft: (draft: PageConfig | null) => void
  onSaved: (config: PageConfig) => void
}

type Props = {
  draft: PageConfig
  editing: LayoutEditing
  saving: boolean
  setSaving: (value: boolean) => void
  hidden: boolean
  undo: () => void
  discard: () => void
}
export function LayoutActions({ draft, editing, saving, setSaving, hidden, undo, discard }: Props) {
  const { showFlash } = usePageSystem()
  async function save() {
    if (
      !(await confirmDialog('This will publish the new layout for everyone who uses this page.', {
        title: 'Save layout?',
        confirmLabel: 'Save layout',
      }))
    )
      return
    setSaving(true)
    try {
      const live = await getPageConfig(draft.page.name)
      if (live.version.id !== draft.version.id)
        throw new Error('This page has changed. Reload it before rearranging the layout.')
      const result = await savePageConfig(draft.page.name, draft.config)
      editing.onDraft(null)
      editing.onSaved({ ...draft, version: result.version })
      showFlash('Layout saved')
    } catch (error) {
      showFlash(error instanceof Error ? error.message : 'Could not save the layout.', 'error')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div
      role="group"
      aria-label="Layout changes"
      className={`sticky bottom-3 shrink-0 z-20 mx-auto flex w-fit max-w-full flex-wrap items-center justify-center gap-1 rounded-xl border border-slate-200 bg-white p-1.5 text-xs font-medium text-slate-600 shadow-md ${hidden ? 'invisible' : ''}`}
    >
      <span className="sr-only" role="status">
        Unsaved layout
      </span>
      <button
        type="button"
        disabled={saving}
        onClick={undo}
        className="inline-flex items-center gap-1 rounded-lg px-2 py-1.5 hover:bg-slate-100 disabled:opacity-40"
      >
        <Undo2 size={14} /> Undo
      </button>
      <button
        type="button"
        disabled={saving}
        onClick={discard}
        className="inline-flex items-center gap-1 rounded-lg px-2 py-1.5 hover:bg-slate-100 disabled:opacity-40"
      >
        <RotateCcw size={14} /> Discard
      </button>
      <button
        type="button"
        disabled={saving}
        onClick={save}
        className="inline-flex items-center gap-1.5 rounded-lg bg-slate-800 px-3 py-1.5 font-semibold text-white hover:bg-slate-900 disabled:opacity-40"
      >
        <Save size={14} /> {saving ? 'Saving…' : 'Save layout'}
      </button>
    </div>
  )
}
