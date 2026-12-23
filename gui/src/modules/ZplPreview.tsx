import React, { useEffect, useState } from 'react'
import { getZplRendererApi } from '../lib/zplRenderer'
import { getLabelCanvasDimensions, getRotatedImageStyles, type LabelMedia } from './editor/labelLayout'

type ZplPreviewProps = {
  zpl: string
  media: LabelMedia & {
    width_mm: number
    height_mm: number
    dpmm: number
    dpi?: number
  }
}

export default function ZplPreview({ zpl, media }: ZplPreviewProps): JSX.Element {
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [images, setImages] = useState<string[]>([])
  const canvas = getLabelCanvasDimensions(media)
  const imageStyles = getRotatedImageStyles(media)
  const previewMaxWidthPx = Math.min(480, Math.max(320, Math.round(canvas.width_mm * 3.25)))
  const frameWidthPx = previewMaxWidthPx + 96

  useEffect(() => {
    let cancelled = false

    const render = async () => {
      const trimmed = zpl?.trim()
      if (!trimmed) {
        setImages([])
        setError(null)
        setLoading(false)
        return
      }

      try {
        setLoading(true)
        setError(null)
        const api = await getZplRendererApi()
        const rendered = await api.zplToBase64MultipleAsync(trimmed, media.width_mm, media.height_mm, media.dpmm)
        if (cancelled) return
        setImages((rendered || []).map(image => `data:image/png;base64,${image}`))
      } catch (e: any) {
        if (cancelled) return
        setImages([])
        setError(e?.message || 'Failed to render ZPL preview')
      } finally {
        if (!cancelled) setLoading(false)
      }
    }

    render()
    return () => {
      cancelled = true
    }
  }, [media.dpmm, media.height_mm, media.width_mm, zpl])

  return (
    <div className="space-y-3">
      {loading ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-600 shadow-sm">
          Rendering label preview…
        </div>
      ) : null}

      {error ? (
        <div className="rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800">{error}</div>
      ) : null}

      {!loading && !error && images.length === 0 ? (
        <div className="rounded-2xl border border-slate-200 bg-white p-6 text-sm text-slate-500 shadow-sm">
          No preview available yet.
        </div>
      ) : null}

      {!loading && !error ? (
        <div className="space-y-4">
          {images.map((src, index) => (
            <div
              key={index}
              className="mx-auto max-w-full rounded-2xl border border-slate-200 bg-white p-4 shadow-sm"
              style={{ width: `min(calc(100vw - 2rem), ${frameWidthPx}px)` }}
            >
              <div className="overflow-auto rounded-xl bg-slate-50 p-6 md:p-8">
                <div
                  className="relative mx-auto"
                  style={{
                    width: '100%',
                    maxWidth: `${previewMaxWidthPx}px`,
                    aspectRatio: `${canvas.width_mm} / ${canvas.height_mm}`,
                  }}
                >
                  <img
                    src={src}
                    alt={`Label preview ${index + 1}`}
                    className="absolute left-0 top-0 block"
                    style={imageStyles}
                  />
                </div>
              </div>
            </div>
          ))}
          <div className="text-center text-xs text-slate-500">
            {media.width_mm}mm × {media.height_mm}mm @ {media.dpmm} dpmm
            {media.orientation === 'landscape' ? ' (landscape)' : ''}
          </div>
        </div>
      ) : null}
    </div>
  )
}
