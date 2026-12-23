export type LabelMedia = {
  width_mm?: number
  height_mm?: number
  dpmm?: number
  orientation?: 'portrait' | 'landscape'
}

export type LabelOrientation = 'portrait' | 'landscape'

export type LabelValueSource = 'literal' | 'expr'
export type LabelElementKind = 'text' | 'barcode' | 'qrcode' | 'box' | 'line'

type LabelElementBase = {
  id: string
  kind: LabelElementKind
  label?: string
  x_mm: number
  y_mm: number
  width_mm: number
  height_mm: number
}

export type LabelTextElement = LabelElementBase & {
  kind: 'text'
  source: LabelValueSource
  value: string
  font_size_mm?: number
}

export type LabelBarcodeElement = LabelElementBase & {
  kind: 'barcode'
  source: LabelValueSource
  value: string
  human_readable?: boolean
  module_width?: number
}

export type LabelQrCodeElement = LabelElementBase & {
  kind: 'qrcode'
  source: LabelValueSource
  value: string
  magnification?: number
}

export type LabelBoxElement = LabelElementBase & {
  kind: 'box'
  line_thickness_mm?: number
}

export type LabelLineElement = LabelElementBase & {
  kind: 'line'
  line_thickness_mm?: number
}

export type LabelLayoutElement =
  LabelTextElement | LabelBarcodeElement | LabelQrCodeElement | LabelBoxElement | LabelLineElement

export type LabelLayout = {
  version: 1
  units: 'mm'
  elements: LabelLayoutElement[]
}

const DEFAULT_MEDIA = {
  width_mm: 100,
  height_mm: 150,
  dpmm: 8,
  orientation: 'portrait' as LabelOrientation,
}

function safeNumber(value: any, fallback: number): number {
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : fallback
}

function clampNumber(value: number, min: number): number {
  return value < min ? min : value
}

function nextId(prefix: string): string {
  return `${prefix}_${Math.random().toString(36).slice(2, 9)}`
}

function stringifyValue(value: unknown): string {
  if (value == null) return ''
  if (typeof value === 'string') return value
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  try {
    return JSON.stringify(value)
  } catch {
    return String(value)
  }
}

function escapeZplLiteral(value: string): string {
  return value.replace(/\^/g, ' ').replace(/~/g, '-').replace(/\r?\n/g, ' ')
}

function normalizePath(path: string): string[] {
  return String(path || '')
    .replace(/\[(\d+)\]/g, '.$1')
    .split('.')
    .map(part => part.trim())
    .filter(Boolean)
}

export function resolveBindingValue(context: any, path: string): unknown {
  if (!path) return ''
  const parts = normalizePath(path)
  let current = context
  for (const part of parts) {
    if (current == null) return ''
    if (Array.isArray(current) && /^\d+$/.test(part)) {
      current = current[Number(part)]
      continue
    }
    current = current[part]
  }
  return current
}

function mmToDots(mm: number, dpmm: number): number {
  return Math.max(1, Math.round(mm * dpmm))
}

function normalizeMedia(media?: LabelMedia) {
  return {
    width_mm: clampNumber(safeNumber(media?.width_mm, DEFAULT_MEDIA.width_mm), 10),
    height_mm: clampNumber(safeNumber(media?.height_mm, DEFAULT_MEDIA.height_mm), 10),
    dpmm: clampNumber(Math.round(safeNumber(media?.dpmm, DEFAULT_MEDIA.dpmm)), 1),
    orientation:
      media?.orientation === 'landscape' ? ('landscape' as LabelOrientation) : ('portrait' as LabelOrientation),
  }
}

export function getLabelCanvasDimensions(media?: LabelMedia) {
  const dims = normalizeMedia(media)
  if (dims.orientation === 'landscape') {
    return {
      width_mm: dims.height_mm,
      height_mm: dims.width_mm,
    }
  }
  return {
    width_mm: dims.width_mm,
    height_mm: dims.height_mm,
  }
}

function normalizeCommon<K extends LabelElementKind>(
  input: Partial<LabelElementBase>,
  kind: K
): LabelElementBase & { kind: K } {
  return {
    id: String(input?.id || nextId(kind)),
    kind,
    label: String(input?.label || kind.charAt(0).toUpperCase() + kind.slice(1)),
    x_mm: clampNumber(safeNumber(input?.x_mm, 0), 0),
    y_mm: clampNumber(safeNumber(input?.y_mm, 0), 0),
    width_mm: clampNumber(safeNumber(input?.width_mm, 20), 0.5),
    height_mm: clampNumber(safeNumber(input?.height_mm, 6), 0.5),
  }
}

