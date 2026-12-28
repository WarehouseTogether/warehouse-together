import { confirmDialog } from '../lib/dialogs'
import { FormAutocomplete } from '../components/core/FormAutocomplete'
import { DelayedLoading } from '../components/core/DelayedLoading'
import { usePageLoading } from '../components/core/PageLoadingContext'
import { behaviorState, type ConditionalBehavior, type RecordContext } from '../lib/pageConditions'
import React, { useEffect, useId, useMemo, useRef, useState } from 'react'
import {
  executePageButtonAction,
  fetchLookupOptions,
  getPageConfig,
  loadFormData,
  type ButtonActionConfig,
  type FormLoadResponse,
  type ModelOption,
  type PageConfig,
  type PageButtonActionResponse,
} from '../lib/api'
import { HttpError } from '../lib/http'
import { ErrorDisplay } from '../components/core/ErrorDisplay'
import { buildPageHash, preparePageParams, VIEW_NONE_VALUE } from '../lib/linkBuilder'
import { resolveConfiguredDateBoundary, validateConfiguredForm } from '../lib/formValidation'
import { fieldDefault } from '../lib/dateWords'
import { resolveFormElementLayout, resolveFormLayout, type FormElementLayout } from '../lib/formLayout'
import { getButtonTextColour } from '../lib/buttonStyle'
import { usePageSystem } from '../providers/PageSystemContext'
import { readFile } from '../lib/download'
import { renderMessageTemplate, showActionMessage } from '../lib/actionMessage'
import { zplMedia } from '../lib/zplMedia'
import SqlEditor, { type CodeLanguage } from './editor/components/SqlEditor'
import { safeImageUrl } from '../lib/safeUrl'

import LayoutDesigner, { type LayoutEditing } from '../components/LayoutDesigner'

type DynamicFormProps = {
  layoutEditing?: LayoutEditing
  resolvedConfig?: PageConfig | null
  pageName: string
  urlParams?: URLSearchParams
  onParamsChange?: (params: URLSearchParams) => void
  onConfigLoaded?: (config: PageConfig) => void
  configOverride?: PageConfig | null
  refreshToken?: number
  onActionSuccess?: (response: PageButtonActionResponse) => boolean | void
  /** Set when this form is a section of a record page. */
  record?: RecordContext
  fieldLayout?: 'standard' | 'stacked'
  fullWidth?: boolean
}

type FormField = ConditionalBehavior & {
  type: string
  name?: string
  label?: string
  required?: boolean
  readOnly?: boolean
  placeholder?: string
  /** `file` fields: the endings to offer, such as ".xlsx,.csv", and the largest size. */
  accept?: string
  max_size_mb?: number
  defaultValue?: string | number | boolean | Array<string | number>
  minlength?: number
  maxlength?: number
  min?: number | string
  max?: number | string
  step?: number | string
  pattern?: string
  layout?: FormElementLayout
  options?: Array<{ value: string; label: string }>
  lookup_source?: string
  lookup_params?: Record<string, string>
  // Autocomplete options
  autocomplete_show_id?: boolean
  // Model select options
  model_select_limit?: number
  // select / model_select: the value is an array of option values
  multiple?: boolean
  // code fields
  language?: CodeLanguage
  rows?: number
  // a short explanation shown under the field
  help?: string
  // image fields: the form field holding the image URL
  source_field?: string
  media_field?: string
}

const isSearchableModelSelect = (f: FormField) => f.type === 'model_select' && !!f.lookup_source

type ButtonField = ConditionalBehavior & {
  type: 'button'
  id?: string
  _id?: string
  name?: string
  button_label?: string
  colour?: string
  action?: ButtonActionConfig
  layout?: FormElementLayout
}

type FormLoadError = {
  message: string
  status?: number
  data?: unknown
}

const isEmptyFormValue = (value: any): boolean => value === undefined || value === null || String(value) === ''

const isMultiSelect = (f: FormField) => !!f.multiple && (f.type === 'select' || f.type === 'model_select')

/** A multi-select's value as a list (the server sends a list; be lenient with a scalar). */
const multiValues = (value: unknown): Array<string | number> =>
  Array.isArray(value) ? value : isEmptyFormValue(value) ? [] : [value as string | number]

const refreshVisibleDataTables = () => {
  const refresh = (window as any).refreshAllDataTables
  if (typeof refresh === 'function') refresh()
}

const fieldWrapClass = 'grid h-fit gap-1 sm:grid-cols-[11rem_minmax(0,1fr)] sm:items-start sm:gap-x-4'
const ZplPreview = React.lazy(() => import('./ZplPreview'))

const labelClass = 'text-sm font-semibold text-slate-700 sm:pt-1.5'
const helperTextClass = 'text-[11px] leading-4 text-slate-500 sm:col-start-1'
const errorTextClass = 'text-xs text-red-600 sm:col-start-2'
const inputBaseClass =
  'w-full max-w-2xl rounded-md border px-2.5 py-1.5 text-sm leading-5 shadow-sm transition-colors focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500'
const checkboxClass = 'h-4 w-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500'
const selectIndicatorClass =
  "appearance-none bg-no-repeat bg-[right_0.625rem_center] bg-[length:0.875rem_0.875rem] pr-8 [background-image:url('data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20fill%3D%22none%22%20viewBox%3D%220%200%2020%2020%22%3E%3Cpath%20stroke%3D%22%236b7280%22%20stroke-linecap%3D%22round%22%20stroke-linejoin%3D%22round%22%20stroke-width%3D%221.5%22%20d%3D%22m6%208%204%204%204-4%22%2F%3E%3C%2Fsvg%3E')]"

const controlClass = (hasError?: boolean, readOnly?: boolean) =>
  [
    inputBaseClass,
    hasError ? 'border-red-400' : 'border-slate-300',
    readOnly ? 'bg-slate-50 text-slate-500 cursor-not-allowed' : 'bg-white text-slate-900',
  ].join(' ')

const selectClass = (hasError?: boolean, readOnly?: boolean) =>
  [controlClass(hasError, readOnly), selectIndicatorClass].join(' ')

