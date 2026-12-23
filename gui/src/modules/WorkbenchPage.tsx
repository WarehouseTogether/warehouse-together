import { DelayedLoading } from '../components/core/DelayedLoading'
import React, { useEffect, useMemo, useState } from 'react'

import { ErrorDisplay } from '../components/core/ErrorDisplay'
import { getPageConfig, loadFormData, type PageButtonActionResponse, type PageConfig } from '../lib/api'
import { HttpError } from '../lib/http'
import { resolveWorkbenchConfig, type WorkbenchChildConfig, type WorkbenchConfigResult } from '../lib/workbenchConfig'
import DynamicForm from './DynamicForm'
import DynamicTable from './DynamicTable'

type WorkbenchPageProps = {
  pageName: string
  urlParams: URLSearchParams
  pageConfig: PageConfig
}

type ChildConfigState =
  | { status: 'loading' }
  | { status: 'ready'; config: PageConfig }
  | { status: 'error'; message: string; statusCode?: number; data?: unknown }

type ParentValidationState =
  | { status: 'waiting' | 'loading' | 'ready' }
  | { status: 'error'; message: string; statusCode?: number; data?: unknown; unmatched?: boolean }

function useChildConfig(
  child: WorkbenchChildConfig,
  params: URLSearchParams,
  expected: 'form' | 'table'
): ChildConfigState {
  const [state, setState] = useState<ChildConfigState>({ status: 'loading' })
  const paramsKey = params.toString()

  useEffect(() => {
    let mounted = true
    setState({ status: 'loading' })
    getPageConfig(child.page, params)
      .then(config => {
        if (!mounted) return
        const childType = String(config.page.type || '').toLowerCase()
        const validType = expected === 'form' ? childType === 'form' || childType === 'newform' : childType === 'table'
        if (!validType) {
          setState({
            status: 'error',
            message: `Configured ${expected} page '${child.page}' has incompatible type '${config.page.type}'.`,
          })
          return
        }
        setState({ status: 'ready', config })
      })
      .catch((error: unknown) => {
        if (!mounted) return
        if (error instanceof HttpError) {
          setState({
            status: 'error',
            message:
              error.status === 403
                ? `You do not have permission to use child page '${child.page}'.`
                : error.message || `Could not load child page '${child.page}'.`,
            statusCode: error.status,
            data: error.data,
          })
          return
        }
        setState({
          status: 'error',
          message: error instanceof Error ? error.message : `Could not load child page '${child.page}'.`,
        })
      })

    return () => {
      mounted = false
    }
    // paramsKey is the stable dependency; URLSearchParams identity is not.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [child.page, expected, paramsKey])

  return state
}

function useParentValidation(
  resolved: Extract<WorkbenchConfigResult, { ok: true }>,
  formState: ChildConfigState,
  tableState: ChildConfigState,
  formParams: URLSearchParams
): ParentValidationState {
  const [state, setState] = useState<ParentValidationState>({ status: 'waiting' })
  const paramsKey = formParams.toString()
  const childrenReady = formState.status === 'ready' && tableState.status === 'ready'

  useEffect(() => {
    let mounted = true
    if (!childrenReady || formState.status !== 'ready') {
      setState({ status: 'waiting' })
      return () => {
        mounted = false
      }
    }

    const validation = resolved.config.validation
    const validationField = (formState.config.config?.form_structure || []).find(
      (field: any) => field?.name === validation.field
    )
    if (!validationField?.autoPopulateColumn || !String(formState.config.config?.load_sql || '').trim()) {
      setState({
        status: 'error',
        message: `Configured parent validation field '${validation.field}' is not backed by the form load contract.`,
      })
      return () => {
        mounted = false
      }
    }

    setState({ status: 'loading' })
    loadFormData(resolved.config.form.page, formParams)
      .then(response => {
        if (!mounted) return
        const actual = response.values?.[validation.field]
        if (actual === undefined || actual === null || String(actual) !== resolved.validationExpectedValue) {
          setState({ status: 'error', message: validation.message, unmatched: true })
          return
        }
        setState({ status: 'ready' })
      })
      .catch((error: unknown) => {
        if (!mounted) return
        if (error instanceof HttpError) {
          setState({
            status: 'error',
            message:
              error.status === 403
                ? `You do not have permission to validate child page '${resolved.config.form.page}'.`
                : error.message || validation.message,
            statusCode: error.status,
            data: error.data,
          })
          return
        }
        setState({ status: 'error', message: error instanceof Error ? error.message : validation.message })
      })

    return () => {
      mounted = false
    }
    // paramsKey is the stable dependency; URLSearchParams identity is not.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    childrenReady,
    formState.status,
    paramsKey,
    resolved.config.form.page,
    resolved.config.validation.field,
    resolved.config.validation.message,
    resolved.validationExpectedValue,
  ])

  return state
}

function loadingPanel(label: string) {
  return (
    <DelayedLoading>
      <div className="space-y-3 p-4" aria-label={`Loading ${label}`}>
        <div className="h-9 animate-pulse rounded bg-slate-100" />
        <div className="h-9 animate-pulse rounded bg-slate-100" />
        <div className="h-9 animate-pulse rounded bg-slate-100" />
      </div>
    </DelayedLoading>
  )
}

function withoutTableActions(config: PageConfig): PageConfig {
  const table = config.config?.elements?.table || {}
  return {
    ...config,
    config: {
      ...config.config,
      elements: {
        ...(config.config?.elements || {}),
        table: { ...table, buttons: {} },
      },
    },
  }
}

function WorkbenchBody({
  pageName,
  resolved,
}: {
  pageName: string
  resolved: Extract<WorkbenchConfigResult, { ok: true }>
}) {
  const { config } = resolved
  const formParamsKey = resolved.formParams.toString()
  const tableParamsKey = resolved.tableParams.toString()
  const [formParams, setFormParams] = useState(() => new URLSearchParams(resolved.formParams))
  const [tableParams, setTableParams] = useState(() => new URLSearchParams(resolved.tableParams))
  const [successCycle, setSuccessCycle] = useState(0)

  useEffect(() => setFormParams(new URLSearchParams(resolved.formParams)), [formParamsKey])
  useEffect(() => setTableParams(new URLSearchParams(resolved.tableParams)), [tableParamsKey])

  const formState = useChildConfig(config.form, formParams, 'form')
  const tableState = useChildConfig(config.table, tableParams, 'table')
  const parentValidationState = useParentValidation(resolved, formState, tableState, formParams)
  const tableConfig = useMemo(() => {
    if (tableState.status !== 'ready') return null
    return config.table.show_actions ? tableState.config : withoutTableActions(tableState.config)
  }, [config.table.show_actions, tableState])

  const handleFormSuccess = (_response: PageButtonActionResponse) => {
    setSuccessCycle(cycle => cycle + 1)
    return true
  }

  const desktopGridClass =
    config.layout.desktop === 'rows'
      ? 'grid-cols-1'
      : config.layout.form_width === 'narrow'
        ? 'grid-cols-1 xl:grid-cols-[minmax(16rem,20rem)_minmax(0,1fr)]'
        : config.layout.form_width === 'wide'
          ? 'grid-cols-1 xl:grid-cols-[minmax(24rem,30rem)_minmax(0,1fr)]'
          : 'grid-cols-1 xl:grid-cols-[minmax(20rem,24rem)_minmax(0,1fr)]'
  const flatSections = config.layout.section_style === 'flat'
  const sectionClass = flatSections
    ? 'min-w-0 space-y-2'
    : 'min-w-0 overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm'
  const sectionHeaderClass = flatSections ? 'px-1' : 'border-b border-slate-200 bg-slate-50/70 px-4 py-3'
  const sectionBodyClass = flatSections ? 'min-w-0' : 'min-w-0 p-3 sm:p-4'

  const childError = formState.status === 'error' ? formState : tableState.status === 'error' ? tableState : null
  if (childError) {
    return (
      <ErrorDisplay
        title="Cannot open workbench"
        diagnostic={formState.status === 'error' ? 'Workbench form configuration' : 'Workbench table configuration'}
        message={childError.message}
        details={
          childError.statusCode != null || childError.data !== undefined
            ? { status: childError.statusCode, data: childError.data }
            : undefined
        }
      />
    )
  }

  if (parentValidationState.status === 'error') {
    return (
      <ErrorDisplay
        title="Cannot open workbench"
        diagnostic={
          parentValidationState.unmatched
            ? 'Workbench parent record unavailable or mismatched. The form loaded no matching parent. Preserve record eligibility checks.'
            : 'Workbench parent validation'
        }
        message={parentValidationState.message}
        details={
          parentValidationState.statusCode != null || parentValidationState.data !== undefined
            ? { status: parentValidationState.statusCode, data: parentValidationState.data }
            : undefined
        }
      />
    )
  }

  if (
    formState.status !== 'ready' ||
    tableState.status !== 'ready' ||
    parentValidationState.status !== 'ready' ||
    !tableConfig
  ) {
    return loadingPanel('workbench parent record')
  }

  return (
    <div
      className={`grid min-w-0 items-start gap-4 ${desktopGridClass}`}
      data-workbench={pageName}
      data-desktop-layout={config.layout.desktop}
      data-form-width={config.layout.form_width}
      data-section-style={config.layout.section_style}
      data-form-content-width={config.layout.form_content_width}
      data-show-section-headers={config.layout.show_section_headers}
    >
      <section className={sectionClass}>
        {config.layout.show_section_headers && (
          <div className={sectionHeaderClass} data-workbench-section-header>
            <h2 className="text-sm font-semibold text-slate-900">{config.form.title}</h2>
            <p className="mt-0.5 text-xs text-slate-500">Save a line to clear the form and continue entering items.</p>
          </div>
        )}
        <div className={sectionBodyClass} data-workbench-section-body>
          <DynamicForm
            key={`${config.form.page}:${successCycle}`}
            pageName={config.form.page}
            urlParams={formParams}
            onParamsChange={params => setFormParams(new URLSearchParams(params))}
            configOverride={formState.config}
            refreshToken={successCycle}
            onActionSuccess={handleFormSuccess}
            fieldLayout="stacked"
            fullWidth={config.layout.form_content_width === 'full'}
          />
        </div>
      </section>

      <section className={sectionClass}>
        {config.layout.show_section_headers && (
          <div className={sectionHeaderClass} data-workbench-section-header>
            <h2 className="text-sm font-semibold text-slate-900">{config.table.title}</h2>
            <p className="mt-0.5 text-xs text-slate-500">This list updates automatically after each successful save.</p>
          </div>
        )}
        <div className={sectionBodyClass} data-workbench-section-body>
          <DynamicTable
            pageName={config.table.page}
            urlParams={tableParams}
            onParamsChange={params => setTableParams(new URLSearchParams(params))}
            configOverride={tableConfig}
            refreshToken={successCycle}
          />
        </div>
      </section>
    </div>
  )
}

export default function WorkbenchPage({ pageName, urlParams, pageConfig }: WorkbenchPageProps) {
  const resolved = useMemo(
    () => resolveWorkbenchConfig(pageConfig.config, urlParams),
    [pageConfig.config, urlParams.toString()]
  )

  if (!resolved.ok) {
    return (
      <ErrorDisplay title="Cannot open workbench" diagnostic="Workbench configuration" message={resolved.message} />
    )
  }
  if (resolved.config.form.page === pageName || resolved.config.table.page === pageName) {
    return <ErrorDisplay title="Cannot open workbench" message="A workbench cannot embed itself as a child page." />
  }

  return (
    <WorkbenchBody
      key={`${pageName}:${pageConfig.version.id}:${urlParams.toString()}`}
      pageName={pageName}
      resolved={resolved}
    />
  )
}
