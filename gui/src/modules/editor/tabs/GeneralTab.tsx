import React from 'react'
import PageDescriptionField from '../components/PageDescriptionField'

type GeneralTabProps = {
  description: string
  onChangeDescription: (value: string) => void
  title: string
  onChangeTitle: (value: string) => void
  modalMinWidth?: number | null
  onChangeModalMinWidth?: (value: number | null) => void
}

export default function GeneralTab({
  title,
  onChangeTitle,
  description,
  onChangeDescription,
  modalMinWidth,
  onChangeModalMinWidth,
}: GeneralTabProps) {
  return (
    <div className="space-y-4">
      <div>
        <label className="block text-sm text-slate-600 mb-1">Page Title</label>
        <input
          className="border rounded px-3 py-2 w-full"
          value={title}
          onChange={e => onChangeTitle(e.target.value)}
        />
      </div>
      <PageDescriptionField value={description} onChange={onChangeDescription} />
      {onChangeModalMinWidth && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-2 items-center">
          <div className="text-[11px] text-slate-500">Modal Min Width (px)</div>
          <input
            className="border rounded px-2 py-1 w-full md:col-span-2"
            type="number"
            min={320}
            placeholder="e.g. 600"
            value={typeof modalMinWidth === 'number' ? modalMinWidth : ''}
            onChange={e => {
              const raw = e.target.value
              const v = raw ? Number(raw) : null
              onChangeModalMinWidth(v)
            }}
          />
        </div>
      )}
      <div className="text-xs text-slate-500">You can deploy remotely using the controls provided in this editor.</div>
    </div>
  )
}
