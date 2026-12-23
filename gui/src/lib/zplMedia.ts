import type { LabelMedia } from '../modules/editor/labelLayout'

export type ZplMedia = LabelMedia & { width_mm: number; height_mm: number; dpmm: number }

const positive = (value: unknown): number | undefined => {
  const number = Number(value)
  return Number.isFinite(number) && number > 0 ? number : undefined
}

/**
 * Label size for a ZPL preview. `media` (an object or its JSON) wins; missing
 * values come from the ZPL's own ^PW/^LL, then a 100 x 150 mm label at 203 dpi.
 */
export function zplMedia(zpl: string, media?: unknown): ZplMedia {
  let known: Record<string, unknown> = {}
  try {
    const parsed = typeof media === 'string' ? JSON.parse(media || '{}') : media
    if (parsed && typeof parsed === 'object') known = parsed as Record<string, unknown>
  } catch {
    // Unreadable media: size the label from the ZPL instead.
  }
  const dpi = positive(known.dpi)
  const dpmm = positive(known.dpmm) || (dpi ? Math.max(1, Math.round(dpi / 25.4)) : 8)
  const width = positive(zpl.match(/\^PW(\d+)/i)?.[1])
  const height = positive(zpl.match(/\^LL(\d+)/i)?.[1])
  const sized = width && height ? { width: width / dpmm, height: height / dpmm } : undefined
  const rotated = /\^A0B[,^]|\^BCB[,^]|\^BQB[,^]|\^FWB/i.test(zpl)
  const orientation = known.orientation === 'landscape' || known.orientation === 'portrait' ? known.orientation : null
  return {
    width_mm: positive(known.width_mm) || sized?.width || 100,
    height_mm: positive(known.height_mm) || sized?.height || 150,
    dpmm,
    orientation: orientation || (rotated ? 'landscape' : 'portrait'),
  }
}