export default function DynamicForm({
  pageName,
  urlParams,
  onParamsChange,
  onConfigLoaded,
  configOverride,
  layoutEditing,
  resolvedConfig,
  refreshToken,
  onActionSuccess,
  fieldLayout = 'standard',
  fullWidth = false,
  record,
}: DynamicFormProps) {
  const { closeAllOverlays, showFlash } = usePageSystem()
  const reactFormId = useId()
  const formInstanceId = useMemo(
    () =>
      `form-${pageName}-${reactFormId}`
        .toLowerCase()
        .replace(/[^a-z0-9_-]+/g, '-')
        .replace(/^-+|-+$/g, ''),
    [pageName, reactFormId]
  )
  const [pageConfig, setPageConfig] = useState<PageConfig | null>(null)
  const [values, setValues] = useState<Record<string, any>>({})
  const [errors, setErrors] = useState<Record<string, string>>({})
  // Names typed into a search box that match no single record.
  const unmatchedText = useRef<Record<string, string>>({})
  // Fields still looking up what was typed, and the button waiting for them.
  const [searchingFields, setSearchingFields] = useState<Record<string, boolean>>({})
  const [waitingAction, setWaitingAction] = useState<string | null>(null)
  const doSubmitRef = useRef<(actionId: string) => void>(() => {})
  useEffect(() => {
    if (!waitingAction || Object.values(searchingFields).some(Boolean)) return
    setWaitingAction(null)
    doSubmitRef.current(waitingAction)
  }, [waitingAction, searchingFields])
  const [loading, setLoading] = useState<boolean>(true)
  const [valuesLoading, setValuesLoading] = useState(true)
  const [submitting, setSubmitting] = useState<boolean>(false)
  const [loadError, setLoadError] = useState<FormLoadError | null>(null)
  usePageLoading(!loadError && (loading || valuesLoading))
  const [autoDisplay, setAutoDisplay] = useState<Record<string, string>>({})
  const modelSelectContexts = useRef<Record<string, string>>({})
  const rootRef = useRef<HTMLDivElement | null>(null)
  const [modelSelectOptions, setModelSelectOptions] = useState<Record<string, ModelOption[]>>({})
  const [modelSelectErrors, setModelSelectErrors] = useState<Record<string, boolean>>({})
  const [actionRefreshToken, setActionRefreshToken] = useState(0)

  // Load page configuration
  useEffect(() => {
    let mounted = true
    const run = async () => {
      setLoading(true)
      try {
        const cfg = resolvedConfig || (await getPageConfig(pageName, urlParams))
        if (!mounted) return
        setLoadError(null)
        setPageConfig(configOverride || cfg)
        onConfigLoaded?.(cfg)
      } catch (e: any) {
        if (e instanceof HttpError) {
          setLoadError({ message: e.message, status: e.status, data: e.data })
        } else {
          setLoadError({ message: e?.message || 'Failed to load form config' })
        }
      } finally {
        setLoading(false)
      }
    }
    run()
    return () => {
      mounted = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pageName, urlParams, refreshToken, configOverride, resolvedConfig?.previewDraftId])

  // Load initial form values via load_sql
  useEffect(() => {
    let mounted = true
    const run = async () => {
      if (!pageConfig) return
      try {
        setValuesLoading(true)
        setLoadError(null)
        // Always use fresh URL parameters by reading current location if not provided
        const liveParams = new URLSearchParams(urlParams ?? (window.location.hash.split('?')[1] || ''))
        liveParams.delete('_preview_draft')
        if (pageConfig.previewDraftId) liveParams.set('_preview_draft', String(pageConfig.previewDraftId))
        const resp: FormLoadResponse = await loadFormData(pageName, liveParams)
        if (!mounted) return
        const initial = resp.values || {}
        // Apply configured defaults only when the load query did not provide a
        // value, then auto-generate any remaining empty GUID fields.
        try {
          const s4 = () =>
            Math.floor((1 + Math.random()) * 0x10000)
              .toString(16)
              .slice(1)
          const gen = () => `${s4()}${s4()}-${s4()}-${s4()}-${s4()}-${s4()}${s4()}${s4()}`
          const struct = (pageConfig?.config?.form_structure || []) as any[]
          struct.forEach(ff => {
            if (
              ff &&
              ff.name &&
              (initial[ff.name] === undefined || initial[ff.name] === null) &&
              ff.defaultValue !== undefined
            ) {
              initial[ff.name] = fieldDefault(ff)
            }
            if (ff && ff.type === 'guid' && ff.name && !initial[ff.name]) {
              initial[ff.name] = gen()
            }
          })
        } catch {}
        // A record load establishes a new baseline. Its saved selections must
        // not be mistaken for user changes to a dependent lookup's context.
        modelSelectContexts.current = {}
        setValues(initial)
        // Pre-fill display texts for autocomplete fields
        if (resp.autocomplete_texts && typeof resp.autocomplete_texts === 'object') {
          setAutoDisplay(resp.autocomplete_texts as Record<string, string>)
        }
      } catch (e: any) {
        if (!mounted) return
        if (e instanceof HttpError) {
          setLoadError({ message: e.message, status: e.status, data: e.data })
        } else {
          setLoadError({ message: e?.message || 'Failed to load form data' })
        }
      } finally {
        if (mounted) setValuesLoading(false)
      }
    }
    run()
    return () => {
      mounted = false
    }
  }, [actionRefreshToken, pageConfig, pageName, urlParams])

  // Layout-only saves must not rerun load_sql or reset the values the operator entered.
  const layoutPage = configOverride || resolvedConfig || pageConfig
  const structure: Array<FormField | ButtonField> = useMemo(() => {
    try {
      return (layoutPage?.config?.form_structure || []) as Array<FormField | ButtonField>
    } catch {
      return []
    }
  }, [layoutPage])

  const conditionContext = { form: values, params: Object.fromEntries(urlParams || []), record: record?.row }

  const formLayout = useMemo(() => resolveFormLayout(layoutPage?.config?.form_layout), [layoutPage])
  const labelsAreStacked = fieldLayout === 'stacked' || formLayout.labelPosition === 'top'
  const activeFieldWrapClass = labelsAreStacked ? 'grid h-fit gap-1' : fieldWrapClass
  const activeLabelClass = labelsAreStacked ? 'text-sm font-semibold text-slate-700' : labelClass
  // A floated legend is laid out beside its choices like any other label.
  const activeLegendClass = labelsAreStacked ? activeLabelClass : `${activeLabelClass} float-left`
  const activeHelperTextClass = labelsAreStacked ? 'text-[11px] leading-4 text-slate-500' : helperTextClass
  const activeErrorTextClass = labelsAreStacked ? 'text-xs text-red-600' : errorTextClass
  const fieldHelpClass = labelsAreStacked ? 'text-xs text-slate-500' : 'text-xs text-slate-500 sm:col-start-2'
  // Take back the room a message uses, but only when it is directly above the button.
  const lastField = [...(structure as FormField[])].reverse().find(f => f.type !== 'button' && f.type !== 'hidden')
  const hasCompactButtonRow = labelsAreStacked && !!lastField?.name && !!errors[lastField.name]
  const buttonWrapClass = labelsAreStacked
    ? `pt-1 ${hasCompactButtonRow ? '-mt-4 md:-mt-5' : ''}`.trim()
    : 'pt-1 sm:pl-48'
  const autocompleteMenuClass = labelsAreStacked
    ? 'absolute left-0 top-full z-20 mt-1 max-h-56 w-full max-w-2xl overflow-auto rounded-md border border-slate-200 bg-white shadow-lg'
    : 'absolute left-0 top-full z-20 mt-1 max-h-56 w-full max-w-2xl overflow-auto rounded-md border border-slate-200 bg-white shadow-lg sm:left-[12rem]'
  const getModelSelectOptionsKey = (field: FormField) =>
    [field.lookup_source || '', JSON.stringify(getLookupParams(field)), String(field.model_select_limit || 100)].join(
      ':'
    )

  const getLookupParams = (field: FormField) => {
    const mappings = field.lookup_params || {}
    const params: Record<string, string | number | boolean> = {}
    Object.entries(mappings).forEach(([paramName, fieldName]) => {
      if (!paramName || !fieldName) return
      if (fieldName.startsWith('url:')) {
        const urlName = fieldName.slice(4)
        const rawValue = (urlParams ?? new URLSearchParams(window.location.hash.split('?')[1] || '')).get(urlName)
        if (rawValue !== null) params[paramName] = rawValue
        return
      }
      const value = values[fieldName]
      if (value !== undefined && value !== null) params[paramName] = value
    })
    return params
  }

  // A saved value outside the first options page remains valid until the user
  // changes the context that determines eligibility (for example its owner).
  useEffect(() => {
    if (valuesLoading) return
    const fieldsToClear: string[] = []
    structure.forEach(field => {
      const f = field as FormField
      if (f.type !== 'model_select' || !f.name || !f.lookup_source || !f.lookup_params) return
      const contextKey = JSON.stringify([f.lookup_source, getLookupParams(f)])
      const previous = modelSelectContexts.current[f.name]
      modelSelectContexts.current[f.name] = contextKey
      if (
        previous !== undefined &&
        previous !== contextKey &&
        !f.readOnly &&
        !behaviorState(f, conditionContext).disabled
      ) {
        fieldsToClear.push(f.name)
      }
    })
    if (fieldsToClear.length) {
      setValues(previous => {
        const next = { ...previous }
        fieldsToClear.forEach(name => {
          const cleared = structure.find(field => field.name === name) as FormField | undefined
          next[name] = cleared && isMultiSelect(cleared) ? [] : ''
        })
        return next
      })
      setAutoDisplay(previous => {
        const next = { ...previous }
        fieldsToClear.forEach(name => {
          delete next[name]
        })
        return next
      })
    }
  }, [structure, values, valuesLoading, urlParams])

  // Load model_select options when structure changes
  useEffect(() => {
    let mounted = true
    const loadOptions = async () => {
      const optionsToLoad: Record<string, Promise<any>> = {}
      structure.forEach(field => {
        const f = field as FormField
        if ((f.type === 'model_select' || f.type === 'autocomplete') && f.lookup_source && f.name) {
          const key = getModelSelectOptionsKey(f)
          if (!modelSelectOptions[key] && !modelSelectErrors[key]) {
            optionsToLoad[key] = fetchLookupOptions(f.lookup_source, {
              limit: f.model_select_limit || 100,
              params: getLookupParams(f),
            })
          }
        }
      })

      if (Object.keys(optionsToLoad).length > 0) {
        try {
          const keys = Object.keys(optionsToLoad)
          const results = await Promise.allSettled(Object.values(optionsToLoad))
          if (!mounted) return
          const newOptions: Record<string, ModelOption[]> = {}
          const failures: Record<string, boolean> = {}
          results.forEach((result, index) => {
            if (result.status === 'fulfilled') newOptions[keys[index]] = result.value.options
            else failures[keys[index]] = true
          })
          setModelSelectOptions(prev => ({ ...prev, ...newOptions }))
          setModelSelectErrors(prev => ({ ...prev, ...failures }))
        } catch (error) {
          console.error('Failed to load model select options:', error)
        }
      }
    }
    loadOptions()
    return () => {
      mounted = false
    }
  }, [structure, modelSelectOptions, modelSelectErrors, values, urlParams])

  // Title is shown in the app header; suppress local duplicate

  const handleChange = (name: string, value: any) => {
    setValues(v => ({ ...v, [name]: value }))
    setErrors(current => {
      if (!current[name]) return current
      const next = { ...current }
      delete next[name]
      return next
    })
  }

  useEffect(() => {
    if (!structure.length) return

    setValues(prev => {
      const next = { ...prev }
      let changed = false

      structure.forEach(field => {
        const f = field as FormField
        if (!f.name || !f.required || !isEmptyFormValue(next[f.name])) return

        if (f.type === 'select' && Array.isArray(f.options) && f.options.length === 1) {
          next[f.name] = isMultiSelect(f) ? [f.options[0].value] : f.options[0].value
          changed = true
          return
        }

        if (f.type === 'model_select' && (!isSearchableModelSelect(f) || f.readOnly) && !!f.lookup_source) {
          const optionsKey = getModelSelectOptionsKey(f)
          const options = modelSelectOptions[optionsKey]
          if (options && options.length === 1) {
            next[f.name] = isMultiSelect(f) ? [options[0].value] : options[0].value
            changed = true
          }
        }
      })

      return changed ? next : prev
    })
  }, [structure, modelSelectOptions, values])

  const getButtonActionId = (button: ButtonField, index?: number): string | null => {
    return button.id || null
  }

  const getButtonConfig = (buttonId: string): ButtonField | null => {
    return (
      (structure.find((field, index) => {
        if ((field as any).type !== 'button') return false
        return getButtonActionId(field as ButtonField, index) === buttonId
      }) as ButtonField | undefined) || null
    )
  }

  const getConfirmMessage = (button: ButtonField | null): string | null => {
    const confirm = button?.action?.confirm
    if (typeof confirm === 'string' && confirm.trim()) return confirm
    if (
      confirm &&
      typeof confirm === 'object' &&
      typeof (confirm as any).message === 'string' &&
      (confirm as any).message.trim()
    ) {
      return (confirm as any).message
    }
    return null
  }

  const handleActionNavigation = (button: ButtonField | null, resp: PageButtonActionResponse) => {
    if (!resp.navigate?.page) return false

    const params = new URLSearchParams()
    Object.entries(resp.navigate.params || {}).forEach(([key, value]) => {
      if (value === undefined || value === null) return
      if (typeof value === 'object') {
        params.set(key, JSON.stringify(value))
        return
      }
      params.set(key, String(value))
    })

    const openMode = String(resp.navigate.open_mode || 'direct').toLowerCase()
    const isAppRoute = resp.navigate.page.startsWith('#')
    if (!isAppRoute && (openMode === 'modal' || openMode === 'side')) {
      const node = rootRef.current?.closest('[data-overlay-id]') as HTMLElement | null
      const parentOverlayId = node?.getAttribute('data-overlay-id') || null
      ;(window as any).postMessage(
        {
          type: 'embedded:open_overlay',
          overlayId: parentOverlayId,
          mode: openMode,
          title: button?.button_label || resp.navigate.page,
          page: resp.navigate.page,
          params: preparePageParams(params, { defaultView: VIEW_NONE_VALUE, showViews: false }).toString(),
        },
        '*'
      )
      return true
    }

    const href = buildPageHash(resp.navigate.page, params, { defaultView: VIEW_NONE_VALUE })
    if (href === '#') return false
    // The next page opens underneath, so a form in a pop-up must not stay on top of it.
    if (rootRef.current?.closest('[data-overlay-id]')) closeAllOverlays()
    window.location.hash = href
    return true
  }

  const doSubmit = async (actionId: string) => {
    const actionBtn = getButtonConfig(actionId)
    if (
      !actionBtn ||
      !behaviorState(actionBtn, conditionContext).visible ||
      behaviorState(actionBtn, conditionContext).disabled
    )
      return
    if (actionBtn?.action?.type !== 'navigate' && Object.values(searchingFields).some(Boolean)) {
      setWaitingAction(actionId)
      return
    }
    const clientErrors =
      actionBtn?.action?.type === 'navigate'
        ? {}
        : validateConfiguredForm(structure as FormField[], values, new Date(), conditionContext)
    if (actionBtn?.action?.type !== 'navigate') {
      ;(structure as FormField[]).forEach(f => {
        const typed = f.name && unmatchedText.current[f.name]
        if (typed) clientErrors[f.name!] = `“${typed}” does not match one choice. Choose from the list.`
      })
    }
    if (Object.keys(clientErrors).length > 0) {
      setErrors(clientErrors)
      showFlash('Please correct the highlighted fields.', 'error')
      return
    }

    const confirmTemplate = getConfirmMessage(actionBtn)
    const confirmMessage = confirmTemplate ? renderMessageTemplate(confirmTemplate, conditionContext) : null
    if (
      confirmMessage &&
      !(await confirmDialog(confirmMessage, {
        title: actionBtn.button_label || 'Confirm action',
        confirmLabel: actionBtn.button_label || 'Confirm',
      }))
    ) {
      return
    }

    try {
      setSubmitting(true)
      const payloadValues: Record<string, any> = { ...values }
      const resp: PageButtonActionResponse = await executePageButtonAction(
        pageName,
        actionId,
        { form_data: payloadValues, ...(record && { record: { page: record.page, params: record.params } }) },
        urlParams
      )
      const buildSubmitMessage = (base: string, details?: string, errorId?: string) => {
        let msg = base
        if (errorId) {
          msg += `\n\nReference: ${errorId}`
        }
        if (details) {
          msg += `\n\n${details}`
        }
        return msg
      }
      if (resp.errors && Object.keys(resp.errors).length > 0) {
        setErrors(resp.errors)
        showFlash(
          resp.error
            ? buildSubmitMessage(resp.error, resp.details, resp.error_id)
            : 'Please correct the highlighted fields.',
          'error'
        )
        return
      }
      if (resp.error) {
        setErrors({})
        showFlash(buildSubmitMessage(resp.error, resp.details, resp.error_id), 'error')
        return
      }
      setErrors({})
      if (actionBtn?.action?.type !== 'navigate') {
        // A dialog message waits for the user to close it before the form
        // refreshes, closes or navigates.
        await showActionMessage(resp, showFlash, { fallback: 'Saved', title: actionBtn?.button_label })
      }
      if (onActionSuccess?.(resp) === true) {
        // Compositors such as workbenches refresh their own children. If the
        // compositor is itself inside an overlay, also refresh its parent
        // tables through the shared provider.
        if (rootRef.current?.closest('[data-overlay-mode]')) {
          refreshVisibleDataTables()
        }
        return
      }
      const inOverlay = !!rootRef.current?.closest('[data-overlay-mode]')
      if (inOverlay && resp.refresh === 'close_and_refresh') {
        // Find closest overlay id to target the correct parent (supports nested overlays)
        const node = rootRef.current?.closest('[data-overlay-id]') as HTMLElement | null
        const overlayId = node?.getAttribute('data-overlay-id') || null
        // Signal parent to refresh and close
        ;(window as any).postMessage({ type: 'embedded:close_and_refresh', overlayId }, '*')
        return
      }

      // Successful form actions can change a table even when their page
      // config does not declare an explicit refresh mode. Refresh the data in
      // place; the table's URL-backed state remains unchanged.
      refreshVisibleDataTables()

      if (handleActionNavigation(actionBtn, resp)) {
        return
      }
      if (resp.redirect_url) {
        const url = new URL(resp.redirect_url, window.location.origin)
        const targetPage = url.pathname.split('/').filter(Boolean).pop() || ''
        const hashParams = new URLSearchParams(url.search)
        window.location.hash = buildPageHash(targetPage, hashParams, { defaultView: VIEW_NONE_VALUE })
        return
      }
      // An overlay closes above; a standalone form must reload its own values.
      if (resp.refresh === 'page' || resp.refresh === 'table' || resp.refresh === 'close_and_refresh') {
        setActionRefreshToken(prev => prev + 1)
      }
    } catch (e: any) {
      // Extract detailed error message if available (e.g., from database errors)
      let errorMessage = e?.message || 'Submit failed'
      if (e?.data?.error_id) {
        errorMessage += `\n\nReference: ${e.data.error_id}`
      }
      if (e?.data?.details) {
        errorMessage += '\n\n' + e.data.details
      }
      showFlash(errorMessage, 'error')
    } finally {
      setSubmitting(false)
    }
  }

  doSubmitRef.current = doSubmit

  if (loadError) {
    return (
      <ErrorDisplay
        title="Error loading form"
        message={loadError.message}
        details={
          loadError.status != null || loadError.data !== undefined
            ? { status: loadError.status, data: loadError.data }
            : undefined
        }
      />
    )
  }

  if (!layoutPage || loading || valuesLoading) {
    return (
      <DelayedLoading>
        <div className="p-4">
          <div className="animate-pulse">
            <div className="h-8 bg-slate-200 rounded mb-4"></div>
            <div className="space-y-3">
              {[...Array(4)].map((_, i) => (
                <div key={i} className="h-12 bg-slate-100 rounded"></div>
              ))}
            </div>
          </div>
        </div>
      </DelayedLoading>
    )
  }

  return (
    <div className={`dynamic-form-shell w-full ${fullWidth ? 'max-w-none' : 'max-w-5xl'}`} ref={rootRef}>
      <div className="dynamic-form-card rounded-lg border border-slate-200 bg-white shadow-sm">
        <LayoutDesigner
          page={layoutPage}
          editing={layoutEditing}
          label={i => {
            const field = structure[i]
            return (
              (field.type === 'button' ? (field as ButtonField).button_label : (field as FormField).label) ||
              field.name ||
              field.type
            )
          }}
          placement={i => {
            const field = structure[i]
            return (
              resolveFormElementLayout(field.layout, formLayout, ['header', 'alert', 'button'].includes(field.type))
                .className + ' pl-6'
            )
          }}
        >
          <form
            aria-label={layoutPage.config?.header?.title || layoutPage.page.alias || pageName}
            className={`${formLayout.className} p-4 sm:p-5`}
            data-form-layout="grid"
            data-columns-md={formLayout.columns.md}
            data-columns-xl={formLayout.columns.xl}
            onSubmit={e => e.preventDefault()}
          >
            {structure.map((field, idx) => {
              if (!field || typeof field !== 'object') return null
              const behavior = behaviorState(field, conditionContext)
              if (!behavior.visible) return null
              const fieldIdentity = String(
                field.name || (field as any).id || (field as any)._id || field.type || 'field'
              )
                .toLowerCase()
                .replace(/[^a-z0-9_-]+/g, '-')
                .replace(/^-+|-+$/g, '')
              const controlId = `${formInstanceId}-${fieldIdentity || 'field'}-${idx}`
              const errorId = `${controlId}-error`
              const helperId = `${controlId}-help`
              const itemLayout = resolveFormElementLayout(
                field.layout,
                formLayout,
                field.type === 'header' || field.type === 'alert' || field.type === 'button'
              )
              const layoutAttributes = {
                'data-layout-span-md': String(itemLayout.mdSpan),
                'data-layout-span-xl': String(itemLayout.xlSpan),
                'data-layout-start-md': String(itemLayout.mdStart),
                'data-layout-start-xl': String(itemLayout.xlStart),
              }
              if (field.type === 'button') {
                const b = field as ButtonField
                const buttonActionId = getButtonActionId(b, idx)
                if (!buttonActionId) return null
                const style: React.CSSProperties = b.colour
                  ? { backgroundColor: b.colour, borderColor: b.colour, color: getButtonTextColour(b.colour) }
                  : {}
                return (
                  <div
                    key={`btn-${buttonActionId}-${idx}`}
                    className={`${buttonWrapClass} ${itemLayout.className}`.trim()}
                    {...layoutAttributes}
                  >
                    <button
                      id={controlId}
                      type="button"
                      className="inline-flex items-center justify-center rounded-lg border border-indigo-600 bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white shadow-sm transition-colors hover:border-indigo-700 hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50"
                      style={style}
                      disabled={!!layoutEditing || submitting || behavior.disabled}
                      title={
                        behavior.disabled ? renderMessageTemplate(b.disabled_reason || '', conditionContext) : undefined
                      }
                      onClick={() => doSubmit(buttonActionId)}
                    >
                      {b.button_label || 'Submit'}
                    </button>
                  </div>
                )
              }

              const f = { ...field, required: behavior.required, readOnly: behavior.disabled } as FormField
              if (f.type === 'image') {
                // Read-only preview of the URL held in another field.
                const src = safeImageUrl(values[f.source_field || ''])
                return (
                  <div
                    key={`image-${f.name || f.source_field}-${idx}`}
                    className={`${activeFieldWrapClass} ${itemLayout.className}`.trim()}
                    {...layoutAttributes}
                  >
                    <span className={activeLabelClass}>{f.label || ''}</span>
                    {src ? (
                      <img
                        src={src}
                        alt={f.label || 'Image preview'}
                        className="max-h-40 max-w-full rounded border border-slate-200 bg-white object-contain p-1"
                      />
                    ) : (
                      <span className="text-sm text-slate-500">No image</span>
                    )}
                    {f.help && <div className={fieldHelpClass}>{f.help}</div>}
                  </div>
                )
              }
              if (f.type === 'label_preview') {
                // Read-only drawing of the ZPL held in another field.
                const zpl = String(values[f.source_field || ''] ?? '')
                return (
                  <div
                    key={`label-${f.name || f.source_field}-${idx}`}
                    className={itemLayout.className}
                    {...layoutAttributes}
                  >
                    {f.label && <span className={labelClass}>{f.label}</span>}
                    {/\^XA/i.test(zpl) ? (
                      <React.Suspense fallback={<span className="text-sm text-slate-500">Loading preview…</span>}>
                        <ZplPreview zpl={zpl} media={zplMedia(zpl, values[f.media_field || ''])} />
                      </React.Suspense>
                    ) : (
                      <span className="text-sm text-slate-500">No label to preview</span>
                    )}
                    {f.help && <div className={fieldHelpClass}>{f.help}</div>}
                  </div>
                )
              }
              if (!f.name) return null
              const value = values[f.name] ?? ''
              const err = errors[f.name]
              const label = f.label || f.name
              // `help`: a short explanation shown under the field.
              const helpNode = f.help ? (
                <div id={`${controlId}-hint`} className={fieldHelpClass} data-field-help>
                  {f.help}
                </div>
              ) : null

              if (f.type === 'hidden')
                return <input key={f.name} type="hidden" name={f.name} value={String(value)} readOnly />

              if (f.type === 'number') {
                return (
                  <div
                    key={f.name}
                    className={`${activeFieldWrapClass} ${itemLayout.className}`.trim()}
                    {...layoutAttributes}
                  >
                    <label className={activeLabelClass} htmlFor={controlId}>
                      {label}
                      {f.required ? ' *' : ''}
                    </label>
                    <input
                      id={controlId}
                      name={f.name}
                      type="number"
                      className={controlClass(!!err, !!f.readOnly)}
                      value={String(value)}
                      onChange={e => handleChange(f.name!, e.target.value)}
                      placeholder={f.placeholder}
                      readOnly={!!f.readOnly}
                      min={f.min as any}
                      max={f.max as any}
                      step={f.step}
                      aria-required={!!f.required || undefined}
                      aria-invalid={!!err || undefined}
                      aria-describedby={err ? errorId : undefined}
                    />
                    {helpNode}
                    {err && (
                      <div id={errorId} className={activeErrorTextClass}>
                        {err}
                      </div>
                    )}
                  </div>
                )
              }

              if (f.type === 'guid') {
                const makeGuid = () => {
                  const s4 = () =>
                    Math.floor((1 + Math.random()) * 0x10000)
                      .toString(16)
                      .slice(1)
                  return `${s4()}${s4()}-${s4()}-${s4()}-${s4()}-${s4()}${s4()}${s4()}`
                }
                return (
                  <div
                    key={f.name}
                    className={`${activeFieldWrapClass} ${itemLayout.className}`.trim()}
                    {...layoutAttributes}
                  >
                    <label className={activeLabelClass} htmlFor={controlId}>
                      {label}
                      {f.required ? ' *' : ''}
                    </label>
                    <div className="flex gap-2">
                      <input
                        id={controlId}
                        name={f.name}
                        type="text"
                        className={`${controlClass(!!err, !!f.readOnly)} flex-1`}
                        value={String(value || '')}
                        onChange={e => handleChange(f.name!, e.target.value)}
                        placeholder={f.placeholder || 'xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx'}
                        readOnly={!!f.readOnly}
                        aria-required={!!f.required || undefined}
                        aria-invalid={!!err || undefined}
                        aria-describedby={err ? errorId : undefined}
                      />
                      {!f.readOnly && (
                        <button
                          type="button"
                          className="rounded-md border border-slate-300 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                          onClick={() => handleChange(f.name!, makeGuid())}
                          aria-label={`Generate GUID for ${label}`}
                        >
                          Generate
                        </button>
                      )}
                    </div>
                    {helpNode}
                    {err && (
                      <div id={errorId} className={activeErrorTextClass}>
                        {err}
                      </div>
                    )}
                  </div>
                )
              }

              if (isMultiSelect(f)) {
                const optionsKey = f.type === 'model_select' ? getModelSelectOptionsKey(f) : ''
                const loaded: Array<{ value: string | number; label: string }> | undefined =
                  f.type === 'model_select' ? modelSelectOptions[optionsKey] : f.options || []
                const failed = f.type === 'model_select' && !!modelSelectErrors[optionsKey]
                const isLoading = !loaded && !failed
                const selected = multiValues(value)
                const selectedKeys = new Set(selected.map(String))
                const options = [
                  ...(loaded || []),
                  // Saved values outside the loaded options stay visible and selected.
                  ...selected
                    .filter(item => !(loaded || []).some(option => String(option.value) === String(item)))
                    .map(item => ({ value: item, label: String(item) })),
                ]
                const toggle = (optionValue: string | number, checked: boolean) =>
                  handleChange(
                    f.name!,
                    checked ? [...selected, optionValue] : selected.filter(item => String(item) !== String(optionValue))
                  )
                return (
                  <fieldset
                    key={f.name}
                    className={`${activeFieldWrapClass} ${itemLayout.className}`.trim()}
                    aria-required={!!f.required || undefined}
                    aria-invalid={!!err || undefined}
                    aria-describedby={err ? errorId : undefined}
                    {...layoutAttributes}
                  >
                    <legend className={activeLegendClass}>
                      {label}
                      {f.required ? ' *' : ''}
                    </legend>
                    <div
                      id={controlId}
                      data-multi-select
                      className={`${controlClass(!!err, !!f.readOnly)} max-h-48 overflow-auto`}
                    >
                      {isLoading ? (
                        <span className="text-slate-500">Loading...</span>
                      ) : options.length === 0 && !failed ? (
                        <span className="text-slate-500">No options available</span>
                      ) : (
                        options.map((option, optionIndex) => {
                          const optionId = `${controlId}-option-${optionIndex}`
                          return (
                            <label
                              key={String(option.value)}
                              htmlFor={optionId}
                              className="flex items-center gap-2 py-0.5"
                            >
                              <input
                                id={optionId}
                                type="checkbox"
                                className={checkboxClass}
                                checked={selectedKeys.has(String(option.value))}
                                onChange={event => toggle(option.value, event.target.checked)}
                                disabled={!!f.readOnly}
                              />
                              {option.label}
                            </label>
                          )
                        })
                      )}
                    </div>
                    {selected.length > 0 && options.length > 7 && (
                      // The ticks can be out of sight in a long list.
                      <p className={fieldHelpClass}>
                        {`${selected.length} chosen: `}
                        {options
                          .filter(option => selectedKeys.has(String(option.value)))
                          .slice(0, 12)
                          .map(option => option.label)
                          .join(', ')}
                        {selected.length > 12 ? ` and ${selected.length - 12} more` : ''}
                      </p>
                    )}
                    {helpNode}
                    {err && (
                      <div id={errorId} className={activeErrorTextClass}>
                        {err}
                      </div>
                    )}
                    {failed && (
                      <div className={activeErrorTextClass} role="alert">
                        Unable to load options.
                        <button
                          type="button"
                          className="ml-2 underline"
                          onClick={() => setModelSelectErrors(previous => ({ ...previous, [optionsKey]: false }))}
                        >
                          Retry
                        </button>
                      </div>
                    )}
                  </fieldset>
                )
              }

              if (f.type === 'code') {
                return (
                  <div
                    key={f.name}
                    className={`${activeFieldWrapClass} ${itemLayout.className}`.trim()}
                    {...layoutAttributes}
                  >
                    <label className={activeLabelClass} htmlFor={controlId}>
                      {label}
                      {f.required ? ' *' : ''}
                    </label>
                    <SqlEditor
                      id={controlId}
                      name={f.name}
                      language={f.language || 'text'}
                      rows={f.rows || 10}
                      className={`${controlClass(!!err, !!f.readOnly)} font-mono`}
                      value={String(value ?? '')}
                      onChange={next => handleChange(f.name!, next)}
                      placeholder={f.placeholder}
                      readOnly={!!f.readOnly}
                      aria-required={!!f.required || undefined}
                      aria-invalid={!!err || undefined}
                      aria-describedby={err ? errorId : undefined}
                    />
                    {helpNode}
                    {err && (
                      <div id={errorId} className={activeErrorTextClass}>
                        {err}
                      </div>
                    )}
                  </div>
                )
              }

              if (f.type === 'select' && f.options && Array.isArray(f.options)) {
                return (
                  <div
                    key={f.name}
                    className={`${activeFieldWrapClass} ${itemLayout.className}`.trim()}
                    {...layoutAttributes}
                  >
                    <label className={activeLabelClass} htmlFor={controlId}>
                      {label}
                      {f.required ? ' *' : ''}
                    </label>
                    <select
                      id={controlId}
                      name={f.name}
                      className={selectClass(!!err, !!f.readOnly)}
                      value={String(value)}
                      onChange={e => handleChange(f.name!, e.target.value)}
                      disabled={!!f.readOnly}
                      aria-required={!!f.required || undefined}
                      aria-invalid={!!err || undefined}
                      aria-describedby={err ? errorId : undefined}
                    >
                      <option value=""></option>
                      {f.options.map(opt => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                    {helpNode}
                    {err && (
                      <div id={errorId} className={activeErrorTextClass}>
                        {err}
                      </div>
                    )}
                  </div>
                )
              }

              const canSearchModelSelect = isSearchableModelSelect(f)
              const searchingModelSelect =
                canSearchModelSelect && !f.readOnly && !!modelSelectOptions[getModelSelectOptionsKey(f)]
              if (f.type === 'model_select' && !searchingModelSelect && !!f.lookup_source) {
                const optionsKey = getModelSelectOptionsKey(f)
                const options = modelSelectOptions[optionsKey] || []
                const failed = !!modelSelectErrors[optionsKey]
                const isLoading = !modelSelectOptions[optionsKey] && !failed
                const hasNoOptions = !isLoading && !failed && options.length === 0
                const mayBeTruncated = options.length >= (f.model_select_limit || 100)
                const missingCurrentValue =
                  !isEmptyFormValue(value) && !options.some(option => String(option.value) === String(value))
                return (
                  <div
                    key={f.name}
                    className={`${activeFieldWrapClass} ${itemLayout.className}`.trim()}
                    {...layoutAttributes}
                  >
                    <label className={activeLabelClass} htmlFor={controlId}>
                      {label}
                      {f.required ? ' *' : ''}
                    </label>
                    <select
                      id={controlId}
                      name={f.name}
                      className={selectClass(!!err, !!f.readOnly || isLoading)}
                      value={String(value)}
                      onChange={e => handleChange(f.name!, e.target.value)}
                      disabled={!!f.readOnly || isLoading}
                      aria-required={!!f.required || undefined}
                      aria-invalid={!!err || undefined}
                      aria-describedby={err ? errorId : hasNoOptions ? helperId : undefined}
                    >
                      <option value="">
                        <DelayedLoading blocksPage={false} active={isLoading} fallback="Select...">
                          Loading...
                        </DelayedLoading>
                      </option>
                      {missingCurrentValue && <option value={String(value)}>{String(value)}</option>}
                      {options.map(opt => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                    {helpNode}
                    {err && (
                      <div id={errorId} className={activeErrorTextClass}>
                        {err}
                      </div>
                    )}
                    {failed && (
                      <div className={activeErrorTextClass} role="alert">
                        Unable to load options.
                        <button
                          type="button"
                          className="ml-2 underline"
                          onClick={() => setModelSelectErrors(previous => ({ ...previous, [optionsKey]: false }))}
                        >
                          Retry
                        </button>
                      </div>
                    )}
                    {mayBeTruncated && (
                      <div className={activeHelperTextClass} role="status">
                        This list may be incomplete. Contact your administrator if the record you need is missing.
                      </div>
                    )}
                    {!err && hasNoOptions && !!f.lookup_source && (
                      <div id={helperId} className={activeHelperTextClass}>
                        No options available
                      </div>
                    )}
                  </div>
                )
              }

              if (f.type === 'checkbox') {
                return (
                  <div
                    key={f.name}
                    className={`${activeFieldWrapClass} ${itemLayout.className}`.trim()}
                    {...layoutAttributes}
                  >
                    {!labelsAreStacked && <span className="hidden sm:block" />}
                    <label
                      htmlFor={controlId}
                      className={`flex items-center gap-2 text-sm select-none ${f.readOnly ? 'text-slate-500' : 'text-slate-700'}`}
                    >
                      <input
                        id={controlId}
                        name={f.name}
                        type="checkbox"
                        className={checkboxClass}
                        checked={!!value}
                        onChange={e => handleChange(f.name!, e.target.checked)}
                        disabled={!!f.readOnly}
                        aria-required={!!f.required || undefined}
                        aria-invalid={!!err || undefined}
                        aria-describedby={err ? errorId : undefined}
                      />
                      {label}
                      {f.required ? ' *' : ''}
                    </label>
                    {helpNode}
                    {err && (
                      <div id={errorId} className={activeErrorTextClass}>
                        {err}
                      </div>
                    )}
                  </div>
                )
              }

              if (f.type === 'radio' && Array.isArray(f.options)) {
                return (
                  <fieldset
                    key={f.name}
                    className={`${activeFieldWrapClass} ${itemLayout.className}`.trim()}
                    aria-required={!!f.required || undefined}
                    aria-invalid={!!err || undefined}
                    aria-describedby={err ? errorId : undefined}
                    {...layoutAttributes}
                  >
                    <legend className={activeLegendClass}>
                      {label}
                      {f.required ? ' *' : ''}
                    </legend>
                    <div className="flex flex-wrap gap-x-4 gap-y-2">
                      {f.options.map((option, optionIndex) => {
                        const optionId = `${controlId}-option-${optionIndex}`
                        return (
                          <label
                            key={option.value}
                            htmlFor={optionId}
                            className="flex items-center gap-2 text-sm text-slate-700"
                          >
                            <input
                              id={optionId}
                              name={f.name}
                              type="radio"
                              className={checkboxClass}
                              value={option.value}
                              checked={String(value) === String(option.value)}
                              onChange={event => handleChange(f.name!, event.target.value)}
                              disabled={!!f.readOnly}
                            />
                            {option.label}
                          </label>
                        )
                      })}
                    </div>
                    {helpNode}
                    {err && (
                      <div id={errorId} className={activeErrorTextClass}>
                        {err}
                      </div>
                    )}
                  </fieldset>
                )
              }

              if ((f.type === 'autocomplete' || searchingModelSelect) && !!f.lookup_source) {
                return (
                  <div
                    key={f.name}
                    className={`${activeFieldWrapClass} relative ${itemLayout.className}`.trim()}
                    {...layoutAttributes}
                  >
                    <label className={activeLabelClass} htmlFor={controlId}>
                      {label}
                      {f.required ? ' *' : ''}
                    </label>
                    <FormAutocomplete
                      key={`${pageName}:${f.name}`}
                      id={controlId}
                      name={f.name!}
                      label={label}
                      value={value}
                      initialDisplay={
                        autoDisplay[f.name!] ||
                        (searchingModelSelect
                          ? modelSelectOptions[getModelSelectOptionsKey(f)]?.find(
                              option => String(option.value) === String(value)
                            )?.label
                          : undefined)
                      }
                      initialOptions={modelSelectOptions[getModelSelectOptionsKey(f)]}
                      lookupSource={f.lookup_source}
                      lookupParams={getLookupParams(f)}
                      showId={f.autocomplete_show_id}
                      required={f.required}
                      readOnly={f.readOnly}
                      placeholder={f.placeholder}
                      className={controlClass(!!err, !!f.readOnly)}
                      menuClassName={autocompleteMenuClass}
                      messageClassName={activeHelperTextClass}
                      errorId={err ? errorId : undefined}
                      onChange={next => handleChange(f.name!, next)}
                      onUnmatched={text => {
                        unmatchedText.current[f.name!] = text
                      }}
                      onSearching={busy => setSearchingFields(previous => ({ ...previous, [f.name!]: busy }))}
                    />
                    {helpNode}
                    {err && (
                      <div id={errorId} className={activeErrorTextClass}>
                        {err}
                      </div>
                    )}
                  </div>
                )
              }

              if (f.type === 'date') {
                return (
                  <div
                    key={f.name}
                    className={`${activeFieldWrapClass} ${itemLayout.className}`.trim()}
                    {...layoutAttributes}
                  >
                    <label className={activeLabelClass} htmlFor={controlId}>
                      {label}
                      {f.required ? ' *' : ''}
                    </label>
                    <input
                      id={controlId}
                      name={f.name}
                      type="date"
                      className={controlClass(!!err, !!f.readOnly)}
                      value={String(value || '')}
                      onChange={e => handleChange(f.name!, e.target.value)}
                      readOnly={!!f.readOnly}
                      min={resolveConfiguredDateBoundary(f.min)}
                      max={resolveConfiguredDateBoundary(f.max)}
                      aria-required={!!f.required || undefined}
                      aria-invalid={!!err || undefined}
                      aria-describedby={err ? errorId : undefined}
                    />
                    {helpNode}
                    {err && (
                      <div id={errorId} className={activeErrorTextClass}>
                        {err}
                      </div>
                    )}
                  </div>
                )
              }

              if (f.type === 'datetime') {
                return (
                  <div
                    key={f.name}
                    className={`${activeFieldWrapClass} ${itemLayout.className}`.trim()}
                    {...layoutAttributes}
                  >
                    <label className={activeLabelClass} htmlFor={controlId}>
                      {label}
                      {f.required ? ' *' : ''}
                    </label>
                    <input
                      id={controlId}
                      name={f.name}
                      type="datetime-local"
                      className={controlClass(!!err, !!f.readOnly)}
                      value={String(value || '')}
                      onInput={e => handleChange(f.name!, e.currentTarget.value)}
                      readOnly={!!f.readOnly}
                      aria-required={!!f.required || undefined}
                      aria-invalid={!!err || undefined}
                      aria-describedby={err ? errorId : undefined}
                    />
                    {helpNode}
                    {err && (
                      <div id={errorId} className={activeErrorTextClass}>
                        {err}
                      </div>
                    )}
                  </div>
                )
              }

              if (f.type === 'textarea') {
                return (
                  <div
                    key={f.name}
                    className={`${activeFieldWrapClass} ${itemLayout.className}`.trim()}
                    {...layoutAttributes}
                  >
                    <label className={activeLabelClass} htmlFor={controlId}>
                      {label}
                      {f.required ? ' *' : ''}
                    </label>
                    <textarea
                      id={controlId}
                      name={f.name}
                      className={controlClass(!!err, !!f.readOnly)}
                      value={String(value ?? '')}
                      onChange={e => handleChange(f.name!, e.target.value)}
                      placeholder={f.placeholder}
                      readOnly={!!f.readOnly}
                      rows={3}
                      aria-required={!!f.required || undefined}
                      aria-invalid={!!err || undefined}
                      aria-describedby={err ? errorId : undefined}
                    />
                    {helpNode}
                    {err && (
                      <div id={errorId} className={activeErrorTextClass}>
                        {err}
                      </div>
                    )}
                  </div>
                )
              }

              if (f.type === 'file') {
                const chosen = value && typeof value === 'object' ? (value as { name: string; size: number }) : null
                return (
                  <div
                    key={f.name}
                    className={`${activeFieldWrapClass} ${itemLayout.className}`.trim()}
                    {...layoutAttributes}
                  >
                    <label className={activeLabelClass} htmlFor={controlId}>
                      {label}
                      {f.required ? ' *' : ''}
                    </label>
                    <input
                      id={controlId}
                      name={f.name}
                      type="file"
                      accept={f.accept}
                      disabled={!!f.readOnly}
                      className={`${controlClass(!!err, !!f.readOnly)} file:mr-3 file:rounded-lg file:border-0 file:bg-slate-100 file:px-3 file:py-1 file:text-sm file:font-medium file:text-slate-700`}
                      // Cleared with the form's values, so a file is never sent twice by accident.
                      ref={input => {
                        if (input && !chosen) input.value = ''
                      }}
                      onChange={async e => {
                        const file = e.target.files?.[0]
                        if (!file) return handleChange(f.name!, null)
                        const limit = (f.max_size_mb || 10) * 1024 * 1024
                        if (file.size > limit) {
                          e.target.value = ''
                          handleChange(f.name!, null)
                          setErrors(current => ({
                            ...current,
                            [f.name!]: `The file is larger than ${f.max_size_mb || 10} MB.`,
                          }))
                          return
                        }
                        try {
                          handleChange(f.name!, await readFile(file))
                        } catch (error) {
                          setErrors(current => ({ ...current, [f.name!]: (error as Error).message }))
                        }
                      }}
                      aria-required={!!f.required || undefined}
                      aria-invalid={!!err || undefined}
                      aria-describedby={err ? errorId : undefined}
                    />
                    {helpNode}
                    {err && (
                      <div id={errorId} className={activeErrorTextClass}>
                        {err}
                      </div>
                    )}
                  </div>
                )
              }

              if (f.type === 'header') {
                return (
                  <div
                    key={f.name || idx}
                    className={`border-t border-slate-200 pt-5 first:border-t-0 first:pt-0 ${itemLayout.className}`.trim()}
                    {...layoutAttributes}
                  >
                    <h3 className="text-lg font-semibold text-slate-800">{f.label || ''}</h3>
                  </div>
                )
              }

              if (f.type === 'alert') {
                const msg = (f as any).text || f.label || ''
                const t = String((f as any).alertType || 'info').toLowerCase()
                const clsMap: Record<string, string> = {
                  info: 'bg-blue-50 border-blue-200 text-blue-900',
                  success: 'bg-green-50 border-green-200 text-green-900',
                  warning: 'bg-yellow-50 border-yellow-200 text-yellow-900',
                  danger: 'bg-red-50 border-red-200 text-red-900',
                }
                const cls = clsMap[t] || clsMap.info
                return (
                  <div
                    key={f.name || idx}
                    className={`rounded-md border px-3 py-2 text-sm ${cls} ${itemLayout.className}`.trim()}
                    role="status"
                    aria-live="polite"
                    {...layoutAttributes}
                  >
                    {msg}
                  </div>
                )
              }

              // default text input; an example in the box already shows the format
              const patternHint = !!f.pattern && !f.placeholder
              return (
                <div
                  key={f.name}
                  className={`${activeFieldWrapClass} ${itemLayout.className}`.trim()}
                  {...layoutAttributes}
                >
                  <label className={activeLabelClass} htmlFor={controlId}>
                    {label}
                    {f.required ? ' *' : ''}
                  </label>
                  <input
                    id={controlId}
                    name={f.name}
                    type={f.type === 'password' ? 'password' : 'text'}
                    autoComplete={f.type === 'password' ? 'new-password' : undefined}
                    className={controlClass(!!err, !!f.readOnly)}
                    value={String(value)}
                    onChange={e => handleChange(f.name!, e.target.value)}
                    placeholder={f.placeholder}
                    readOnly={!!f.readOnly}
                    minLength={f.minlength as any}
                    maxLength={f.maxlength as any}
                    pattern={f.pattern}
                    title={patternHint ? `Must match pattern: ${f.pattern}` : undefined}
                    aria-required={!!f.required || undefined}
                    aria-invalid={!!err || undefined}
                    aria-describedby={
                      [err ? errorId : '', !err && (f.minlength || f.maxlength || patternHint) ? helperId : '']
                        .filter(Boolean)
                        .join(' ') || undefined
                    }
                  />
                  {helpNode}
                  {err && (
                    <div id={errorId} className={activeErrorTextClass}>
                      {err}
                    </div>
                  )}
                  {!err && (f.minlength || f.maxlength || patternHint) && (
                    <div id={helperId} className={activeHelperTextClass}>
                      {f.minlength ? `Min length: ${f.minlength}` : ''}
                      {f.minlength && f.maxlength ? ' · ' : ''}
                      {f.maxlength ? `Max length: ${f.maxlength}` : ''}
                      {(f.minlength || f.maxlength) && patternHint ? ' · ' : ''}
                      {patternHint ? 'Pattern required' : ''}
                    </div>
                  )}
                </div>
              )
            })}
          </form>
        </LayoutDesigner>
      </div>
    </div>
  )
}