export function createLabelElement(kind: LabelElementKind, media?: LabelMedia): LabelLayoutElement {
  const dims = getLabelCanvasDimensions(media)
  if (kind === 'text') {
    return {
      ...normalizeCommon({}, 'text'),
      x_mm: 4,
      y_mm: 4,
      width_mm: Math.max(30, dims.width_mm - 8),
      height_mm: 8,
      label: 'Text',
      source: 'literal',
      value: 'Text',
      font_size_mm: 6,
    }
  }
  if (kind === 'barcode') {
    return {
      ...normalizeCommon({}, 'barcode'),
      x_mm: 4,
      y_mm: 16,
      width_mm: Math.max(40, dims.width_mm - 8),
      height_mm: 18,
      label: 'Barcode',
      source: 'expr',
      value: 'params.code',
      human_readable: true,
      module_width: 2,
    }
  }
  if (kind === 'qrcode') {
    return {
      ...normalizeCommon({}, 'qrcode'),
      x_mm: Math.max(4, dims.width_mm - 28),
      y_mm: 4,
      width_mm: 24,
      height_mm: 24,
      label: 'QR Code',
      source: 'expr',
      value: 'params.code',
      magnification: 5,
    }
  }
  if (kind === 'box') {
    return {
      ...normalizeCommon({}, 'box'),
      x_mm: 3,
      y_mm: 3,
      width_mm: Math.max(30, dims.width_mm - 6),
      height_mm: Math.min(30, dims.height_mm - 6),
      label: 'Box',
      line_thickness_mm: 0.5,
    }
  }
  return {
    ...normalizeCommon({}, 'line'),
    x_mm: 4,
    y_mm: 38,
    width_mm: Math.max(30, dims.width_mm - 8),
    height_mm: 0.6,
    label: 'Line',
    line_thickness_mm: 0.6,
  }
}

export function createDefaultLabelLayout(title = 'Label', media?: LabelMedia): LabelLayout {
  const dims = getLabelCanvasDimensions(media)
  return {
    version: 1,
    units: 'mm',
    elements: [
      {
        id: nextId('text'),
        kind: 'text',
        label: 'Title',
        x_mm: 4,
        y_mm: 4,
        width_mm: dims.width_mm - 34,
        height_mm: 8,
        source: 'literal',
        value: title,
        font_size_mm: 7,
      },
      {
        id: nextId('qrcode'),
        kind: 'qrcode',
        label: 'QR',
        x_mm: dims.width_mm - 26,
        y_mm: 4,
        width_mm: 22,
        height_mm: 22,
        source: 'expr',
        value: 'params.code',
        magnification: 5,
      },
      {
        id: nextId('barcode'),
        kind: 'barcode',
        label: 'Barcode',
        x_mm: 4,
        y_mm: 18,
        width_mm: dims.width_mm - 8,
        height_mm: 18,
        source: 'expr',
        value: 'params.code',
        human_readable: true,
        module_width: 2,
      },
    ],
  }
}

export function normalizeLabelLayout(input: any, media?: LabelMedia): LabelLayout {
  const incomingElements = Array.isArray(input?.elements) ? input.elements : []
  const normalized: LabelLayoutElement[] = incomingElements.map((element: any) => {
    const kind = String(element?.kind || 'text') as LabelElementKind

    if (kind === 'barcode') {
      const base = normalizeCommon(element, 'barcode')
      return {
        ...base,
        label: String(element?.label || 'Barcode'),
        source: element?.source === 'literal' ? 'literal' : 'expr',
        value: String(element?.value || ''),
        human_readable: element?.human_readable !== false,
        module_width: clampNumber(Math.round(safeNumber(element?.module_width, 2)), 1),
      }
    }

    if (kind === 'qrcode') {
      const base = normalizeCommon(element, 'qrcode')
      return {
        ...base,
        label: String(element?.label || 'QR Code'),
        source: element?.source === 'literal' ? 'literal' : 'expr',
        value: String(element?.value || ''),
        magnification: clampNumber(Math.round(safeNumber(element?.magnification, 5)), 2),
      }
    }

    if (kind === 'box') {
      const base = normalizeCommon(element, 'box')
      return {
        ...base,
        label: String(element?.label || 'Box'),
        line_thickness_mm: clampNumber(safeNumber(element?.line_thickness_mm, 0.5), 0.2),
      }
    }

    if (kind === 'line') {
      const base = normalizeCommon(element, 'line')
      return {
        ...base,
        label: String(element?.label || 'Line'),
        line_thickness_mm: clampNumber(
          safeNumber(element?.line_thickness_mm, Math.min(base.width_mm, base.height_mm)),
          0.2
        ),
      }
    }

    const base = normalizeCommon(element, 'text')
    return {
      ...base,
      label: String(element?.label || 'Text'),
      source: element?.source === 'expr' ? 'expr' : 'literal',
      value: String(element?.value || ''),
      font_size_mm: clampNumber(safeNumber(element?.font_size_mm, Math.max(4, Math.min(base.height_mm, 7))), 1),
    }
  })

  if (normalized.length > 0) {
    return {
      version: 1,
      units: 'mm',
      elements: normalized,
    }
  }

  return createDefaultLabelLayout('Label', media)
}

