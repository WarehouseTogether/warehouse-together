import React, { useEffect, useMemo, useRef, useState } from 'react'
import {
  executePageButtonAction,
  getPageConfig,
  getRecordData,
  type ButtonActionConfig,
  type PageConfig,
} from '../lib/api'
import { HttpError } from '../lib/http'
import { confirmDialog } from '../lib/dialogs'
import { renderMessageTemplate, showActionMessage } from '../lib/actionMessage'
import { getButtonTextColour } from '../lib/buttonStyle'
import { buildLinkHref, openLink, openNavigation, type LinkParamMapping } from '../lib/linkBuilder'
import {
  behaviorState,
  matchesCondition,
  type Condition,
  type ConditionalBehavior,
  type RecordContext,
} from '../lib/pageConditions'
import { usePageSystem } from '../providers/PageSystemContext'
import { DelayedLoading } from '../components/core/DelayedLoading'
import { ErrorDisplay } from '../components/core/ErrorDisplay'
import DynamicForm from './DynamicForm'
import DynamicTable, { TableColumnValue, type TableColumn } from './DynamicTable'
import TableToolbar, { type TableToolbarAction } from './TableToolbar'

type Row = Record<string, unknown>
type RecordButton = ConditionalBehavior & {
  title: string
  sort_order?: number
  colour?: string
  link?: any
  action?: ButtonActionConfig
}
type RecordSection = { title: string; page: string; parameters?: Record<string, LinkParamMapping> }
type RecordSettings = {
  title?: string
  not_found?: string
  refresh?: number
  refresh_when?: Condition
  fields?: Record<string, TableColumn>
  steps?: { field: string; items: Array<{ title: string; values: Array<string | number> }> }
  buttons?: Record<string, RecordButton>
  sections?: RecordSection[]
}
type Loaded = { key: string; row: Row | null; error?: { message: string; status?: number; data?: unknown } }
type SectionConfig = { config?: PageConfig; error?: { message: string; status?: number; data?: unknown } }

/** The open section, kept in the address so Back, refresh and links return to it. */
const TAB = 'tab'
const SECTION_TYPES = ['table', 'form', 'newform']

const bySortOrder = <T extends { sort_order?: number }>([, a]: [string, T], [, b]: [string, T]) =>
  (a.sort_order ?? 999) - (b.sort_order ?? 999)

const problem = (error: unknown) =>
  error instanceof HttpError
    ? { message: error.message, status: error.status, data: error.data }
    : { message: error instanceof Error ? error.message : 'Failed to load page' }

/** The URL parameters a section's page is opened with. Mirrors section_parameters in Web/page_system/records.py. */
export function sectionParameters(section: RecordSection, params: URLSearchParams, row: Row): URLSearchParams {
  const values = new URLSearchParams()
  Object.entries(section.parameters || {}).forEach(([name, { type, value }]) => {
    const found: unknown = type === 'url_param' ? params.get(value) : type === 'record_field' ? row[value] : value
    if (['string', 'number', 'boolean'].includes(typeof found) && found !== '') values.set(name, String(found))
  })
  return values
}

/** Where the record is in its process. A value in no step highlights nothing. */
function Steps({ steps, row }: { steps: NonNullable<RecordSettings['steps']>; row: Row }) {
  const current = steps.items.findIndex(item => item.values.some(value => String(value) === String(row[steps.field])))
  return (
    <ol aria-label="Progress" className="flex flex-wrap gap-x-1 gap-y-2" data-record-steps>
      {steps.items.map((item, index) => {
        const done = index < current
        return (
          <li
            key={item.title}
            aria-current={index === current ? 'step' : undefined}
            className={`min-w-[6rem] flex-1 border-t-4 px-1 pt-1.5 text-xs ${
              index === current
                ? 'border-indigo-600 font-semibold text-slate-900'
                : done
                  ? 'border-indigo-300 text-slate-600'
                  : 'border-slate-200 text-slate-500'
            }`}
          >
            {item.title}
            {done && <span className="sr-only"> (done)</span>}
          </li>
        )
      })}
    </ol>
  )
}

/**
 * One thing (a wave, an order, a shipment): its facts, progress and actions, with Table and Form pages as tabs.
 * The settings are described in Web/page_system/records.py.
 */
