import React, { useEffect, useMemo, useState } from 'react'
import { getZplRendererApi } from '../../../lib/zplRenderer'
import ZplPreview from '../../ZplPreview'
import {
  buildLabelBindingOptions,
  buildLabelPreviewContext,
  compileLabelLayoutToZpl,
  createLabelElement,
  describeElementValue,
  getLabelCanvasDimensions,
  getRotatedImageStyles,
  normalizeLabelLayout,
  type LabelElementKind,
  type LabelLayout,
  type LabelLayoutElement,
  type LabelMedia,
} from '../labelLayout'

type LabelDesignTabProps = {
  layout: any
  media: LabelMedia
  datasets?: Record<string, any>
  parameters?: Record<string, any>
  previewParams?: Record<string, string>
  pageName?: string
  pageAlias?: string
  onChangeLayout: (layout: LabelLayout) => void
}

function NumberField({
  label,
  value,
  min,
  step = 0.1,
  onChange,
}: {
  label: string
  value: number
  min?: number
  step?: number
  onChange: (value: number) => void
}) {
  return (
    <label className="space-y-1">
      <div className="text-xs text-slate-600">{label}</div>
      <input
        type="number"
        min={min}
        step={step}
        className="w-full rounded border px-2 py-1.5 text-sm"
        value={value}
        onChange={e => onChange(Number(e.target.value))}
      />
    </label>
  )
}