type CompileOptions = {
  previewContext?: any
}

function estimateBarcodeModules(value: string): number {
  const length = Math.max(String(value || '').length, 1)
  return length * 11 + 35
}

function renderElementValue(
  source: LabelValueSource | undefined,
  value: string,
  previewContext?: any,
  fallback = ''
): string {
  if ((source || 'literal') === 'literal') return escapeZplLiteral(value || fallback)

  if (previewContext) {
    const resolved = resolveBindingValue(previewContext, value)
    const rendered = stringifyValue(resolved || fallback)
    return escapeZplLiteral(rendered)
  }

  return `{{ ${value || '""'} }}`
}

function renderBarcodeValue(source: LabelValueSource | undefined, value: string, previewContext?: any): string {
  const rendered = renderElementValue(source, value, previewContext, '000000000000')
  return rendered || '000000000000'
}

function renderQrValue(source: LabelValueSource | undefined, value: string, previewContext?: any): string {
  const rendered = renderElementValue(source, value, previewContext, 'EMPTY')
  return rendered || 'EMPTY'
}

function renderBarcodeModuleWidth(element: LabelBarcodeElement, widthDots: number, previewContext?: any): string {
  const minimumWidth = clampNumber(Math.round(safeNumber(element.module_width, 1)), 1)

  if (previewContext) {
    const resolved = stringifyValue(resolveBindingValue(previewContext, element.value))
    const estimatedModules = estimateBarcodeModules(resolved || '000000000000')
    return String(Math.max(minimumWidth, Math.max(1, Math.round(widthDots / estimatedModules))))
  }

  if ((element.source || 'expr') === 'literal') {
    const estimatedModules = estimateBarcodeModules(element.value || '000000000000')
    return String(Math.max(minimumWidth, Math.max(1, Math.round(widthDots / estimatedModules))))
  }

  return `{{ [${minimumWidth}, (((${widthDots} / ((((${element.value})|string|length) * 11) + 35)) | round | int))] | max }}`
}

export function compileLabelLayoutToZpl(layoutInput: any, media?: LabelMedia, options?: CompileOptions): string {
  const dims = normalizeMedia(media)
  const layout = normalizeLabelLayout(layoutInput, dims)
  const zplOrientation = dims.orientation === 'landscape' ? 'B' : 'N'
  const lines: string[] = [
    '^XA',
    `^PW${mmToDots(dims.width_mm, dims.dpmm)}`,
    `^LL${mmToDots(dims.height_mm, dims.dpmm)}`,
    '^CI28',
  ]

  layout.elements.forEach(element => {
    const logicalX = clampNumber(safeNumber(element.x_mm, 0), 0)
    const logicalY = clampNumber(safeNumber(element.y_mm, 0), 0)
    const logicalWidth = clampNumber(safeNumber(element.width_mm, 1), 0.5)
    const logicalHeight = clampNumber(safeNumber(element.height_mm, 1), 0.5)

    const xMm = dims.orientation === 'landscape' ? logicalY : logicalX
    const yMm = dims.orientation === 'landscape' ? dims.height_mm - (logicalX + logicalWidth) : logicalY

    const widthMm = dims.orientation === 'landscape' ? logicalHeight : logicalWidth
    const heightMm = dims.orientation === 'landscape' ? logicalWidth : logicalHeight

    const x = mmToDots(xMm, dims.dpmm)
    const y = mmToDots(yMm, dims.dpmm)
    const width = mmToDots(widthMm, dims.dpmm)
    const height = mmToDots(heightMm, dims.dpmm)

    if (element.kind === 'text') {
      const fontHeight = mmToDots(element.font_size_mm || element.height_mm, dims.dpmm)
      const fontWidth = Math.max(1, Math.round(fontHeight * 0.7))
      const lineHeightDots = Math.max(1, Math.round(fontHeight * 1.25))
      const blockWidthDots = dims.orientation === 'landscape' ? mmToDots(logicalWidth, dims.dpmm) : width
      const blockHeightDots = dims.orientation === 'landscape' ? mmToDots(logicalHeight, dims.dpmm) : height
      const maxLines = Math.max(1, Math.floor(blockHeightDots / lineHeightDots))
      const text = renderElementValue(element.source, element.value, options?.previewContext)
      lines.push(`^FO${x},${y}`)
      lines.push(`^A0${zplOrientation},${fontHeight},${fontWidth}`)
      lines.push(`^FB${blockWidthDots},${maxLines},0,L,0`)
      lines.push(`^FD${text}^FS`)
      return
    }

    if (element.kind === 'barcode') {
      const value = renderBarcodeValue(element.source, element.value, options?.previewContext)
      const logicalWidthDots = mmToDots(logicalWidth, dims.dpmm)
      const logicalHeightDots = mmToDots(logicalHeight, dims.dpmm)
      const barcodeLengthDots = dims.orientation === 'landscape' ? logicalWidthDots : logicalHeightDots
      const barcodeThicknessDots = dims.orientation === 'landscape' ? logicalHeightDots : logicalWidthDots
      const moduleWidth = renderBarcodeModuleWidth(element, barcodeThicknessDots, options?.previewContext)
      lines.push(`^BY${moduleWidth},2,${barcodeLengthDots}`)
      lines.push(`^FO${x},${y}`)
      lines.push(`^BC${zplOrientation},${barcodeLengthDots},${element.human_readable === false ? 'N' : 'Y'},N,N`)
      lines.push(`^FD${value}^FS`)
      return
    }

    if (element.kind === 'qrcode') {
      const qrValue = renderQrValue(element.source, element.value, options?.previewContext)
      const qrSideDots = mmToDots(Math.min(logicalWidth, logicalHeight), dims.dpmm)
      const magnification = clampNumber(Math.min(10, Math.max(2, Math.round(qrSideDots / 29))), 2)
      lines.push(`^FO${x},${y}`)
      lines.push(`^BQ${zplOrientation},2,${magnification}`)
      lines.push(`^FDLA,${qrValue}^FS`)
      return
    }

    if (element.kind === 'box') {
      const thickness = mmToDots(element.line_thickness_mm || 0.5, dims.dpmm)
      lines.push(`^FO${x},${y}`)
      lines.push(`^GB${width},${height},${thickness}^FS`)
      return
    }

    const thickness = mmToDots(element.line_thickness_mm || Math.min(element.width_mm, element.height_mm), dims.dpmm)
    const lineWidth = width < thickness ? thickness : width
    const lineHeight = height < thickness ? thickness : height
    lines.push(`^FO${x},${y}`)
    lines.push(`^GB${lineWidth},${lineHeight},${thickness}^FS`)
  })

  lines.push('^XZ')
  return lines.join('\n')
}