export default function RecordPage({
  pageName,
  urlParams,
  pageConfig,
  onParamsChange,
  refreshToken = 0,
}: {
  pageName: string
  urlParams: URLSearchParams
  pageConfig: PageConfig
  onParamsChange?: (params: URLSearchParams) => void
  refreshToken?: number
}) {
  const settings: RecordSettings = pageConfig?.config?.record || {}
  const { openOverlay, closeAllOverlays, refreshData, showFlash, dataRefreshToken } = usePageSystem()
  const rootRef = useRef<HTMLDivElement>(null)
  const params = new URLSearchParams(urlParams)
  params.delete(TAB)
  const paramsKey = params.toString()
  const recordKey = `${pageName}?${paramsKey}`

  const [loaded, setLoaded] = useState<Loaded | null>(null)
  const [reloadKey, setReloadKey] = useState(0)
  const [sectionToken, setSectionToken] = useState(0)
  const [busy, setBusy] = useState(false)
  const timedReload = useRef(false)
  const requestsInFlight = useRef(0)
  const lastRow = useRef('')

  useEffect(() => {
    let active = true
    const timed = timedReload.current
    timedReload.current = false
    requestsInFlight.current += 1
    getRecordData(pageName, new URLSearchParams(paramsKey))
      .then(({ record }) => {
        if (!active) return
        const text = JSON.stringify(record)
        // The sections follow a change seen by the timer. After an action they reload by themselves.
        if (timed && text !== lastRow.current) setSectionToken(token => token + 1)
        lastRow.current = text
        setLoaded({ key: recordKey, row: record })
      })
      .catch(error => {
        if (!active) return
        // Keep what is on screen, marked as out of date, when only a reload fails.
        setLoaded(current => ({
          key: recordKey,
          row: current?.key === recordKey ? current.row : null,
          error: problem(error),
        }))
      })
      .finally(() => {
        requestsInFlight.current -= 1
      })
    return () => {
      active = false
    }
  }, [pageName, paramsKey, recordKey, reloadKey, refreshToken, dataRefreshToken])

  const row = loaded?.key === recordKey ? loaded.row : null
  const context = { params: Object.fromEntries(params), record: row || undefined }

  const refreshSeconds = Number(settings.refresh || 0)
  const refreshes =
    refreshSeconds >= 5 && !!row && (!settings.refresh_when || matchesCondition(settings.refresh_when, context))
  useEffect(() => {
    if (!refreshes) return
    const tick = () => {
      if (document.hidden || requestsInFlight.current > 0) return
      timedReload.current = true
      setReloadKey(key => key + 1)
    }
    const timer = window.setInterval(tick, refreshSeconds * 1000)
    document.addEventListener('visibilitychange', tick)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', tick)
    }
  }, [refreshes, refreshSeconds])

  // Section pages are loaded once the record is found, each with the parameters it will be shown with.
  const sections = settings.sections || []
  const openings = row
    ? sections.map(section => ({ page: section.page, params: sectionParameters(section, params, row).toString() }))
    : []
  const openingsKey = JSON.stringify(openings)
  const [sectionConfigs, setSectionConfigs] = useState<{ key: string; pages: Record<string, SectionConfig> } | null>(
    null
  )
  useEffect(() => {
    let active = true
    const wanted: typeof openings = JSON.parse(openingsKey)
    if (!wanted.length) return
    void Promise.all(
      wanted.map(async ({ page, params }): Promise<[string, SectionConfig]> => {
        try {
          const config = await getPageConfig(page, new URLSearchParams(params))
          return SECTION_TYPES.includes(String(config.page.type).toLowerCase())
            ? [page, { config }]
            : [page, { error: { message: `Page '${page}' is a ${config.page.type} page and cannot be a section.` } }]
        } catch (error) {
          return [page, { error: problem(error) }]
        }
      })
    ).then(pages => {
      if (!active) return
      const next = { key: openingsKey, pages: Object.fromEntries(pages) }
      // The same settings again must not start the open section's requests again.
      setSectionConfigs(current => (JSON.stringify(current) === JSON.stringify(next) ? current : next))
    })
    return () => {
      active = false
    }
  }, [openingsKey, refreshToken])
  const configs = sectionConfigs?.key === openingsKey ? sectionConfigs.pages : null

  // Sorting, filters and page number of each section, kept while the user moves between tabs.
  const [sectionStates, setSectionStates] = useState<Record<string, { opening: string; params: string }>>({})

  // A section the user may not open is left out.
  const visibleSections = configs ? sections.filter(section => configs[section.page]?.error?.status !== 403) : []
  const section = visibleSections.find(item => item.page === urlParams.get(TAB)) || visibleSections[0]
  const opening = openings.find(item => item.page === section?.page)?.params ?? ''
  const state = section && sectionStates[section.page]
  const sectionParamsKey = state?.opening === opening ? state.params : opening
  const sectionParams = useMemo(() => new URLSearchParams(sectionParamsKey), [sectionParamsKey])
  const recordContext = useMemo<RecordContext | undefined>(
    () => (row ? { page: pageName, params: Object.fromEntries(new URLSearchParams(paramsKey)), row } : undefined),
    [pageName, paramsKey, row]
  )

  if (!loaded || loaded.key !== recordKey) {
    return (
      <DelayedLoading>
        <div className="space-y-3 p-4" aria-label="Loading">
          <div className="h-10 animate-pulse rounded bg-slate-100" />
          <div className="h-24 animate-pulse rounded bg-slate-100" />
        </div>
      </DelayedLoading>
    )
  }
  if (!row) {
    return loaded.error ? (
      <ErrorDisplay title="Error loading page" message={loaded.error.message} details={loaded.error} />
    ) : (
      <ErrorDisplay
        title={settings.not_found || 'This record was not found.'}
        message="Check the link and try again."
      />
    )
  }

  const selectTab = (page: string) => {
    const next = new URLSearchParams(urlParams)
    next.set(TAB, page)
    onParamsChange?.(next)
  }

  const runAction = async (key: string, button: RecordButton) => {
    const confirm = button.action?.confirm
    const template = typeof confirm === 'string' ? confirm : confirm?.message
    if (
      template &&
      !(await confirmDialog(renderMessageTemplate(template, context), {
        title: button.title,
        confirmLabel: button.title,
      }))
    )
      return
    setBusy(true)
    try {
      const response = await executePageButtonAction(pageName, key, {}, params)
      const message = response.error || Object.values(response.errors || {}).join(', ')
      if (message) {
        showFlash(message, 'error')
        setReloadKey(value => value + 1)
        return
      }
      await showActionMessage(response, showFlash, {
        fallback: response.navigate ? undefined : 'Action completed',
        title: button.title,
      })
      const overlay = rootRef.current?.closest('[data-overlay-id]')
      if (overlay && response.refresh === 'close_and_refresh') {
        window.postMessage(
          { type: 'embedded:close_and_refresh', overlayId: overlay.getAttribute('data-overlay-id') },
          '*'
        )
        return
      }
      // Reloads this record and the open section.
      refreshData()
      openNavigation({ navigate: response.navigate, title: button.title, setOverlay: openOverlay, closeAllOverlays })
    } catch (error) {
      showFlash(problem(error).message, 'error')
      setReloadKey(value => value + 1)
    } finally {
      setBusy(false)
    }
  }

  const actions: TableToolbarAction[] = Object.entries(settings.buttons || {})
    .sort(bySortOrder)
    .flatMap(([key, button]) => {
      const behavior = behaviorState(button, context)
      if (!behavior.visible) return []
      const reason = behavior.disabled ? renderMessageTemplate(button.disabled_reason || '', context) : ''
      return [
        {
          key,
          label: button.title,
          title: reason || button.title,
          disabled: busy || behavior.disabled,
          style: button.colour
            ? { backgroundColor: button.colour, borderColor: button.colour, color: getButtonTextColour(button.colour) }
            : {},
          onClick: () => {
            if (button.action) void runAction(key, button)
            else
              openLink({
                link: button.link,
                rowOriginal: row,
                record: row,
                urlParams: params,
                title: button.title,
                setOverlay: openOverlay,
                closeAllOverlays,
              })
          },
        },
      ]
    })

  const fields = Object.entries(settings.fields || {})
    .filter(([, field]) => field.visible !== false)
    .sort(bySortOrder)
  const title = renderMessageTemplate(settings.title || '', context).trim()
  const active = section && configs?.[section.page]

  return (
    <div ref={rootRef} className="min-w-0 space-y-4" data-record={pageName}>
      <section className="rounded-2xl border border-slate-200 bg-white shadow-sm">
        {(title || actions.length > 0) && (
          <TableToolbar actions={actions}>
            {title && <h2 className="break-words text-lg font-semibold text-slate-900">{title}</h2>}
          </TableToolbar>
        )}
        <div className="space-y-4 p-4">
          {loaded.error && (
            <p role="alert" className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-900">
              Could not refresh, so this may be out of date. {loaded.error.message}
            </p>
          )}
          {settings.steps && <Steps steps={settings.steps} row={row} />}
          {fields.length > 0 && (
            <dl className="grid grid-cols-[repeat(auto-fill,minmax(min(11rem,45%),1fr))] gap-x-6 gap-y-3">
              {fields.map(([name, field]) => {
                const value = row[name]
                const blank = value === null || value === undefined || String(value).trim() === ''
                return (
                  <div key={name} className="min-w-0" data-record-field={name}>
                    <dt className="text-xs text-slate-500">{field.title || name}</dt>
                    <dd className="mt-0.5 break-words text-sm font-medium text-slate-900">
                      {blank ? (
                        '—'
                      ) : field.link ? (
                        <a
                          href={buildLinkHref(field.link as any, row, params, row)}
                          className="text-indigo-700 hover:underline"
                          onClick={event => {
                            event.preventDefault()
                            openLink({
                              link: field.link,
                              rowOriginal: row,
                              record: row,
                              urlParams: params,
                              setOverlay: openOverlay,
                              closeAllOverlays,
                            })
                          }}
                        >
                          <TableColumnValue value={value} config={field} />
                        </a>
                      ) : (
                        <TableColumnValue value={value} config={field} />
                      )}
                    </dd>
                  </div>
                )
              })}
            </dl>
          )}
        </div>
      </section>

      {sections.length > 0 && !configs && (
        <DelayedLoading>
          <div className="p-4 text-sm text-slate-600">Loading…</div>
        </DelayedLoading>
      )}
      {section && active && (
        <div className="min-w-0 space-y-3">
          {visibleSections.length > 1 && (
            <div
              role="tablist"
              aria-label="Sections"
              className="flex gap-1 overflow-x-auto overflow-y-hidden border-b border-slate-200"
            >
              {visibleSections.map((item, index) => {
                const selected = item.page === section.page
                return (
                  <button
                    key={item.page}
                    type="button"
                    role="tab"
                    id={`record-tab-${item.page}`}
                    aria-selected={selected}
                    aria-controls={selected ? `record-section-${item.page}` : undefined}
                    tabIndex={selected ? 0 : -1}
                    className={`-mb-px shrink-0 whitespace-nowrap border-b-2 px-4 py-2 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-indigo-500 ${
                      selected
                        ? 'border-indigo-600 font-semibold text-indigo-700'
                        : 'border-transparent font-medium text-slate-600 hover:text-slate-900'
                    }`}
                    onClick={() => !selected && selectTab(item.page)}
                    onKeyDown={event => {
                      const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0
                      if (!step) return
                      event.preventDefault()
                      const next = (index + step + visibleSections.length) % visibleSections.length
                      ;(event.currentTarget.parentElement?.children[next] as HTMLElement | undefined)?.focus()
                      selectTab(visibleSections[next].page)
                    }}
                  >
                    {item.title}
                  </button>
                )
              })}
            </div>
          )}
          {visibleSections.length === 1 && (
            <h3 className="px-1 text-sm font-semibold text-slate-900">{section.title}</h3>
          )}
          <div
            key={`${section.page}?${opening}`}
            id={`record-section-${section.page}`}
            {...(visibleSections.length > 1 && {
              role: 'tabpanel',
              'aria-labelledby': `record-tab-${section.page}`,
            })}
          >
            {active.error ? (
              <ErrorDisplay
                title={`Cannot open ${section.title}`}
                message={active.error.message}
                details={active.error}
              />
            ) : String(active.config!.page.type).toLowerCase() === 'table' ? (
              <DynamicTable
                pageName={section.page}
                urlParams={sectionParams}
                onParamsChange={next =>
                  setSectionStates(states => ({ ...states, [section.page]: { opening, params: next.toString() } }))
                }
                resolvedConfig={active.config}
                refreshToken={sectionToken + refreshToken}
                record={recordContext}
              />
            ) : (
              <DynamicForm
                pageName={section.page}
                urlParams={sectionParams}
                resolvedConfig={active.config}
                refreshToken={refreshToken}
                record={recordContext}
              />
            )}
          </div>
        </div>
      )}
    </div>
  )
}