export default function LabelDesignTab({
  layout,
  media,
  datasets,
  parameters,
  previewParams,
  pageName,
  pageAlias,
  onChangeLayout,
}: LabelDesignTabProps) {
  const normalizedLayout = useMemo(() => normalizeLabelLayout(layout, media), [layout, media])
  const canvas = useMemo(() => getLabelCanvasDimensions(media), [media])
  const designImageStyles = useMemo(() => getRotatedImageStyles(media), [media])
  const [selectedId, setSelectedId] = useState<string | null>(normalizedLayout.elements[0]?.id || null)
  const [designImage, setDesignImage] = useState<string | null>(null)
  const [designLoading, setDesignLoading] = useState(false)
  const [designError, setDesignError] = useState<string | null>(null)

  useEffect(() => {
    if (!normalizedLayout.elements.some(element => element.id === selectedId)) {
      setSelectedId(normalizedLayout.elements[0]?.id || null)
    }
  }, [normalizedLayout, selectedId])

  const selectedElement = normalizedLayout.elements.find(element => element.id === selectedId) || null
  const barcodeLandscapeSizing = selectedElement?.kind === 'barcode' && media.orientation === 'landscape'
  const bindingOptions = useMemo(() => buildLabelBindingOptions({ parameters, datasets }), [datasets, parameters])
  const previewContext = useMemo(
    () =>
      buildLabelPreviewContext({
        pageName,
        pageAlias,
        previewParams,
        datasets,
      }),
    [datasets, pageAlias, pageName, previewParams]
  )
  const previewZpl = useMemo(
    () => compileLabelLayoutToZpl(normalizedLayout, media, { previewContext }),
    [media, normalizedLayout, previewContext]
  )

  useEffect(() => {
    let cancelled = false

    const render = async () => {
      const trimmed = previewZpl?.trim()
      if (!trimmed) {
        setDesignImage(null)
        setDesignError(null)
        setDesignLoading(false)
        return
      }

      try {
        setDesignLoading(true)
        setDesignError(null)
        const api = await getZplRendererApi()
        const rendered = await api.zplToBase64MultipleAsync(
          trimmed,
          media.width_mm || 100,
          media.height_mm || 150,
          media.dpmm || 8
        )
        if (cancelled) return
        const firstImage = rendered?.[0]
        setDesignImage(firstImage ? `data:image/png;base64,${firstImage}` : null)
      } catch (e: any) {
        if (cancelled) return
        setDesignImage(null)
        setDesignError(e?.message || 'Failed to render design surface')
      } finally {
        if (!cancelled) setDesignLoading(false)
      }
    }

    render()
    return () => {
      cancelled = true
    }
  }, [media.dpmm, media.height_mm, media.width_mm, previewZpl])

  const updateLayout = (updater: (draft: LabelLayout) => void) => {
    const draft = normalizeLabelLayout(normalizedLayout, media)
    updater(draft)
    onChangeLayout(normalizeLabelLayout(draft, media))
  }

  const updateElement = (id: string, updates: Partial<LabelLayoutElement>) => {
    updateLayout(draft => {
      draft.elements = draft.elements.map(element =>
        element.id === id ? ({ ...element, ...updates } as LabelLayoutElement) : element
      )
    })
  }

  const addElement = (kind: LabelElementKind) => {
    const created = createLabelElement(kind, media)
    updateLayout(draft => {
      draft.elements.push(created)
    })
    setSelectedId(created.id)
  }

  const deleteSelected = () => {
    if (!selectedId) return
    updateLayout(draft => {
      draft.elements = draft.elements.filter(element => element.id !== selectedId)
    })
  }

  const renderOverlayElement = (element: LabelLayoutElement) => {
    const left = `${(element.x_mm / canvas.width_mm) * 100}%`
    const top = `${(element.y_mm / canvas.height_mm) * 100}%`
    const width = `${(element.width_mm / canvas.width_mm) * 100}%`
    const height = `${(element.height_mm / canvas.height_mm) * 100}%`
    const selected = element.id === selectedId
    const outlineClass = selected
      ? 'border-indigo-600 ring-2 ring-indigo-200 bg-indigo-500/10'
      : 'border-slate-400/80 bg-slate-500/5 hover:border-slate-600'
    const minHeight = element.kind === 'line' ? '8px' : undefined

    return (
      <button
        key={element.id}
        type="button"
        className={`absolute rounded border cursor-pointer text-left transition ${outlineClass}`}
        style={{ left, top, width, height, minHeight }}
        onClick={() => setSelectedId(element.id)}
        title={`${element.label || element.kind}: ${describeElementValue(element, previewContext) || element.kind}`}
      >
        <span
          className={`absolute -top-5 left-0 rounded px-1.5 py-0.5 text-[10px] font-medium shadow-sm ${selected ? 'bg-indigo-600 text-white' : 'bg-white/95 text-slate-700 border border-slate-300'}`}
        >
          {element.label || element.kind}
        </span>
      </button>
    )
  }

  const sizeFieldBindings = selectedElement
    ? {
        widthLabel: barcodeLandscapeSizing ? 'Width (mm)' : 'Width (mm)',
        heightLabel: barcodeLandscapeSizing ? 'Height (mm)' : 'Height (mm)',
        widthValue: barcodeLandscapeSizing ? selectedElement.height_mm : selectedElement.width_mm,
        heightValue: barcodeLandscapeSizing ? selectedElement.width_mm : selectedElement.height_mm,
        onWidthChange: (value: number) =>
          updateElement(selectedElement.id, barcodeLandscapeSizing ? { height_mm: value } : { width_mm: value }),
        onHeightChange: (value: number) =>
          updateElement(selectedElement.id, barcodeLandscapeSizing ? { width_mm: value } : { height_mm: value }),
      }
    : null

  return (
    <div className="space-y-4">
      <div>
        <div className="text-sm font-semibold text-slate-800">Design</div>
        <div className="text-xs text-slate-500">
          This editor uses exact dimensions in millimetres and regenerates the label ZPL from structured layout
          elements.
        </div>
      </div>

      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.2fr)_420px]">
        <div className="space-y-4">
          <div className="rounded-2xl border bg-white p-4 shadow-sm">
            <div className="mb-3 text-xs font-semibold uppercase tracking-wide text-slate-500">Design Surface</div>
            <div className="overflow-auto rounded-xl bg-slate-100 p-4">
              <div
                className="relative mx-auto rounded-lg border border-slate-300 bg-white shadow"
                style={{
                  width: 'min(100%, 520px)',
                  aspectRatio: `${canvas.width_mm} / ${canvas.height_mm}`,
                }}
              >
                {designImage ? (
                  <img
                    src={designImage}
                    alt="Rendered design surface"
                    className="absolute left-0 top-0 rounded-lg"
                    style={designImageStyles}
                  />
                ) : (
                  <div
                    className="absolute inset-0 rounded-lg"
                    style={{
                      backgroundImage:
                        'linear-gradient(to right, rgba(148,163,184,0.14) 1px, transparent 1px), linear-gradient(to bottom, rgba(148,163,184,0.14) 1px, transparent 1px)',
                      backgroundSize: '5% 5%',
                    }}
                  />
                )}

                <div className="absolute inset-0 rounded-lg bg-white/5" />
                {normalizedLayout.elements.map(renderOverlayElement)}

                {designLoading ? (
                  <div className="absolute inset-x-3 top-3 rounded-lg bg-white/95 px-3 py-2 text-xs text-slate-600 shadow-sm">
                    Rendering exact ZPL surface…
                  </div>
                ) : null}

                {designError ? (
                  <div className="absolute inset-x-3 bottom-3 rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800 shadow-sm border border-amber-200">
                    {designError}
                  </div>
                ) : null}
              </div>
            </div>
            <div className="mt-3 text-xs text-slate-500">
              This surface uses the same ZPL renderer as the page preview. The coloured outlines are editor overlays
              only.
            </div>
          </div>

          <div className="rounded-2xl border bg-white p-4 shadow-sm">
            <div className="mb-3 text-xs font-semibold uppercase tracking-wide text-slate-500">Rendered Preview</div>
            <ZplPreview
              zpl={previewZpl}
              media={{
                width_mm: media.width_mm || 100,
                height_mm: media.height_mm || 150,
                dpmm: media.dpmm || 8,
              }}
            />
          </div>
        </div>

        <div className="space-y-4">
          <div className="rounded-2xl border bg-white p-4 shadow-sm">
            <div className="mb-3 text-xs font-semibold uppercase tracking-wide text-slate-500">Add Elements</div>
            <div className="flex flex-wrap gap-2">
              {(['text', 'barcode', 'qrcode', 'box', 'line'] as LabelElementKind[]).map(kind => (
                <button
                  key={kind}
                  type="button"
                  className="rounded border bg-slate-50 px-3 py-1.5 text-sm text-slate-700 hover:bg-slate-100"
                  onClick={() => addElement(kind)}
                >
                  Add {kind === 'qrcode' ? 'QR Code' : kind.charAt(0).toUpperCase() + kind.slice(1)}
                </button>
              ))}
            </div>
          </div>

          <div className="rounded-2xl border bg-white p-4 shadow-sm">
            <div className="mb-3 flex items-center justify-between">
              <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Elements</div>
              <button
                type="button"
                className="rounded border px-2 py-1 text-xs text-rose-700 hover:bg-rose-50 disabled:cursor-not-allowed disabled:opacity-50"
                disabled={!selectedId}
                onClick={deleteSelected}
              >
                Delete Selected
              </button>
            </div>
            <div className="space-y-2">
              {normalizedLayout.elements.map(element => (
                <button
                  key={element.id}
                  type="button"
                  className={`w-full rounded-xl border px-3 py-2 text-left ${element.id === selectedId ? 'border-indigo-500 bg-indigo-50' : 'border-slate-200 hover:bg-slate-50'}`}
                  onClick={() => setSelectedId(element.id)}
                >
                  <div className="text-sm font-medium text-slate-800">{element.label || element.kind}</div>
                  <div className="text-xs text-slate-500">
                    {element.kind} at {element.x_mm.toFixed(1)}mm, {element.y_mm.toFixed(1)}mm
                  </div>
                </button>
              ))}
              {normalizedLayout.elements.length === 0 ? (
                <div className="rounded-xl border border-dashed px-3 py-4 text-sm text-slate-500">No elements yet.</div>
              ) : null}
            </div>
          </div>

          {selectedElement ? (
            <div className="rounded-2xl border bg-white p-4 shadow-sm">
              <div className="mb-3 text-xs font-semibold uppercase tracking-wide text-slate-500">Properties</div>
              <div className="space-y-3">
                <label className="space-y-1 block">
                  <div className="text-xs text-slate-600">Label</div>
                  <input
                    type="text"
                    className="w-full rounded border px-2 py-1.5 text-sm"
                    value={selectedElement.label || ''}
                    onChange={e => updateElement(selectedElement.id, { label: e.target.value })}
                  />
                </label>

                <div className="grid grid-cols-2 gap-3">
                  <NumberField
                    label="X (mm)"
                    value={selectedElement.x_mm}
                    min={0}
                    step={1}
                    onChange={value => updateElement(selectedElement.id, { x_mm: value })}
                  />
                  <NumberField
                    label="Y (mm)"
                    value={selectedElement.y_mm}
                    min={0}
                    step={1}
                    onChange={value => updateElement(selectedElement.id, { y_mm: value })}
                  />
                  <NumberField
                    label={sizeFieldBindings?.widthLabel || 'Width (mm)'}
                    value={sizeFieldBindings?.widthValue ?? selectedElement.width_mm}
                    min={0.5}
                    step={1}
                    onChange={
                      sizeFieldBindings?.onWidthChange ||
                      (value => updateElement(selectedElement.id, { width_mm: value }))
                    }
                  />
                  <NumberField
                    label={sizeFieldBindings?.heightLabel || 'Height (mm)'}
                    value={sizeFieldBindings?.heightValue ?? selectedElement.height_mm}
                    min={0.5}
                    step={1}
                    onChange={
                      sizeFieldBindings?.onHeightChange ||
                      (value => updateElement(selectedElement.id, { height_mm: value }))
                    }
                  />
                </div>

                {selectedElement.kind === 'text' ||
                selectedElement.kind === 'barcode' ||
                selectedElement.kind === 'qrcode' ? (
                  <div className="rounded-xl border bg-slate-50 p-3 text-xs text-slate-600">
                    Width and height now drive the rendered ZPL size. For text they constrain wrapping, for barcodes
                    they scale module width and height, and for QR codes they scale magnification.
                  </div>
                ) : null}

                {barcodeLandscapeSizing ? (
                  <div className="rounded-xl border bg-amber-50 p-3 text-xs text-amber-800">
                    In landscape, barcode width and height are shown here in the same visual direction as the preview,
                    so these two fields are mapped to the underlying ZPL dimensions.
                  </div>
                ) : null}

                {selectedElement.kind === 'text' ||
                selectedElement.kind === 'barcode' ||
                selectedElement.kind === 'qrcode' ? (
                  <>
                    <label className="space-y-1 block">
                      <div className="text-xs text-slate-600">Value Source</div>
                      <select
                        className="w-full rounded border px-2 py-1.5 text-sm"
                        value={selectedElement.source}
                        onChange={e =>
                          updateElement(selectedElement.id, { source: e.target.value as 'literal' | 'expr' })
                        }
                      >
                        <option value="literal">Literal text</option>
                        <option value="expr">Binding / expression</option>
                      </select>
                    </label>

                    <label className="space-y-1 block">
                      <div className="text-xs text-slate-600">
                        {selectedElement.source === 'expr' ? 'Binding' : 'Value'}
                      </div>
                      <input
                        type="text"
                        className="w-full rounded border px-2 py-1.5 text-sm"
                        list={selectedElement.source === 'expr' ? 'label-binding-options' : undefined}
                        value={selectedElement.value}
                        onChange={e => updateElement(selectedElement.id, { value: e.target.value })}
                        placeholder={selectedElement.source === 'expr' ? 'params.code' : 'Static text'}
                      />
                    </label>
                  </>
                ) : null}

                {selectedElement.kind === 'text' ? (
                  <NumberField
                    label="Font Size (mm)"
                    value={selectedElement.font_size_mm || 6}
                    min={1}
                    onChange={value => updateElement(selectedElement.id, { font_size_mm: value })}
                  />
                ) : null}

                {selectedElement.kind === 'barcode' ? (
                  <div className="grid grid-cols-2 gap-3">
                    <NumberField
                      label="Module Width"
                      value={selectedElement.module_width || 2}
                      min={1}
                      step={1}
                      onChange={value =>
                        updateElement(selectedElement.id, { module_width: Math.max(1, Math.round(value)) })
                      }
                    />
                    <label className="space-y-1 block">
                      <div className="text-xs text-slate-600">Human Readable</div>
                      <select
                        className="w-full rounded border px-2 py-1.5 text-sm"
                        value={selectedElement.human_readable === false ? 'no' : 'yes'}
                        onChange={e => updateElement(selectedElement.id, { human_readable: e.target.value === 'yes' })}
                      >
                        <option value="yes">Yes</option>
                        <option value="no">No</option>
                      </select>
                    </label>
                  </div>
                ) : null}

                {selectedElement.kind === 'qrcode' ? (
                  <NumberField
                    label="Magnification"
                    value={selectedElement.magnification || 5}
                    min={2}
                    step={1}
                    onChange={value =>
                      updateElement(selectedElement.id, { magnification: Math.max(2, Math.round(value)) })
                    }
                  />
                ) : null}

                {selectedElement.kind === 'box' || selectedElement.kind === 'line' ? (
                  <NumberField
                    label="Line Thickness (mm)"
                    value={selectedElement.line_thickness_mm || 0.5}
                    min={0.2}
                    onChange={value => updateElement(selectedElement.id, { line_thickness_mm: value })}
                  />
                ) : null}

                <div className="rounded-xl border bg-slate-50 p-3 text-xs text-slate-600">
                  Current preview value:{' '}
                  <span className="font-medium text-slate-800">
                    {describeElementValue(selectedElement, previewContext) || '(empty)'}
                  </span>
                </div>
              </div>
            </div>
          ) : null}
        </div>
      </div>

      <datalist id="label-binding-options">
        {bindingOptions.map(option => (
          <option key={option} value={option} />
        ))}
      </datalist>
    </div>
  )
}