type BindingOptionsArgs = {
  parameters?: Record<string, any>
  datasets?: Record<string, any>
}

function addBindingPaths(value: any, basePath: string, target: Set<string>, depth: number) {
  if (!basePath || depth < 0) return
  target.add(basePath)
  if (value == null || depth === 0) return

  if (Array.isArray(value)) {
    if (value.length > 0) addBindingPaths(value[0], `${basePath}[0]`, target, depth - 1)
    return
  }

  if (typeof value !== 'object') return

  Object.entries(value).forEach(([key, child]) => {
    addBindingPaths(child, `${basePath}.${key}`, target, depth - 1)
  })
}

export function buildLabelBindingOptions({ parameters, datasets }: BindingOptionsArgs): string[] {
  const options = new Set<string>()
  Object.keys(parameters || {}).forEach(name => options.add(`params.${name}`))

  Object.entries(datasets || {}).forEach(([name, dataset]) => {
    addBindingPaths(dataset?.preview?.sample_data, `data.${name}`, options, 3)
  })

  return Array.from(options).sort()
}

type PreviewContextArgs = {
  pageName?: string
  pageAlias?: string
  previewParams?: Record<string, any>
  datasets?: Record<string, any>
}

export function buildLabelPreviewContext({ pageName, pageAlias, previewParams, datasets }: PreviewContextArgs) {
  const data = Object.entries(datasets || {}).reduce<Record<string, any>>((acc, [name, dataset]) => {
    acc[name] = dataset?.preview?.sample_data
    return acc
  }, {})

  return {
    page: {
      name: pageName || 'label',
      alias: pageAlias || pageName || 'Label',
    },
    params: previewParams || {},
    parameters: previewParams || {},
    data,
    datasets: data,
  }
}

export function describeElementValue(element: LabelLayoutElement, previewContext?: any): string {
  if (element.kind === 'box') return 'Box'
  if (element.kind === 'line') return 'Line'
  if (element.source === 'expr') {
    const resolved = stringifyValue(resolveBindingValue(previewContext, element.value))
    return resolved || element.value || ''
  }
  return element.value || ''
}

export function getRotatedImageStyles(media?: LabelMedia): Record<string, string> {
  const dims = normalizeMedia(media)
  if (dims.orientation !== 'landscape') {
    return {
      width: '100%',
      height: '100%',
    }
  }

  const canvas = getLabelCanvasDimensions(dims)
  return {
    width: `${(canvas.height_mm / canvas.width_mm) * 100}%`,
    height: `${(canvas.width_mm / canvas.height_mm) * 100}%`,
    transform: 'rotate(90deg) translateY(-100%)',
    transformOrigin: 'top left',
  }
}
