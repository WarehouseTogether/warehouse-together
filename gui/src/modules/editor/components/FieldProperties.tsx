import BehaviorEditor from '../../../components/core/BehaviorEditor'
import React, { useState, useEffect } from 'react'
import LinkMappingEditor from '../../LinkMappingEditor'
import type { ButtonActionConfig, FolderSummary, LookupSourceSummary } from '../../../lib/api'
import { getPageConfig, listLookupSources } from '../../../lib/api'
import { ChevronUp, ChevronDown, Trash2 } from 'lucide-react'
import type { FormField } from '../types'
import SqlEditor from './SqlEditor'
import SuccessDialogFields from './SuccessDialogFields'
import { resolveFormLayout, type FormElementPlacement, type FormLayoutConfig } from '../../../lib/formLayout'

type FieldPropertiesProps = {
  field: FormField | null
  formLayout?: FormLayoutConfig
  fieldIndex: number | null
  pages: string[]
  folders?: FolderSummary[]
  onUpdateField: (updates: Partial<FormField>) => void
  onMoveField: (direction: -1 | 1) => void
  onDeleteField: () => void
  loadSqlColumns?: string[]
  formStructure?: FormField[]
  parameters?: string[]
}

export default function FieldProperties({
  field,
  formLayout,
  fieldIndex,
  pages,
  folders,
  onUpdateField,
  onMoveField,
  onDeleteField,
  loadSqlColumns,
  formStructure,
  parameters = [],
}: FieldPropertiesProps) {
  const [lookupSources, setLookupSources] = useState<LookupSourceSummary[]>([])
  const [loadingLookupSources, setLoadingLookupSources] = useState(false)

  useEffect(() => {
    if (
      (field?.type === 'autocomplete' || field?.type === 'model_select') &&
      lookupSources.length === 0 &&
      !loadingLookupSources
    ) {
      setLoadingLookupSources(true)
      listLookupSources({ active: true, pageSize: 500 })
        .then(res => setLookupSources(res.data || []))
        .catch(err => console.error('Failed to fetch lookup sources:', err))
        .finally(() => setLoadingLookupSources(false))
    }
  }, [field?.type, lookupSources.length, loadingLookupSources])

  if (!field || fieldIndex === null) {
    return <div className="text-sm text-slate-500">Select a field in the preview to edit its properties.</div>
  }

  const handleChange = (updates: Partial<FormField>) => {
    onUpdateField(updates)
  }

  const resolvedLayout = resolveFormLayout(formLayout)
  const updatePlacement = (
    breakpoint: 'md' | 'xl',
    property: keyof FormElementPlacement,
    value: FormElementPlacement[keyof FormElementPlacement] | undefined
  ) => {
    const nextLayout = { ...(field.layout || {}) }
    const nextBreakpoint = { ...(nextLayout[breakpoint] || {}) }
    if (value === undefined || value === 'auto') delete nextBreakpoint[property]
    else (nextBreakpoint as Record<string, unknown>)[property] = value
    if (Object.keys(nextBreakpoint).length) nextLayout[breakpoint] = nextBreakpoint
    else delete nextLayout[breakpoint]
    handleChange({ layout: Object.keys(nextLayout).length ? nextLayout : undefined })
  }

  const namedFormFields = (formStructure || []).filter(
    f =>
      f.name &&
      f.name !== field.name &&
      !['header', 'alert', 'button', 'image', 'label_preview', 'password'].includes(f.type)
  )

  const renderLookupParamsEditor = () => {
    const entries = Object.entries(field.lookup_params || {})
    const updateEntry = (oldParamName: string, nextParamName: string, nextFieldName: string) => {
      const next = { ...(field.lookup_params || {}) }
      if (oldParamName !== nextParamName) delete next[oldParamName]
      if (nextParamName.trim()) next[nextParamName.trim()] = nextFieldName
      handleChange({ lookup_params: next })
    }
    const removeEntry = (paramName: string) => {
      const next = { ...(field.lookup_params || {}) }
      delete next[paramName]
      handleChange({ lookup_params: next })
    }
    const addEntry = () => {
      let index = entries.length + 1
      let name = `param_${index}`
      while ((field.lookup_params || {})[name]) {
        index += 1
        name = `param_${index}`
      }
      handleChange({ lookup_params: { ...(field.lookup_params || {}), [name]: namedFormFields[0]?.name || '' } })
    }

    return (
      <div className="space-y-2 rounded border border-slate-200 p-2">
        <div className="flex items-center justify-between">
          <label className="text-[11px] text-slate-500">Lookup Parameters</label>
          <button type="button" className="text-xs text-indigo-600 hover:underline" onClick={addEntry}>
            Add
          </button>
        </div>
        {entries.length === 0 ? (
          <div className="text-xs text-slate-400">Map SQL params like :owner_id to another form field.</div>
        ) : (
          entries.map(([paramName, fieldName]) => (
            <div key={paramName} className="grid grid-cols-[1fr_1fr_auto] gap-2">
              <input
                className="border rounded px-2 py-1 text-sm"
                value={paramName}
                onChange={e => updateEntry(paramName, e.target.value, fieldName)}
                placeholder="SQL param"
              />
              {namedFormFields.length > 0 ? (
                <select
                  className="border rounded px-2 py-1 text-sm"
                  value={fieldName}
                  onChange={e => updateEntry(paramName, paramName, e.target.value)}
                >
                  <option value="">Select field...</option>
                  {namedFormFields.map(sourceField => (
                    <option key={sourceField.name} value={sourceField.name}>
                      {sourceField.label || sourceField.name}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  className="border rounded px-2 py-1 text-sm"
                  value={fieldName}
                  onChange={e => updateEntry(paramName, paramName, e.target.value)}
                  placeholder="Form field"
                />
              )}
              <button
                type="button"
                className="p-1 text-slate-500 hover:text-red-600"
                onClick={() => removeEntry(paramName)}
              >
                <Trash2 className="h-4 w-4" />
              </button>
            </div>
          ))
        )}
      </div>
    )
  }

  const getEffectiveButtonAction = (): ButtonActionConfig | null => {
    if (field.type !== 'button') return null
    if (field.action && typeof field.action === 'object') {
      return {
        type: field.action.type || 'sql',
        ...field.action,
      }
    }

    return null
  }

  const setCanonicalButtonAction = (nextAction: ButtonActionConfig | null) => {
    handleChange({ action: nextAction || undefined })
  }

  const updateButtonAction = (updates: Partial<ButtonActionConfig>) => {
    const current = getEffectiveButtonAction() || { type: 'sql', sql: '' }
    const nextAction: ButtonActionConfig = {
      ...current,
      ...updates,
      type: current.type || 'sql',
    }
    setCanonicalButtonAction(nextAction)
  }

  const updateButtonSuccess = (updates: Record<string, any>) => {
    const current = getEffectiveButtonAction() || { type: 'sql', sql: '' }
    const currentSuccess = current.on_success || {}
    updateButtonAction({
      on_success: {
        ...currentSuccess,
        ...updates,
      },
    })
  }

  return (
    <div className="space-y-2">
      <BehaviorEditor
        value={field}
        required={!['button', 'header', 'alert', 'image', 'label_preview'].includes(field.type)}
        references={[
          ...(formStructure || [])
            .filter(f => f.name)
            .map(f => ({ source: 'form' as const, field: f.name!, label: `Field: ${f.label || f.name}` })),
          ...parameters.map(field => ({ source: 'params' as const, field, label: `Parameter: ${field}` })),
        ]}
        onChange={handleChange}
      />
      <>
        <div className="rounded-lg border border-indigo-100 bg-indigo-50/60 p-3">
          <div className="text-xs font-semibold text-indigo-900">Grid placement</div>
          <p className="mt-0.5 text-[11px] leading-4 text-indigo-700">
            Auto flows in field order. Set a span or start column only when this element needs explicit placement.
          </p>
          {(['md', 'xl'] as const).map(breakpoint => {
            const columnCount = resolvedLayout.columns[breakpoint]
            const placement = field.layout?.[breakpoint]
            return (
              <div key={breakpoint} className="mt-2 grid grid-cols-[4rem_1fr_1fr] items-end gap-2">
                <div className="pb-1.5 text-xs font-medium uppercase text-slate-500">{breakpoint}</div>
                <label className="text-[11px] text-slate-600">
                  Width
                  <select
                    className="mt-1 w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-sm"
                    value={placement?.span ?? 'auto'}
                    onChange={event => {
                      const value = event.target.value
                      updatePlacement(
                        breakpoint,
                        'span',
                        value === 'auto' ? undefined : value === 'full' ? 'full' : Number(value)
                      )
                    }}
                  >
                    <option value="auto">Auto</option>
                    {Array.from({ length: columnCount }, (_, index) => index + 1).map(value => (
                      <option key={value} value={value}>
                        {value} {value === 1 ? 'column' : 'columns'}
                      </option>
                    ))}
                    <option value="full">Full row</option>
                  </select>
                </label>
                <label className="text-[11px] text-slate-600">
                  Start
                  <select
                    className="mt-1 w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-sm"
                    value={placement?.start ?? 'auto'}
                    onChange={event =>
                      updatePlacement(
                        breakpoint,
                        'start',
                        event.target.value === 'auto' ? undefined : Number(event.target.value)
                      )
                    }
                  >
                    <option value="auto">Auto</option>
                    {Array.from({ length: columnCount }, (_, index) => index + 1).map(value => (
                      <option key={value} value={value}>
                        Column {value}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
            )
          })}
        </div>
      </>
      {/* Image preview: shows the URL held in another field */}
      {(field.type === 'image' || field.type === 'label_preview') && (
        <>
          <div>
            <label htmlFor={`image_label_${fieldIndex}`} className="block text-[11px] text-slate-500 mb-1">
              Label
            </label>
            <input
              id={`image_label_${fieldIndex}`}
              className="border rounded px-2 py-1 w-full"
              value={field.label || ''}
              onChange={e => handleChange({ label: e.target.value })}
            />
          </div>
          <div>
            <label htmlFor={`image_source_${fieldIndex}`} className="block text-[11px] text-slate-500 mb-1">
              {field.type === 'image' ? 'Image URL from field' : 'ZPL from field'}
            </label>
            <select
              id={`image_source_${fieldIndex}`}
              className="border rounded px-2 py-1 w-full"
              value={field.source_field || ''}
              onChange={e => handleChange({ source_field: e.target.value || undefined })}
            >
              <option value="">Select a field…</option>
              {namedFormFields.map(sourceField => (
                <option key={sourceField.name} value={sourceField.name}>
                  {sourceField.label || sourceField.name}
                </option>
              ))}
            </select>
            {field.type === 'image' && (
              <div className="mt-1 text-[11px] text-slate-500">Only http(s) or relative URLs are shown.</div>
            )}
          </div>
          <div hidden={field.type !== 'label_preview'}>
            <label htmlFor={`media_field_${fieldIndex}`} className="block text-[11px] text-slate-500 mb-1">
              Label size (JSON) from field (optional)
            </label>
            <select
              id={`media_field_${fieldIndex}`}
              className="border rounded px-2 py-1 w-full"
              value={field.media_field || ''}
              onChange={e => handleChange({ media_field: e.target.value || undefined })}
            >
              <option value="">Read from the ZPL</option>
              {namedFormFields.map(sourceField => (
                <option key={sourceField.name} value={sourceField.name}>
                  {sourceField.label || sourceField.name}
                </option>
              ))}
            </select>
          </div>
        </>
      )}

      {/* Help text, shown under the field */}
      {!['header', 'alert', 'button'].includes(field.type) && (
        <div>
          <label htmlFor={`help_${fieldIndex}`} className="block text-[11px] text-slate-500 mb-1">
            Help text (optional)
          </label>
          <input
            id={`help_${fieldIndex}`}
            className="border rounded px-2 py-1 w-full"
            value={field.help || ''}
            onChange={e => handleChange({ help: e.target.value || undefined })}
            placeholder="Shown under the field"
          />
        </div>
      )}

      {/* Common fields for most types */}
      {field.type !== 'header' &&
        field.type !== 'alert' &&
        field.type !== 'image' &&
        field.type !== 'label_preview' && (
          <>
            <div>
              <label className="block text-[11px] text-slate-500 mb-1">Name</label>
              <input
                className="border rounded px-2 py-1 w-full"
                value={field.name || ''}
                onChange={e => handleChange({ name: e.target.value })}
              />
            </div>
            <div>
              <label className="block text-[11px] text-slate-500 mb-1">Label</label>
              <input
                className="border rounded px-2 py-1 w-full"
                value={field.label || ''}
                onChange={e => handleChange({ label: e.target.value })}
              />
            </div>
            <div>
              <label className="block text-[11px] text-slate-500 mb-1">Placeholder</label>
              <input
                className="border rounded px-2 py-1 w-full"
                value={field.placeholder || ''}
                onChange={e => handleChange({ placeholder: e.target.value })}
              />
            </div>
            <div className="flex items-center gap-2">
              <input
                id={`required_${fieldIndex}`}
                type="checkbox"
                className="h-4 w-4"
                checked={!!field.required}
                onChange={e => handleChange({ required: e.target.checked })}
              />
              <label htmlFor={`required_${fieldIndex}`} className="text-sm">
                Required
              </label>
            </div>
            <div className="flex items-center gap-2">
              <input
                id={`readonly_${fieldIndex}`}
                type="checkbox"
                className="h-4 w-4"
                checked={!!field.readOnly}
                onChange={e => handleChange({ readOnly: e.target.checked })}
              />
              <label htmlFor={`readonly_${fieldIndex}`} className="text-sm">
                Read-only
              </label>
            </div>
            <div className="grid grid-cols-3 gap-2">
              <div>
                <label className="block text-[11px] text-slate-500 mb-1">Min length</label>
                <input
                  type="number"
                  className="border rounded px-2 py-1 w-full"
                  value={String(field.minlength ?? '')}
                  onChange={e => handleChange({ minlength: e.target.value ? Number(e.target.value) : undefined })}
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 mb-1">Max length</label>
                <input
                  type="number"
                  className="border rounded px-2 py-1 w-full"
                  value={String(field.maxlength ?? '')}
                  onChange={e => handleChange({ maxlength: e.target.value ? Number(e.target.value) : undefined })}
                />
              </div>
              <div>
                <label className="block text-[11px] text-slate-500 mb-1">Pattern (regex)</label>
                <input
                  className="border rounded px-2 py-1 w-full"
                  value={field.pattern || ''}
                  onChange={e => handleChange({ pattern: e.target.value || undefined })}
                />
              </div>
            </div>
          </>
        )}

      {/* Header-specific fields */}
      {field.type === 'header' && (
        <div>
          <label className="block text-[11px] text-slate-500 mb-1">Header Text</label>
          <input
            className="border rounded px-2 py-1 w-full"
            value={field.label || ''}
            onChange={e => handleChange({ label: e.target.value })}
          />
        </div>
      )}

      {/* Alert-specific fields */}
      {field.type === 'alert' && (
        <>
          <div>
            <label className="block text-[11px] text-slate-500 mb-1">Message</label>
            <input
              className="border rounded px-2 py-1 w-full"
              value={(field as any).text || ''}
              onChange={e => handleChange({ text: e.target.value } as any)}
            />
          </div>
          <div>
            <label className="block text-[11px] text-slate-500 mb-1">Type</label>
            <select
              className="border rounded px-2 py-1 w-full"
              value={(field as any).alertType || 'info'}
              onChange={e => handleChange({ alertType: e.target.value } as any)}
            >
              <option value="info">Info</option>
              <option value="success">Success</option>
              <option value="warning">Warning</option>
              <option value="danger">Danger</option>
            </select>
          </div>
        </>
      )}

      {/* Select-specific fields */}
      {field.type === 'select' && (
        <div>
          <label className="block text-[11px] text-slate-500 mb-1">Options (value=label)</label>
          <textarea
            className="border rounded px-2 py-1 w-full h-20"
            value={(field.options || []).map(o => `${o.value}=${o.label}`).join('\n')}
            onChange={e => {
              const lines = e.target.value.split(/\r?\n/).filter(Boolean)
              const options = lines.map(line => {
                const [value, ...rest] = line.split('=')
                return { value, label: rest.join('=') || value }
              })
              handleChange({ options })
            }}
          />
        </div>
      )}

      {/* Radio-specific fields */}
      {field.type === 'radio' && (
        <div>
          <label className="block text-[11px] text-slate-500 mb-1">Radio Options (value=label)</label>
          <textarea
            className="border rounded px-2 py-1 w-full h-20"
            value={(field.options || []).map(o => `${o.value}=${o.label}`).join('\n')}
            onChange={e => {
              const lines = e.target.value.split(/\r?\n/).filter(Boolean)
              const options = lines.map(line => {
                const [value, ...rest] = line.split('=')
                return { value, label: rest.join('=') || value }
              })
              handleChange({ options })
            }}
          />
        </div>
      )}

      {/* Code-specific fields */}
      {field.type === 'code' && (
        <div className="grid grid-cols-2 gap-2">
          <div>
            <label htmlFor={`code_language_${fieldIndex}`} className="block text-[11px] text-slate-500 mb-1">
              Language
            </label>
            <select
              id={`code_language_${fieldIndex}`}
              className="border rounded px-2 py-1 w-full"
              value={field.language || 'text'}
              onChange={e => handleChange({ language: e.target.value as FormField['language'] })}
            >
              <option value="text">Text</option>
              <option value="sql">SQL</option>
              <option value="json">JSON</option>
              <option value="python">Python</option>
            </select>
          </div>
          <div>
            <label htmlFor={`code_rows_${fieldIndex}`} className="block text-[11px] text-slate-500 mb-1">
              Rows
            </label>
            <input
              id={`code_rows_${fieldIndex}`}
              type="number"
              className="border rounded px-2 py-1 w-full"
              value={String(field.rows ?? '')}
              onChange={e => handleChange({ rows: e.target.value ? Number(e.target.value) : undefined })}
              min="2"
              max="60"
              placeholder="10"
            />
          </div>
        </div>
      )}

      {/* Multi-select (select and model_select) */}
      {(field.type === 'select' || field.type === 'model_select') && (
        <div className="flex items-center gap-2">
          <input
            id={`multiple_${fieldIndex}`}
            type="checkbox"
            className="h-4 w-4"
            checked={!!field.multiple}
            onChange={e => handleChange({ multiple: e.target.checked || undefined })}
          />
          <label htmlFor={`multiple_${fieldIndex}`} className="text-sm">
            Allow several values (saved as a list)
          </label>
        </div>
      )}

      {/* Model Select-specific fields */}
      {field.type === 'model_select' && (
        <>
          <div>
            <label className="block text-[11px] text-slate-500 mb-1">Lookup Source</label>
            {loadingLookupSources ? (
              <div className="text-xs text-slate-400 px-2 py-1">Loading lookup sources...</div>
            ) : lookupSources.length > 0 ? (
              <select
                className="border rounded px-2 py-1 w-full text-sm"
                value={field.lookup_source || ''}
                onChange={e => {
                  const lookupSource = e.target.value
                  handleChange({ lookup_source: lookupSource })
                }}
              >
                <option value="">Select a lookup source...</option>
                {lookupSources.map(source => (
                  <option key={source.code} value={source.code}>
                    {source.code}
                    {source.description ? ` - ${source.description}` : ''}
                  </option>
                ))}
              </select>
            ) : (
              <input
                className="border rounded px-2 py-1 w-full"
                value={field.lookup_source || ''}
                onChange={e => handleChange({ lookup_source: e.target.value })}
                placeholder="Lookup source code"
              />
            )}
          </div>
          {field.lookup_source && renderLookupParamsEditor()}
          <div>
            <label className="block text-[11px] text-slate-500 mb-1">Limit (max options)</label>
            <input
              type="number"
              className="border rounded px-2 py-1 w-full"
              value={String(field.model_select_limit ?? 100)}
              onChange={e => handleChange({ model_select_limit: e.target.value ? Number(e.target.value) : 100 })}
              min="1"
              max="1000"
              placeholder="100"
            />
          </div>
        </>
      )}

      {/* Autocomplete-specific fields */}
      {field.type === 'autocomplete' && (
        <>
          <div>
            <label className="block text-[11px] text-slate-500 mb-1">Lookup Source</label>
            {loadingLookupSources ? (
              <div className="text-xs text-slate-400 px-2 py-1">Loading lookup sources...</div>
            ) : lookupSources.length > 0 ? (
              <select
                className="border rounded px-2 py-1 w-full text-sm"
                value={field.lookup_source || ''}
                onChange={e => {
                  const lookupSource = e.target.value
                  handleChange({ lookup_source: lookupSource })
                }}
              >
                <option value="">Select a lookup source...</option>
                {lookupSources.map(source => (
                  <option key={source.code} value={source.code}>
                    {source.code}
                    {source.description ? ` - ${source.description}` : ''}
                  </option>
                ))}
              </select>
            ) : (
              <input
                className="border rounded px-2 py-1 w-full"
                value={field.lookup_source || ''}
                onChange={e => handleChange({ lookup_source: e.target.value })}
                placeholder="Lookup source code"
              />
            )}
          </div>
          {field.lookup_source && renderLookupParamsEditor()}
          <div className="flex items-center gap-2">
            <input
              id={`auto_show_id_${fieldIndex}`}
              type="checkbox"
              className="h-4 w-4"
              checked={!!(field as any).autocomplete_show_id}
              onChange={e => handleChange({ autocomplete_show_id: e.target.checked } as any)}
            />
            <label htmlFor={`auto_show_id_${fieldIndex}`} className="text-sm">
              Show ID in suggestions (e.g. "1234 - Blue lamp")
            </label>
          </div>
        </>
      )}

      {/* Button-specific fields */}
      {field.type === 'button' &&
        (() => {
          const effectiveAction = getEffectiveButtonAction()
          const navigate = effectiveAction?.on_success?.navigate
          const successRefresh = effectiveAction?.on_success?.refresh || 'none'

          return (
            <>
              <div>
                <label className="block text-[11px] text-slate-500 mb-1">Button Label</label>
                <input
                  className="border rounded px-2 py-1 w-full"
                  value={field.button_label || ''}
                  onChange={e => handleChange({ button_label: e.target.value })}
                />
              </div>
              {!effectiveAction || effectiveAction.type === 'sql' ? (
                <div>
                  <label className="block text-[11px] text-slate-500 mb-1">Action SQL</label>
                  <SqlEditor
                    value={effectiveAction?.sql || ''}
                    onChange={sql => updateButtonAction({ sql })}
                    placeholder="INSERT INTO table (col1, col2) VALUES (:field1, :field2)"
                  />
                </div>
              ) : (
                <div className="rounded border border-slate-200 bg-slate-50 p-2 text-xs text-slate-600">
                  Action: {effectiveAction.type}. Edit its configuration in the JSON tab.
                </div>
              )}
              <div>
                <label className="block text-[11px] text-slate-500 mb-1">Confirm Message (optional)</label>
                <input
                  className="border rounded px-2 py-1 w-full"
                  value={
                    typeof effectiveAction?.confirm === 'string'
                      ? effectiveAction.confirm
                      : (effectiveAction?.confirm as any)?.message || ''
                  }
                  onChange={e => {
                    const value = e.target.value
                    updateButtonAction({ confirm: value ? value : undefined })
                  }}
                  placeholder="Ask the user to confirm before running"
                />
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="block text-[11px] text-slate-500 mb-1">Success Message</label>
                  <input
                    className="border rounded px-2 py-1 w-full"
                    value={effectiveAction?.on_success?.message || ''}
                    onChange={e => updateButtonSuccess({ message: e.target.value || undefined })}
                    placeholder="Optional user message"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-slate-500 mb-1">Refresh</label>
                  <select
                    className="border rounded px-2 py-1 w-full"
                    value={successRefresh}
                    onChange={e => updateButtonSuccess({ refresh: e.target.value })}
                  >
                    <option value="none">None</option>
                    <option value="page">Page</option>
                    <option value="close_and_refresh">Close overlay and refresh</option>
                  </select>
                </div>
              </div>
              <SuccessDialogFields
                id={`success_dialog_${fieldIndex}`}
                success={effectiveAction?.on_success}
                onChange={updateButtonSuccess}
              />
              <div className="mt-3">
                <div className="text-[11px] text-slate-500 mb-1">On success navigate (optional)</div>
                <LinkMappingEditor
                  value={
                    {
                      link_page: navigate?.page,
                      parameters: (navigate?.params as any) || {},
                      open_mode: navigate?.open_mode || 'direct',
                    } as any
                  }
                  onChange={(next: any) => {
                    if (!next || typeof next === 'string' || !next.link_page) {
                      const nextSuccess = { ...(effectiveAction?.on_success || {}) }
                      delete (nextSuccess as any).navigate
                      updateButtonAction({ on_success: nextSuccess })
                      return
                    }
                    updateButtonSuccess({
                      navigate: {
                        page: next.link_page,
                        params: next.parameters || {},
                        open_mode: next.open_mode || 'direct',
                      },
                    })
                  }}
                  pages={pages}
                  folders={folders}
                  loading={false}
                  onLoadParams={async (targetPage: string) => {
                    try {
                      const cfg = await getPageConfig(targetPage)
                      const targetParams = Object.keys((cfg as any)?.config?.parameters || {})
                      const existingMappings = (navigate?.params as any) || {}
                      const newMappings: Record<string, { type: string; value: string }> = {}

                      // Only keep parameters that exist on the target page
                      targetParams.forEach(p => {
                        newMappings[p] = existingMappings[p] || { type: 'literal', value: '' }
                      })

                      updateButtonSuccess({
                        navigate: {
                          page: targetPage,
                          params: newMappings,
                          open_mode: navigate?.open_mode || 'direct',
                        },
                      })
                    } catch {}
                  }}
                  showOpenMode={true}
                  mappingOptions={[
                    { type: 'form_field', label: 'Form field', inputPlaceholder: 'Field name' },
                    { type: 'url_param', label: 'Page URL param', inputPlaceholder: 'Param name' },
                    { type: 'action_result', label: 'Action result value', inputPlaceholder: 'Result key' },
                    { type: 'literal', label: 'Literal', inputPlaceholder: 'Value' },
                  ]}
                />
              </div>
            </>
          )
        })()}

      {field.type === 'file' && (
        <div>
          <label className="block text-[11px] text-slate-500 mb-1">Kinds of file</label>
          <input
            className="border rounded px-2 py-1 w-full"
            value={field.accept || ''}
            onChange={e => handleChange({ accept: e.target.value })}
            placeholder=".xlsx,.csv"
          />
        </div>
      )}

      {/* Auto-populate from Load SQL (never for passwords; images read another field) */}
      {!['header', 'alert', 'button', 'password', 'image', 'label_preview', 'file'].includes(field.type) && (
        <div>
          <label className="block text-[11px] text-slate-500 mb-1">Auto-populate Column (from Load SQL)</label>
          {Array.isArray(loadSqlColumns) && loadSqlColumns.length > 0 ? (
            <select
              className="border rounded px-2 py-1 w-full"
              value={field.autoPopulateColumn || ''}
              onChange={e => handleChange({ autoPopulateColumn: e.target.value })}
            >
              <option value="">Select a column…</option>
              {loadSqlColumns.map(c => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          ) : (
            <input
              className="border rounded px-2 py-1 w-full"
              value={field.autoPopulateColumn || ''}
              onChange={e => handleChange({ autoPopulateColumn: e.target.value })}
              placeholder="Enter column name"
            />
          )}
        </div>
      )}

      {/* Universal controls */}
      <div className="flex items-center justify-between mt-2">
        <button className="p-1 text-slate-600 border rounded" aria-label="Move up" onClick={() => onMoveField(-1)}>
          <ChevronUp className="h-4 w-4" />
        </button>
        <button className="p-1 text-slate-600 border rounded" aria-label="Move down" onClick={() => onMoveField(1)}>
          <ChevronDown className="h-4 w-4" />
        </button>
        <button className="text-red-600 hover:text-red-700" onClick={onDeleteField} title="Delete field">
          <Trash2 className="h-4 w-4" />
        </button>
      </div>
    </div>
  )
}
