import React from 'react'

type LabelMedia = {
  width_mm?: number
  height_mm?: number
  dpmm?: number
  orientation?: 'portrait' | 'landscape'
}

type LabelMediaTabProps = {
  media: LabelMedia
  onChangeMedia: (media: LabelMedia) => void
}

export default function LabelMediaTab({ media, onChangeMedia }: LabelMediaTabProps) {
  const nextMedia = {
    width_mm: media.width_mm ?? 100,
    height_mm: media.height_mm ?? 150,
    dpmm: media.dpmm ?? 8,
    orientation: media.orientation === 'landscape' ? ('landscape' as const) : ('portrait' as const),
  }
  const dpi = Math.round((nextMedia.dpmm || 8) * 25.4)

  const setField = (key: keyof LabelMedia, raw: string) => {
    const value = raw.trim()
    onChangeMedia({
      ...nextMedia,
      [key]: value ? Number(value) : undefined,
    })
  }

  return (
    <div className="space-y-4 max-w-2xl">
      <div>
        <div className="text-sm font-semibold text-slate-800">Label Media</div>
        <div className="text-xs text-slate-500">
          These dimensions are used for the browser preview and for media-aware ZPL template expressions.
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <label className="space-y-1">
          <div className="text-xs text-slate-600">Width (mm)</div>
          <input
            type="number"
            min="10"
            step="0.1"
            className="border rounded px-3 py-2 w-full"
            value={nextMedia.width_mm}
            onChange={e => setField('width_mm', e.target.value)}
          />
        </label>
        <label className="space-y-1">
          <div className="text-xs text-slate-600">Height (mm)</div>
          <input
            type="number"
            min="10"
            step="0.1"
            className="border rounded px-3 py-2 w-full"
            value={nextMedia.height_mm}
            onChange={e => setField('height_mm', e.target.value)}
          />
        </label>
        <label className="space-y-1">
          <div className="text-xs text-slate-600">Density (dpmm)</div>
          <input
            type="number"
            min="1"
            step="1"
            className="border rounded px-3 py-2 w-full"
            value={nextMedia.dpmm}
            onChange={e => setField('dpmm', e.target.value)}
          />
        </label>
        <label className="space-y-1">
          <div className="text-xs text-slate-600">Orientation</div>
          <select
            className="border rounded px-3 py-2 w-full"
            value={nextMedia.orientation}
            onChange={e => onChangeMedia({ ...nextMedia, orientation: e.target.value as 'portrait' | 'landscape' })}
          >
            <option value="portrait">Portrait</option>
            <option value="landscape">Landscape</option>
          </select>
        </label>
      </div>

      <div className="rounded-xl border bg-slate-50 p-3 text-sm text-slate-700">
        Approximate printer density: <span className="font-semibold">{dpi} DPI</span>
      </div>
      <div className="rounded-xl border bg-slate-50 p-3 text-sm text-slate-700">
        Physical media stays at {nextMedia.width_mm}mm × {nextMedia.height_mm}mm. Landscape rotates the label content
        and the editor canvas so it prints correctly on that stock.
      </div>
    </div>
  )
}
