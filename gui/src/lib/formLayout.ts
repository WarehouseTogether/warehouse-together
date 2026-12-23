export type FormLayoutGap = 'compact' | 'normal' | 'spacious'
export type FormLabelPosition = 'side' | 'top'
export type FormLayoutBreakpoint = 'md' | 'xl'
export type FormLayoutSpan = number | 'full'

export type FormLayoutConfig = {
  mode?: 'grid'
  columns?: Partial<Record<FormLayoutBreakpoint, number>>
  gap?: FormLayoutGap
  label_position?: FormLabelPosition
}

export type FormElementPlacement = {
  span?: FormLayoutSpan
  start?: number | 'auto'
}

export type FormElementLayout = Partial<Record<FormLayoutBreakpoint, FormElementPlacement>>

export type ResolvedFormLayout = {
  columns: Record<FormLayoutBreakpoint, number>
  gap: FormLayoutGap
  labelPosition: FormLabelPosition
  className: string
}

export type ResolvedFormElementLayout = {
  className: string
  mdSpan: FormLayoutSpan
  xlSpan: FormLayoutSpan
  mdStart: number | 'auto'
  xlStart: number | 'auto'
}

const mdColumnClasses: Record<number, string> = {
  1: 'md:grid-cols-1',
  2: 'md:grid-cols-2',
  3: 'md:grid-cols-3',
  4: 'md:grid-cols-4',
  5: 'md:grid-cols-5',
  6: 'md:grid-cols-6',
}

const xlColumnClasses: Record<number, string> = {
  1: 'xl:grid-cols-1',
  2: 'xl:grid-cols-2',
  3: 'xl:grid-cols-3',
  4: 'xl:grid-cols-4',
  5: 'xl:grid-cols-5',
  6: 'xl:grid-cols-6',
}

const mdSpanClasses: Record<number, string> = {
  1: 'md:col-span-1',
  2: 'md:col-span-2',
  3: 'md:col-span-3',
  4: 'md:col-span-4',
  5: 'md:col-span-5',
  6: 'md:col-span-6',
}

const xlSpanClasses: Record<number, string> = {
  1: 'xl:col-span-1',
  2: 'xl:col-span-2',
  3: 'xl:col-span-3',
  4: 'xl:col-span-4',
  5: 'xl:col-span-5',
  6: 'xl:col-span-6',
}

const mdStartClasses: Record<number, string> = {
  1: 'md:col-start-1',
  2: 'md:col-start-2',
  3: 'md:col-start-3',
  4: 'md:col-start-4',
  5: 'md:col-start-5',
  6: 'md:col-start-6',
}

const xlStartClasses: Record<number, string> = {
  1: 'xl:col-start-1',
  2: 'xl:col-start-2',
  3: 'xl:col-start-3',
  4: 'xl:col-start-4',
  5: 'xl:col-start-5',
  6: 'xl:col-start-6',
}

const gapClasses: Record<FormLayoutGap, string> = {
  compact: 'gap-x-3 gap-y-2.5',
  normal: 'gap-x-5 gap-y-3.5',
  spacious: 'gap-x-8 gap-y-6',
}

function boundedInteger(value: unknown, fallback: number, minimum: number, maximum: number): number {
  const parsed = typeof value === 'number' ? value : typeof value === 'string' ? Number(value) : Number.NaN
  if (!Number.isFinite(parsed)) return fallback
  return Math.max(minimum, Math.min(maximum, Math.round(parsed)))
}

/** Resolve the single responsive-grid form renderer. */
export function resolveFormLayout(value: unknown): ResolvedFormLayout {
  const config = value && typeof value === 'object' ? (value as FormLayoutConfig) : {}
  const md = boundedInteger(config.columns?.md, 2, 1, 6)
  const xl = boundedInteger(config.columns?.xl, md, 1, 6)
  const gap: FormLayoutGap = ['compact', 'normal', 'spacious'].includes(String(config.gap))
    ? (config.gap as FormLayoutGap)
    : 'normal'
  const labelPosition: FormLabelPosition = config.label_position === 'side' ? 'side' : 'top'

  return {
    columns: { md, xl },
    gap,
    labelPosition,
    // The unprefixed single column is intentional: configured grids always
    // stack safely on phones, regardless of desktop placement settings.
    className: `grid grid-cols-1 ${mdColumnClasses[md]} ${xlColumnClasses[xl]} ${gapClasses[gap]}`,
  }
}

function resolveSpan(value: unknown, columns: number, fallback: FormLayoutSpan): FormLayoutSpan {
  if (value === 'full') return 'full'
  if (value === undefined || value === null || value === '') return fallback
  return boundedInteger(value, typeof fallback === 'number' ? fallback : columns, 1, columns)
}

function resolveStart(value: unknown, columns: number, span: FormLayoutSpan): number | 'auto' {
  if (value === undefined || value === null || value === '' || value === 'auto' || span === 'full') return 'auto'
  const numericSpan = typeof span === 'number' ? span : columns
  return boundedInteger(value, 1, 1, Math.max(1, columns - numericSpan + 1))
}

/** Normalizes placement for a grid item and returns only statically discoverable Tailwind classes. */
export function resolveFormElementLayout(
  value: unknown,
  formLayout: ResolvedFormLayout,
  fullWidthByDefault = false
): ResolvedFormElementLayout {
  const config = value && typeof value === 'object' ? (value as FormElementLayout) : {}
  const fallback: FormLayoutSpan = fullWidthByDefault ? 'full' : 1
  const mdSpan = resolveSpan(config.md?.span, formLayout.columns.md, fallback)
  const xlSpan = resolveSpan(config.xl?.span, formLayout.columns.xl, fallback)
  const mdStart = resolveStart(config.md?.start, formLayout.columns.md, mdSpan)
  const xlStart = resolveStart(config.xl?.start, formLayout.columns.xl, xlSpan)
  const classes = [
    'min-w-0',
    mdSpan === 'full' ? 'md:col-span-full' : mdSpanClasses[mdSpan],
    xlSpan === 'full' ? 'xl:col-span-full' : xlSpanClasses[xlSpan],
    mdStart === 'auto' ? '' : mdStartClasses[mdStart],
    xlStart === 'auto' ? '' : xlStartClasses[xlStart],
  ]

  return { className: classes.filter(Boolean).join(' '), mdSpan, xlSpan, mdStart, xlStart }
}
