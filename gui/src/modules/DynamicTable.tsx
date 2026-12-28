import { useColumnLayout } from '../components/ColumnDesigner'
import type { LayoutEditing } from '../components/LayoutActions'
import { alertDialog, confirmDialog } from '../lib/dialogs'
import { DelayedLoading } from '../components/core/DelayedLoading'
import { behaviorState, type ConditionalBehavior, type RecordContext } from '../lib/pageConditions'
import { StatusBadge, type StatusMapping } from '../components/core/StatusBadge'
import React, { useState, useEffect, useMemo, useRef } from 'react'
import { Filter as FilterIcon } from 'lucide-react'
import {
  flexRender,
  getCoreRowModel,
  getSortedRowModel,
  SortingState,
  useReactTable,
  ColumnDef,
  PaginationState,
} from '@tanstack/react-table'
import {
  createTableView,
  deleteTableView,
  executePageButtonAction,
  getPageConfig,
  getTableData,
  listTableViews,
  updateTableView,
  type ActionSelectionMode,
  type ButtonActionConfig,
  type PageConfig,
  type DataTableParams,
  type PageButtonActionResponse,
  type TableViewListResponse,
  type TableViewState,
  type TableViewSummary,
} from '../lib/api'
import { HttpError } from '../lib/http'
import { summarizeTablePagination } from '../lib/tablePagination'
import {
  buildLinkHref as buildConfiguredLinkHref,
  type LinkPage,
  openLink,
  openNavigation,
  shouldShowViews,
  VIEW_DEFAULT_VALUE,
  VIEW_NONE_VALUE,
} from '../lib/linkBuilder'
import { usePageSystem } from '../providers/PageSystemContext'
import { renderMessageTemplate, showActionMessage } from '../lib/actionMessage'
import { keepSelectedRows } from '../lib/rowSelection'
import { ErrorDisplay } from '../components/core/ErrorDisplay'
import { getButtonTextColour } from '../lib/buttonStyle'
import TableDownload from './TableDownload'
import TableToolbar, { type TableToolbarAction } from './TableToolbar'
import PageParameterBar, { filterParameters, shownParameters } from '../components/PageParameterBar'
import { toolbarFieldClass } from '../components/core/ToolbarControls'

// Custom hook to handle clicks outside of the filter popover
function useOnClickOutside(ref: React.RefObject<HTMLDivElement>, handler: (event: MouseEvent | TouchEvent) => void) {
  useEffect(() => {
    const listener = (event: MouseEvent | TouchEvent) => {
      if (!ref.current || ref.current.contains(event.target as Node)) {
        return
      }
      handler(event)
    }
    document.addEventListener('mousedown', listener)
    document.addEventListener('touchstart', listener)
    return () => {
      document.removeEventListener('mousedown', listener)
      document.removeEventListener('touchstart', listener)
    }
  }, [ref, handler])
}

function hasActiveTextSelection() {
  const selection = window.getSelection?.()
  return Boolean(selection && !selection.isCollapsed && selection.toString().length > 0)
}

function hasTextSelectionWithin(element: HTMLElement) {
  if (!hasActiveTextSelection()) return false

  const selection = window.getSelection?.()
  if (!selection) return false

  const anchorNode = selection.anchorNode
  const focusNode = selection.focusNode
  return Boolean((anchorNode && element.contains(anchorNode)) || (focusNode && element.contains(focusNode)))
}

type DynamicTableProps = {
  layoutEditing?: LayoutEditing
  pageName: string
  urlParams?: URLSearchParams
  onParamsChange?: (params: URLSearchParams) => void
  onConfigLoaded?: (config: PageConfig) => void
  configOverride?: PageConfig | null
  resolvedConfig?: PageConfig | null
  refreshToken?: number
  fitContainer?: boolean
  /** Set when this table is a section of a record page. */
  record?: RecordContext
}

export type TableColumn = {
  title: string
  visible: boolean
  sort_order?: number
  /** Another column of the query to order by, when this one holds words such as "Mon 04 Jan". */
  sort_by?: string
  type?: string
  filter_type?: 'string' | 'number' | 'date'
  display_type?: 'text' | 'number' | 'percentage' | 'date' | 'datetime' | 'status'
  status_values?: StatusMapping
  decimal_places?: number
  show_progress_bar?: boolean
  date_style?: 'short' | 'medium' | 'long' | 'full'
  time_style?: 'short' | 'medium' | 'long'
  link?:
    | {
        link_page?: LinkPage
        parameters?: Record<string, string>
      }
    | string
}

function parseTableDate(value: unknown): Date | null {
  if (value instanceof Date) return Number.isNaN(value.getTime()) ? null : value
  if (typeof value !== 'string' && typeof value !== 'number') return null

  const textValue = String(value).trim()
  if (!textValue) return null

  // PostgreSQL timestamps without a timezone are warehouse-local wall-clock
  // values. Constructing them from their parts avoids browsers treating a
  // date-only value as UTC and shifting it to the previous day.
  const localTimestamp = textValue.match(
    /^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,3}))?)?)?$/
  )
  if (localTimestamp) {
    const [, year, month, day, hour = '0', minute = '0', second = '0', milliseconds = '0'] = localTimestamp
    const parsed = new Date(
      Number(year),
      Number(month) - 1,
      Number(day),
      Number(hour),
      Number(minute),
      Number(second),
      Number(milliseconds.padEnd(3, '0'))
    )
    return Number.isNaN(parsed.getTime()) ? null : parsed
  }

  const parsed = new Date(textValue)
  return Number.isNaN(parsed.getTime()) ? null : parsed
}

function normalizedDecimalPlaces(value: unknown): number | undefined {
  if (typeof value !== 'number' || !Number.isFinite(value)) return undefined
  return Math.min(Math.max(Math.round(value), 0), 6)
}

function formatNumericColumnValue(value: unknown, config: TableColumn): string | null {
  if (value === null || value === undefined || String(value).trim() === '') return ''
  const numericValue = typeof value === 'number' ? value : Number(String(value).replace(/,/g, '').trim())
  if (!Number.isFinite(numericValue)) return null

  const decimalPlaces = normalizedDecimalPlaces(config.decimal_places)
  return new Intl.NumberFormat(undefined, {
    minimumFractionDigits: decimalPlaces,
    maximumFractionDigits: decimalPlaces ?? 2,
  }).format(numericValue)
}

function formatDateColumnValue(value: unknown, config: TableColumn): string | null {
  if (value === null || value === undefined || String(value).trim() === '') return ''
  const parsed = parseTableDate(value)
  if (!parsed) return null

  const includeTime = config.display_type === 'datetime'
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: config.date_style || 'medium',
    ...(includeTime ? { timeStyle: config.time_style || 'short' } : {}),
  }).format(parsed)
}

export function TableColumnValue({ value, config }: { value: unknown; config: TableColumn }) {
  const fallback = String(value ?? '').trim()

  if (config.display_type === 'status') return <StatusBadge value={value} mapping={config.status_values} />

  if (config.display_type === 'number') {
    return <>{formatNumericColumnValue(value, config) ?? fallback}</>
  }

  if (config.display_type === 'percentage') {
    const formatted = formatNumericColumnValue(value, config)
    if (formatted === null) return <>{fallback}</>
    if (formatted === '') return null

    const numericValue = typeof value === 'number' ? value : Number(String(value).replace(/,/g, '').trim())
    const progressValue = Math.min(Math.max(numericValue, 0), 100)
    const label = `${formatted}%`

    if (config.show_progress_bar === false) {
      return <span className="tabular-nums">{label}</span>
    }

    return (
      <div className="flex min-w-[128px] items-center gap-2" data-column-display-type="percentage">
        <div
          className="h-2 w-20 overflow-hidden rounded-full bg-slate-200"
          role="progressbar"
          aria-label={label}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={progressValue}
        >
          <div className="h-full rounded-full bg-indigo-500" style={{ width: `${progressValue}%` }} />
        </div>
        <span className="tabular-nums">{label}</span>
      </div>
    )
  }

  if (config.display_type === 'date' || config.display_type === 'datetime') {
    const formatted = formatDateColumnValue(value, config)
    return (
      <span title={fallback} data-column-display-type={config.display_type}>
        {formatted ?? fallback}
      </span>
    )
  }

  return <>{fallback}</>
}

type ButtonConfig = ConditionalBehavior & {
  key: string
  title?: string
  display_mode?: string
  sort_order?: number
  colour?: string
  action?: ButtonActionConfig
  link?: any
}

// Mirrors SELECT_ALL_LIMIT in Web/page_system/rendering/helpers/button_actions.py.
const SELECT_ALL_LIMIT = 5000
const FILTER_MENU_WIDTH = 320 // Tailwind w-80
const FILTER_MENU_ESTIMATED_HEIGHT = 420
const FILTER_MENU_VIEWPORT_PADDING = 8
const TABLE_QUERY_KEYS = ['page', 'page_size', 'sort_column', 'sort_dir', 'filters', 'hidden_columns', 'view']
const CUSTOM_VIEW_VALUE = '__custom__'

type ViewSelection = number | typeof VIEW_NONE_VALUE | typeof VIEW_DEFAULT_VALUE | null

type FilterOperator =
  | 'is-like'
  | 'is-not-like'
  | 'is-exactly'
  | 'not-equal-to'
  | 'more-than'
  | 'less-than'
  | 'equal-to'
  | 'is-blank'
  | 'is-not-blank'
  | 'relative-date'
  | 'relative-time'
  | 'on-date'
  | 'not-on-date'
  | 'on-datetime'
  | 'not-on-datetime'
  | 'on-or-after-date'
  | 'on-or-after-time'
  | 'on-or-before-date'
  | 'on-or-before-time'
  | 'between-dates'
  | 'between-times'

type RangeFilterValue = {
  from: string
  to: string
}

type RelativeDateFilterValue = {
  mode: 'last' | 'next' | 'this'
  amount: number
  unit: 'days' | 'weeks' | 'months' | 'years'
  include_today: boolean
}

type RelativeTimeFilterValue = {
  mode: 'last' | 'next'
  amount: number
  unit: 'minutes' | 'hours'
}

type FilterCondition = {
  type: FilterOperator
  value: string | number | RangeFilterValue | RelativeDateFilterValue | RelativeTimeFilterValue
}

type ColumnFilterGroup = { operator: 'and' | 'or'; conditions: FilterCondition[] }
type ColumnFilter = FilterCondition | ColumnFilterGroup
const MAX_COLUMN_CONDITIONS = 20

const VALID_FILTER_OPERATORS: FilterOperator[] = [
  'is-like',
  'is-not-like',
  'is-exactly',
  'not-equal-to',
  'more-than',
  'less-than',
  'equal-to',
  'is-blank',
  'is-not-blank',
  'relative-date',
  'relative-time',
  'on-date',
  'not-on-date',
  'on-datetime',
  'not-on-datetime',
  'on-or-after-date',
  'on-or-after-time',
  'on-or-before-date',
  'on-or-before-time',
  'between-dates',
  'between-times',
]

function normalizeLegacyFilterType(filterType: string | undefined): FilterOperator {
  if (filterType === 'on') return 'on-date'
  if (filterType === 'on-or-after') return 'on-or-after-date'
  if (filterType === 'on-or-before') return 'on-or-before-date'
  if (filterType === 'between') return 'between-dates'
  if (filterType === 'not-on') return 'not-on-date'
  if (filterType === 'not-equal') return 'not-equal-to'
  if (filterType && VALID_FILTER_OPERATORS.includes(filterType as FilterOperator)) {
    return filterType as FilterOperator
  }
  return 'is-like'
}

function isRangeOperator(filterType: string | undefined): filterType is 'between-dates' | 'between-times' {
  return filterType === 'between-dates' || filterType === 'between-times'
}

function isBlankOperator(filterType: string | undefined): filterType is 'is-blank' | 'is-not-blank' {
  return filterType === 'is-blank' || filterType === 'is-not-blank'
}

function isRelativeDateOperator(filterType: string | undefined): filterType is 'relative-date' {
  return filterType === 'relative-date'
}

function isRelativeTimeOperator(filterType: string | undefined): filterType is 'relative-time' {
  return filterType === 'relative-time'
}

function getEmptyFilterValue(
  filterType: FilterOperator
): string | RangeFilterValue | RelativeDateFilterValue | RelativeTimeFilterValue {
  if (isRangeOperator(filterType)) {
    return { from: '', to: '' }
  }
  if (isRelativeDateOperator(filterType)) {
    return { mode: 'last', amount: 1, unit: 'days', include_today: true }
  }
  if (isRelativeTimeOperator(filterType)) {
    return { mode: 'next', amount: 60, unit: 'minutes' }
  }
  return ''
}

function normalizeFilterValue(
  filterType: FilterOperator,
  value: unknown
): string | number | RangeFilterValue | RelativeDateFilterValue | RelativeTimeFilterValue {
  if (isRangeOperator(filterType)) {
    const rangeValue = value && typeof value === 'object' ? (value as Partial<RangeFilterValue>) : {}
    return {
      from: typeof rangeValue.from === 'string' ? rangeValue.from : '',
      to: typeof rangeValue.to === 'string' ? rangeValue.to : '',
    }
  }

  if (isRelativeDateOperator(filterType)) {
    const relativeValue = value && typeof value === 'object' ? (value as Partial<RelativeDateFilterValue>) : {}
    return {
      mode: relativeValue.mode === 'next' || relativeValue.mode === 'this' ? relativeValue.mode : 'last',
      amount:
        typeof relativeValue.amount === 'number' && Number.isFinite(relativeValue.amount) ? relativeValue.amount : 1,
      unit:
        relativeValue.unit === 'weeks' || relativeValue.unit === 'months' || relativeValue.unit === 'years'
          ? relativeValue.unit
          : 'days',
      include_today: typeof relativeValue.include_today === 'boolean' ? relativeValue.include_today : true,
    }
  }

  if (isRelativeTimeOperator(filterType)) {
    const relativeValue = value && typeof value === 'object' ? (value as Partial<RelativeTimeFilterValue>) : {}
    return {
      mode: relativeValue.mode === 'last' ? 'last' : 'next',
      amount:
        typeof relativeValue.amount === 'number' && Number.isFinite(relativeValue.amount) ? relativeValue.amount : 60,
      unit: relativeValue.unit === 'hours' ? 'hours' : 'minutes',
    }
  }

  if (isBlankOperator(filterType)) {
    return ''
  }

  if (typeof value === 'number') return value
  if (typeof value === 'string') return value
  return ''
}

function normalizeFilterCondition(rawCondition: unknown, fallbackType: FilterOperator): FilterCondition {
  const raw = rawCondition && typeof rawCondition === 'object' ? (rawCondition as Partial<FilterCondition>) : {}
  const type = normalizeLegacyFilterType(typeof raw.type === 'string' ? raw.type : fallbackType)
  return {
    type,
    value: normalizeFilterValue(type, raw.value),
  }
}

function normalizeColumnFilter(raw: unknown, fallbackType: FilterOperator): ColumnFilterGroup {
  if (raw && typeof raw === 'object' && 'conditions' in raw && Array.isArray(raw.conditions)) {
    return {
      operator: 'operator' in raw && raw.operator === 'or' ? 'or' : 'and',
      conditions: raw.conditions.map(condition => normalizeFilterCondition(condition, fallbackType)),
    }
  }
  return { operator: 'and', conditions: [normalizeFilterCondition(raw, fallbackType)] }
}

function compactColumnFilter(group: ColumnFilterGroup): ColumnFilter {
  return group.conditions.length === 1 ? group.conditions[0] : group
}

function formatColumnFilterSummary(filter: ColumnFilter | undefined): string {
  if (!filter) return ''
  const group = normalizeColumnFilter(filter, 'is-like')
  return group.conditions.map(formatFilterSummary).join(group.operator === 'or' ? ' OR ' : ' AND ')
}

function normalizeFiltersObject(rawFilters: unknown): Record<string, ColumnFilter> {
  if (!rawFilters || typeof rawFilters !== 'object' || Array.isArray(rawFilters)) return {}

  const filters: Record<string, ColumnFilter> = {}
  Object.entries(rawFilters as Record<string, unknown>).forEach(([key, value]) => {
    filters[key] = compactColumnFilter(normalizeColumnFilter(value, 'is-like'))
  })
  return filters
}

function hasTimeComponent(dbType?: string): boolean {
  if (!dbType) return false
  const t = dbType.toLowerCase()
  return /(timestamp|timestamptz|time)/.test(t)
}

function filterNeedsValue(filterType: FilterOperator): boolean {
  return !isBlankOperator(filterType)
}

function isFilterConditionComplete(condition: FilterCondition): boolean {
  if (!filterNeedsValue(condition.type)) return true
  if (isRelativeDateOperator(condition.type)) {
    const value = condition.value as RelativeDateFilterValue
    if (value.mode === 'this') return true
    return Number.isFinite(value.amount) && value.amount > 0
  }
  if (isRelativeTimeOperator(condition.type)) {
    const value = condition.value as RelativeTimeFilterValue
    return Number.isFinite(value.amount) && value.amount > 0
  }
  if (isRangeOperator(condition.type)) {
    return Boolean(
      condition.value &&
      typeof condition.value === 'object' &&
      'from' in condition.value &&
      'to' in condition.value &&
      condition.value.from &&
      condition.value.to
    )
  }
  return String(condition.value ?? '').trim().length > 0
}

function getOperatorLabel(filterType: FilterOperator): string {
  switch (filterType) {
    case 'is-like':
      return 'Contains'
    case 'is-not-like':
      return 'Does not contain'
    case 'is-exactly':
      return 'Is exactly'
    case 'not-equal-to':
      return 'Does not equal'
    case 'more-than':
      return 'More than'
    case 'less-than':
      return 'Less than'
    case 'equal-to':
      return 'Equal to'
    case 'is-blank':
      return 'Is blank'
    case 'is-not-blank':
      return 'Is not blank'
    case 'relative-date':
      return 'Relative date'
    case 'relative-time':
      return 'Relative time'
    case 'on-date':
      return 'Is on date'
    case 'not-on-date':
      return 'Is not on date'
    case 'on-datetime':
      return 'Is exactly'
    case 'not-on-datetime':
      return 'Does not equal'
    case 'on-or-after-date':
      return 'On or after date'
    case 'on-or-after-time':
      return 'On or after time'
    case 'on-or-before-date':
      return 'On or before date'
    case 'on-or-before-time':
      return 'On or before time'
    case 'between-dates':
      return 'Between dates'
    case 'between-times':
      return 'Between times'
    default:
      return filterType
  }
}

function formatFilterSummary(condition: FilterCondition | undefined): string {
  if (!condition) return ''
  const label = getOperatorLabel(condition.type)
  if (!filterNeedsValue(condition.type)) return label
  if (isRelativeDateOperator(condition.type)) {
    const value = condition.value as RelativeDateFilterValue
    if (value.mode === 'this') return `${label}: this ${value.unit}`
    return `${label}: ${value.mode} ${value.amount} ${value.unit}${value.include_today ? ' incl. today' : ''}`
  }
  if (isRelativeTimeOperator(condition.type)) {
    const value = condition.value as RelativeTimeFilterValue
    return `${label}: ${value.mode} ${value.amount} ${value.unit}`
  }
  if (isRangeOperator(condition.type)) {
    const value = condition.value as RangeFilterValue
    if (!value.from && !value.to) return label
    return `${label}: ${value.from || '?'} to ${value.to || '?'}`
  }
  const value = String(condition.value ?? '').trim()
  return value ? `${label}: ${value}` : label
}

function getInputType(
  category: 'number' | 'date' | 'string',
  dbType: string | undefined,
  filterType: FilterOperator
): 'number' | 'date' | 'datetime-local' | 'text' {
  if (category === 'number') return 'number'
  if (category !== 'date') return 'text'
  if (
    filterType === 'on-datetime' ||
    filterType === 'not-on-datetime' ||
    filterType === 'on-or-after-time' ||
    filterType === 'on-or-before-time' ||
    filterType === 'between-times'
  ) {
    return hasTimeComponent(dbType) ? 'datetime-local' : 'date'
  }
  return 'date'
}

function parseSortingFromParams(params?: URLSearchParams): SortingState {
  const sortCol = params?.get('sort_column')
  const sortDir = params?.get('sort_dir')
  if (sortCol && sortDir) {
    return [{ id: sortCol, desc: sortDir === 'desc' }]
  }
  return []
}

function parsePaginationFromParams(params?: URLSearchParams): PaginationState {
  const page = params?.get('page')
  const pageSize = params?.get('page_size')
  return {
    pageIndex: page ? Math.max(parseInt(page, 10) - 1, 0) : 0,
    pageSize: pageSize ? Math.max(parseInt(pageSize, 10), 1) : 20,
  }
}

function FilterConditionEditor({
  condition,
  allowedOps,
  category,
  dbType,
  statusValues,
  columnKey,
  onChange,
  onApply,
  canApply,
}: {
  condition: FilterCondition
  allowedOps: FilterOperator[]
  category: 'number' | 'date' | 'string'
  dbType?: string
  statusValues?: StatusMapping
  columnKey: string
  onChange: (condition: FilterCondition) => void
  onApply: () => void
  canApply: boolean
}) {
  const effectiveType = allowedOps.includes(condition.type) ? condition.type : allowedOps[0]
  const normalizedDraft = normalizeFilterCondition(condition, effectiveType)
  const hasStatusValues = !!statusValues && Object.keys(statusValues).length > 0
  return (
    <>
      <select
        aria-label="Condition operator"
        className="border rounded px-1.5 py-1 text-sm w-full mb-2"
        value={effectiveType}
        onChange={e => {
          const nextType = e.target.value as FilterOperator
          onChange(normalizeFilterCondition({ type: nextType, value: normalizedDraft.value }, nextType))
        }}
      >
        {allowedOps.map(op => (
          <option key={op} value={op}>
            {getOperatorLabel(op)}
          </option>
        ))}
      </select>
      {filterNeedsValue(effectiveType) ? (
        hasStatusValues && (effectiveType === 'is-exactly' || effectiveType === 'not-equal-to') ? (
          <select
            aria-label={`Status value for ${columnKey}`}
            className="border rounded px-2 py-1 text-sm w-full"
            value={String(normalizedDraft.value ?? '')}
            onChange={e => onChange({ type: effectiveType, value: e.target.value })}
          >
            <option value="">Select a status</option>
            {String(normalizedDraft.value ?? '') !== '' &&
              !Object.prototype.hasOwnProperty.call(statusValues, String(normalizedDraft.value)) && (
                <option value={String(normalizedDraft.value)}>{String(normalizedDraft.value)}</option>
              )}
            {Object.entries(statusValues!).map(([value, entry]) => (
              <option key={value} value={value}>
                {entry.label}
              </option>
            ))}
          </select>
        ) : isRelativeDateOperator(effectiveType) ? (
          <div className="space-y-2">
            <select
              className="border rounded px-2 py-1 text-sm w-full"
              value={(normalizedDraft.value as RelativeDateFilterValue).mode}
              onChange={e =>
                onChange({
                  type: effectiveType,
                  value: {
                    ...(normalizedDraft.value as RelativeDateFilterValue),
                    mode: e.target.value as RelativeDateFilterValue['mode'],
                  },
                })
              }
            >
              <option value="last">In the last</option>
              <option value="next">In the next</option>
              <option value="this">In this</option>
            </select>
            {(normalizedDraft.value as RelativeDateFilterValue).mode !== 'this' && (
              <input
                className="border rounded px-2 py-1 text-sm w-full"
                type="number"
                min="1"
                step="1"
                value={(normalizedDraft.value as RelativeDateFilterValue).amount}
                onChange={e =>
                  onChange({
                    type: effectiveType,
                    value: {
                      ...(normalizedDraft.value as RelativeDateFilterValue),
                      amount: Math.max(1, Number.parseInt(e.target.value || '1', 10) || 1),
                    },
                  })
                }
              />
            )}
            <select
              className="border rounded px-2 py-1 text-sm w-full"
              value={(normalizedDraft.value as RelativeDateFilterValue).unit}
              onChange={e =>
                onChange({
                  type: effectiveType,
                  value: {
                    ...(normalizedDraft.value as RelativeDateFilterValue),
                    unit: e.target.value as RelativeDateFilterValue['unit'],
                  },
                })
              }
            >
              <option value="days">Days</option>
              <option value="weeks">Weeks</option>
              <option value="months">Months</option>
              <option value="years">Years</option>
            </select>
            {(normalizedDraft.value as RelativeDateFilterValue).mode !== 'this' && (
              <label className="flex items-center gap-2 text-xs text-slate-700">
                <input
                  type="checkbox"
                  className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                  checked={(normalizedDraft.value as RelativeDateFilterValue).include_today}
                  onChange={e =>
                    onChange({
                      type: effectiveType,
                      value: {
                        ...(normalizedDraft.value as RelativeDateFilterValue),
                        include_today: e.target.checked,
                      },
                    })
                  }
                />
                <span>Include today</span>
              </label>
            )}
          </div>
        ) : isRelativeTimeOperator(effectiveType) ? (
          <div className="space-y-2">
            <select
              className="border rounded px-2 py-1 text-sm w-full"
              value={(normalizedDraft.value as RelativeTimeFilterValue).mode}
              onChange={e =>
                onChange({
                  type: effectiveType,
                  value: {
                    ...(normalizedDraft.value as RelativeTimeFilterValue),
                    mode: e.target.value as RelativeTimeFilterValue['mode'],
                  },
                })
              }
            >
              <option value="last">In the last</option>
              <option value="next">In the next</option>
            </select>
            <input
              className="border rounded px-2 py-1 text-sm w-full"
              type="number"
              min="1"
              step="1"
              value={(normalizedDraft.value as RelativeTimeFilterValue).amount}
              onChange={e =>
                onChange({
                  type: effectiveType,
                  value: {
                    ...(normalizedDraft.value as RelativeTimeFilterValue),
                    amount: Math.max(1, Number.parseInt(e.target.value || '1', 10) || 1),
                  },
                })
              }
            />
            <select
              className="border rounded px-2 py-1 text-sm w-full"
              value={(normalizedDraft.value as RelativeTimeFilterValue).unit}
              onChange={e =>
                onChange({
                  type: effectiveType,
                  value: {
                    ...(normalizedDraft.value as RelativeTimeFilterValue),
                    unit: e.target.value as RelativeTimeFilterValue['unit'],
                  },
                })
              }
            >
              <option value="minutes">Minutes</option>
              <option value="hours">Hours</option>
            </select>
          </div>
        ) : isRangeOperator(effectiveType) ? (
          <div className="space-y-2">
            <input
              className="border rounded px-2 py-1 text-sm w-full"
              placeholder={
                getInputType(category, dbType, effectiveType) === 'datetime-local'
                  ? 'Start date and time'
                  : 'Start date'
              }
              type={getInputType(category, dbType, effectiveType)}
              value={(normalizedDraft.value as RangeFilterValue).from}
              onChange={e =>
                onChange({
                  type: effectiveType,
                  value: {
                    ...(normalizedDraft.value as RangeFilterValue),
                    from: e.target.value,
                  },
                })
              }
            />
            <input
              className="border rounded px-2 py-1 text-sm w-full"
              placeholder={
                getInputType(category, dbType, effectiveType) === 'datetime-local' ? 'End date and time' : 'End date'
              }
              type={getInputType(category, dbType, effectiveType)}
              value={(normalizedDraft.value as RangeFilterValue).to}
              onChange={e =>
                onChange({
                  type: effectiveType,
                  value: {
                    ...(normalizedDraft.value as RangeFilterValue),
                    to: e.target.value,
                  },
                })
              }
            />
          </div>
        ) : (
          <input
            className="border rounded px-2 py-1 text-sm w-full"
            placeholder={
              category === 'date'
                ? getInputType(category, dbType, effectiveType) === 'datetime-local'
                  ? 'YYYY-MM-DDThh:mm'
                  : 'YYYY-MM-DD'
                : 'Value'
            }
            type={getInputType(category, dbType, effectiveType)}
            value={normalizedDraft.value as string | number}
            onChange={e => onChange({ type: effectiveType, value: e.target.value })}
            onKeyDown={e => {
              if (e.key === 'Enter' && canApply) onApply()
            }}
          />
        )
      ) : (
        <div className="rounded border border-dashed border-slate-200 bg-slate-50 px-2 py-2 text-xs text-slate-600">
          This filter does not need a value.
        </div>
      )}
    </>
  )
}

function parseFiltersFromParams(params?: URLSearchParams): Record<string, ColumnFilter> {
  const raw = params?.get('filters')
  if (!raw) return {}
  try {
    const parsed = JSON.parse(raw)
    return normalizeFiltersObject(parsed)
  } catch {
    return {}
  }
}

function parseHiddenColumnsFromParams(params?: URLSearchParams): string[] {
  const raw = params?.get('hidden_columns')
  if (!raw) return []
  try {
    const parsed = JSON.parse(raw)
    if (Array.isArray(parsed)) return parsed.filter((value): value is string => typeof value === 'string')
  } catch {
    return raw
      .split(',')
      .map(value => value.trim())
      .filter(Boolean)
  }
  return []
}

function parseViewSelectionFromParams(params?: URLSearchParams): ViewSelection {
  const raw = params?.get('view')
  if (!raw) return null
  if (raw === VIEW_NONE_VALUE || raw === '__none__') return VIEW_NONE_VALUE
  if (raw === VIEW_DEFAULT_VALUE) return VIEW_DEFAULT_VALUE
  const parsed = Number(raw)
  return Number.isFinite(parsed) ? parsed : null
}

function hasExplicitNoView(params?: URLSearchParams): boolean {
  return parseViewSelectionFromParams(params) === VIEW_NONE_VALUE
}

function hasExplicitDefaultView(params?: URLSearchParams): boolean {
  return parseViewSelectionFromParams(params) === VIEW_DEFAULT_VALUE
}

function hasExplicitTableState(params?: URLSearchParams): boolean {
  if (!params) return false
  return Boolean(
    params.get('sort_column') || params.get('sort_dir') || params.get('filters') || params.get('hidden_columns')
  )
}

function dedupeStrings(values: string[]): string[] {
  return Array.from(new Set(values.filter(Boolean)))
}

function comparableViewState(state: TableViewState): string {
  return JSON.stringify({
    sort_column: state.sort_column || '',
    sort_dir: state.sort_column ? state.sort_dir || 'asc' : '',
    filters: Object.entries(normalizeFiltersObject(state.filters)).sort(([a], [b]) => a.localeCompare(b)),
    hidden_columns: dedupeStrings(state.hidden_columns || []).sort(),
  })
}

export default function DynamicTable({
  pageName,
  urlParams,
  onParamsChange,
  onConfigLoaded,
  configOverride,
  resolvedConfig,
  layoutEditing,
  refreshToken,
  fitContainer = false,
  record,
}: DynamicTableProps) {
  const { openOverlay, closeAllOverlays, dataRefreshToken, refreshData, showFlash } = usePageSystem()
  const browserTimeZone = useMemo(() => {
    try {
      return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
    } catch {
      return 'UTC'
    }
  }, [])
  const [fetchedConfig, setFetchedConfig] = useState<PageConfig | null>(null)
  const pageConfig = configOverride || resolvedConfig || fetchedConfig
  const [data, setData] = useState<any[]>([])
  const [loading, setLoading] = useState(true)
  const [smoothLoading, setSmoothLoading] = useState(false)
  // A button's action is on its way; another must wait for its answer.
  const [running, setRunning] = useState(false)
  type TableError = { message: string; status?: number; data?: unknown }
  const [error, setError] = useState<TableError | null>(null)
  const [selectedRowIds, setSelectedRowIds] = useState<string[]>([])
  // Every row matching the search and filters, on this page or not (elements.table.select_all).
  const [allMatching, setAllMatching] = useState(false)
  const rowMouseDownRef = useRef<{ rowId: string; x: number; y: number } | null>(null)
  const [viewsData, setViewsData] = useState<TableViewListResponse | null>(null)
  const viewsPage = useRef(pageName)
  const [viewsLoading, setViewsLoading] = useState(false)
  const [viewsReadyPage, setViewsReadyPage] = useState<string | null>(null)
  const [viewBusy, setViewBusy] = useState<'create' | 'update' | 'delete' | null>(null)
  const [selectedViewId, setSelectedViewId] = useState<number | null>(() => {
    const selection = parseViewSelectionFromParams(urlParams)
    return typeof selection === 'number' ? selection : null
  })
  const [viewPanelMode, setViewPanelMode] = useState<'menu' | 'create' | 'edit' | null>(null)
  const [viewNameDraft, setViewNameDraft] = useState('')
  const [viewScopeDraft, setViewScopeDraft] = useState<'GLOBAL' | 'USER'>('USER')
  const [viewDefaultDraft, setViewDefaultDraft] = useState(false)
  const [viewHiddenColumnsDraft, setViewHiddenColumnsDraft] = useState<string[]>([])

  // Initialize table state from URL parameters
  const [sorting, setSorting] = useState<SortingState>(() => parseSortingFromParams(urlParams))

  const [pagination, setPagination] = useState<PaginationState>(() => parsePaginationFromParams(urlParams))

  const [totalRecords, setTotalRecords] = useState(0)
  const [draw, setDraw] = useState(1)
  // elements.table.refresh: reload rows every N seconds (see the effect below).
  const [autoRefreshToken, setAutoRefreshToken] = useState(0)
  const silentReload = useRef(false)
  const keepSelection = useRef(false)
  // elements.table.search_columns: one box matching any of those columns.
  const [searchDraft, setSearchDraft] = useState('')
  const [searchTerm, setSearchTerm] = useState('')
  const rowRequestsInFlight = useRef(0)

  const [filtersObj, setFiltersObj] = useState<Record<string, ColumnFilter>>(() => parseFiltersFromParams(urlParams))
  const lastRequest = useRef<DataTableParams>({})
  const [hiddenColumns, setHiddenColumns] = useState<string[]>(() => parseHiddenColumnsFromParams(urlParams))
  const filters = useMemo(() => JSON.stringify(filtersObj), [filtersObj])
  const [openFilterColumn, setOpenFilterColumn] = useState<string | null>(null)
  const [filterDrafts, setFilterDrafts] = useState<Record<string, ColumnFilterGroup>>({})
  const [filterPosition, setFilterPosition] = useState<{ top: number; left: number } | null>(null)

  const filterMenuRef = useRef<HTMLDivElement>(null)
  const viewPanelRef = useRef<HTMLDivElement>(null)
  const rootRef = useRef<HTMLDivElement | null>(null)

  useOnClickOutside(filterMenuRef, () => {
    setOpenFilterColumn(null)
    setFilterPosition(null)
  })
  useOnClickOutside(viewPanelRef, () => setViewPanelMode(null))

  // Note: we intentionally don't auto-close the filter toolbar on outside click
  // to avoid losing focus while editing values. Use the Close button explicitly.

  // Update URL when table state changes
  const updateUrlParams = (
    newSorting: SortingState,
    newPagination: PaginationState,
    newFilters: string,
    newHiddenColumns: string[],
    nextViewSelection: ViewSelection,
    explicitState = false
  ) => {
    if (!onParamsChange) return

    const currentParams = urlParams ?? new URLSearchParams(window.location.hash.split('?')[1] || '')
    const liveParams = new URLSearchParams(currentParams)
    TABLE_QUERY_KEYS.forEach(key => liveParams.delete(key))

    // Add pagination
    if (newPagination.pageIndex > 0) {
      liveParams.set('page', (newPagination.pageIndex + 1).toString()) // Convert to 1-based
    }
    if (newPagination.pageSize !== 20) {
      liveParams.set('page_size', newPagination.pageSize.toString())
    }

    // Add sorting
    if (newSorting.length > 0) {
      const sort = newSorting[0]
      liveParams.set('sort_column', sort.id)
      liveParams.set('sort_dir', sort.desc ? 'desc' : 'asc')
    }

    // Add filters
    if (newFilters && newFilters !== '{}') {
      liveParams.set('filters', newFilters)
    } else if (explicitState || hasExplicitTableState(currentParams)) {
      // An empty draft must not reload the saved filters after navigation.
      liveParams.set('filters', '{}')
    }

    if (newHiddenColumns.length > 0) {
      liveParams.set('hidden_columns', JSON.stringify(dedupeStrings(newHiddenColumns)))
    }

    if (nextViewSelection === VIEW_NONE_VALUE) {
      liveParams.set('view', VIEW_NONE_VALUE)
    } else if (nextViewSelection === VIEW_DEFAULT_VALUE) {
      liveParams.set('view', VIEW_DEFAULT_VALUE)
    } else if (nextViewSelection != null) {
      liveParams.set('view', String(nextViewSelection))
    }

    // Restoring a saved view can produce the URL we already have. Navigating
    // again remounts the page, which restores the view and starts a reload loop.
    if (liveParams.toString() !== currentParams.toString()) onParamsChange(liveParams)
  }

  // Build an href for a link object or string. Supports legacy and new mapping shapes.
  const buildLinkHref = (link: any, rowOriginal?: any): string => buildConfiguredLinkHref(link, rowOriginal, pageParams)

  // Normalize button display mode to legacy semantics used by Flask templates
  const normalizeButtonMode = (mode?: string): 'ALWAYS' | 'LINE_SELECTED' | 'LINE_UNSELECTED' => {
    if (!mode) return 'ALWAYS'
    const m = String(mode).toUpperCase()
    if (m === 'ALWAYS' || m === 'LINE_SELECTED' || m === 'LINE_UNSELECTED') return m as any
    // Map React editor options
    if (m === 'TOOLBAR') return 'ALWAYS'
    if (m === 'ROW') return 'LINE_SELECTED'
    if (m === 'INLINE') return 'ALWAYS' // treat as toolbar for now
    return 'ALWAYS'
  }

  const linkRequiresSelectedRow = (link: any): boolean => {
    if (!link || typeof link !== 'object') return false
    if (link.link_page && typeof link.link_page === 'object') {
      const pageSource = String(link.link_page.type || '').toLowerCase()
      if (pageSource === 'table_column' || pageSource === 'column') return true
    }
    const mappings = link.parameters && typeof link.parameters === 'object' ? link.parameters : {}
    return Object.values(mappings).some(mapping => {
      if (mapping === undefined || mapping === null) return false
      if (typeof mapping === 'object') {
        const legacy = mapping as Record<string, any>
        const type = String(legacy.type || legacy['mapping-type'] || '').toLowerCase()
        if (type === 'table_column' || type === 'column') return true
        if ('column' in legacy) return true
        return false
      }
      if (typeof mapping === 'string') {
        return /\{[\w.]+\}/.test(mapping)
      }
      return false
    })
  }

  const getActionSelectionRequirement = (button: ButtonConfig): ActionSelectionMode => {
    const b = button as any
    const selection = String(b.action?.selection || '').toLowerCase()
    if (selection === 'single' || selection === 'multiple') return selection
    if (selection === 'none') return 'none'
    if (button.link && linkRequiresSelectedRow(button.link)) return 'single'
    return 'none'
  }

  const buttonHasTableAction = (button: ButtonConfig): boolean => {
    const b = button as any
    return Boolean(button.action)
  }

  const getConfirmMessage = (button: ButtonConfig): string | null => {
    const b = button as any
    const confirm = b.action?.confirm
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

  const handleActionNavigate = (button: ButtonConfig, response: PageButtonActionResponse) => {
    if (!response.navigate?.page) return false
    openNavigation({
      navigate: response.navigate,
      title: button.title,
      setOverlay: openOverlay,
      closeAllOverlays,
    })
    return true
  }

  // Load page configuration
  useEffect(() => {
    // Full pages already have their configuration from PageRouter.
    // Embedded tables still load their own configuration here.
    if (resolvedConfig) return
    let mounted = true
    const loadPageConfig = async () => {
      try {
        setLoading(true)
        const liveParams = urlParams ?? new URLSearchParams(window.location.hash.split('?')[1] || '')
        const config = await getPageConfig(pageName, liveParams)
        if (!mounted) return
        // Always inform parent of loaded config
        if (onConfigLoaded) onConfigLoaded(config)

        // Validate it's a table page
        if (config.page.type !== 'Table') {
          setError({ message: `Page '${pageName}' is not a table page (type: ${config.page.type})` })
          return
        }

        // Apply override if provided; otherwise use fetched config
        setFetchedConfig(config)
      } catch (err) {
        if (!mounted) return
        console.error('Failed to load page config:', err)
        if (err instanceof HttpError) {
          setError({ message: err.message, status: err.status, data: err.data })
        } else {
          setError({ message: err instanceof Error ? err.message : 'Failed to load page configuration' })
        }
      } finally {
        if (mounted) setLoading(false)
      }
    }

    loadPageConfig()
    return () => {
      mounted = false
    }
  }, [pageName, urlParams?.toString(), refreshToken, resolvedConfig])

  useEffect(() => {
    setSorting(parseSortingFromParams(urlParams))
    setPagination(parsePaginationFromParams(urlParams))
    setFiltersObj(parseFiltersFromParams(urlParams))
    setHiddenColumns(parseHiddenColumnsFromParams(urlParams))
    const viewSelection = parseViewSelectionFromParams(urlParams)
    setSelectedViewId(typeof viewSelection === 'number' ? viewSelection : null)
    setFilterDrafts({})
    setOpenFilterColumn(null)
    setFilterPosition(null)
  }, [pageName, urlParams?.toString()])

  useEffect(() => {
    let mounted = true
    const loadViews = async () => {
      try {
        if (viewsPage.current !== pageName) {
          viewsPage.current = pageName
          setViewsData(null)
        }
        setViewsLoading(true)
        const response = await listTableViews(pageName)
        if (!mounted) return
        setViewsData(response)
      } catch (err) {
        console.error('Failed to load table views:', err)
      } finally {
        if (mounted) {
          setViewsLoading(false)
          setViewsReadyPage(pageName)
        }
      }
    }

    loadViews()
    return () => {
      mounted = false
    }
  }, [pageName, refreshToken])

  const applyViewState = (
    state: TableViewState,
    nextSelectedViewId: number | null,
    viewSelection: ViewSelection = nextSelectedViewId,
    preservePageIndex = false
  ) => {
    const nextSorting =
      state.sort_column && state.sort_dir ? [{ id: state.sort_column, desc: state.sort_dir === 'desc' }] : []
    const nextFiltersObj = normalizeFiltersObject(state.filters)
    const nextHiddenColumns = dedupeStrings(Array.isArray(state.hidden_columns) ? state.hidden_columns : [])
    const nextPagination = {
      ...pagination,
      pageIndex: preservePageIndex ? pagination.pageIndex : 0,
    }

    setSorting(nextSorting)
    setFiltersObj(nextFiltersObj)
    setHiddenColumns(nextHiddenColumns)
    setPagination(nextPagination)
    setSelectedViewId(nextSelectedViewId)
    setFilterDrafts({})
    setOpenFilterColumn(null)
    setFilterPosition(null)
    updateUrlParams(nextSorting, nextPagination, JSON.stringify(nextFiltersObj), nextHiddenColumns, viewSelection)
  }

  useEffect(() => {
    if (!viewsData) return

    const explicitNoView = hasExplicitNoView(urlParams)
    const explicitDefaultView = hasExplicitDefaultView(urlParams)
    const requestedViewId = parseViewSelectionFromParams(urlParams)
    const numericRequestedViewId = typeof requestedViewId === 'number' ? requestedViewId : null
    const requestedView =
      numericRequestedViewId != null ? (viewsData.views.find(view => view.id === numericRequestedViewId) ?? null) : null

    if (explicitNoView) {
      setSelectedViewId(null)
      return
    }

    if (explicitDefaultView) {
      const defaultView =
        viewsData.default_view_id != null
          ? (viewsData.views.find(view => view.id === viewsData.default_view_id) ?? null)
          : null
      setSelectedViewId(defaultView?.id ?? null)
      if (defaultView && !hasExplicitTableState(urlParams)) {
        applyViewState(defaultView.state, defaultView.id, VIEW_DEFAULT_VALUE, true)
      }
      return
    }

    if (numericRequestedViewId != null && !requestedView) {
      setSelectedViewId(null)
      updateUrlParams(sorting, pagination, filters, hiddenColumns, VIEW_NONE_VALUE)
      return
    }

    if (requestedView && !hasExplicitTableState(urlParams)) {
      applyViewState(requestedView.state, requestedView.id, requestedView.id, true)
      return
    }

    if (
      requestedViewId == null &&
      !explicitNoView &&
      !hasExplicitTableState(urlParams) &&
      viewsData.default_view_id != null
    ) {
      const defaultView = viewsData.views.find(view => view.id === viewsData.default_view_id)
      if (defaultView) {
        applyViewState(defaultView.state, defaultView.id, defaultView.id, true)
      }
    }
  }, [viewsData, pageName, urlParams?.toString()])

  // Wait for the selected/default view before requesting rows. Otherwise the
  // first request uses unfiltered state and is discarded when the view arrives.
  const requestedViewSelection = parseViewSelectionFromParams(urlParams)
  const initialView =
    !hasExplicitNoView(urlParams) && !hasExplicitTableState(urlParams)
      ? viewsData?.views.find(
          view =>
            view.id ===
            (typeof requestedViewSelection === 'number' ? requestedViewSelection : viewsData.default_view_id)
        )
      : undefined
  const initialSorting =
    initialView?.state.sort_column && initialView.state.sort_dir
      ? [{ id: initialView.state.sort_column, desc: initialView.state.sort_dir === 'desc' }]
      : []
  const restoringView = Boolean(
    initialView &&
    (JSON.stringify(sorting) !== JSON.stringify(initialSorting) ||
      filters !== JSON.stringify(normalizeFiltersObject(initialView.state.filters)))
  )
  const addressKey = String(urlParams ?? window.location.hash.split('?')[1] ?? '')
  const hasFilters = filterParameters(pageConfig?.config?.parameters).length > 0
  // What rows, links, conditions and actions use: the address plus the filters' shown values.
  const pageParams = useMemo(
    () => (hasFilters ? shownParameters(pageConfig?.config?.parameters, new URLSearchParams(addressKey)) : urlParams),
    [hasFilters, pageConfig, addressKey]
  )
  const dataUrlParams = new URLSearchParams(pageParams ?? addressKey)
  TABLE_QUERY_KEYS.forEach(key => dataUrlParams.delete(key))
  const dataParamsKey = dataUrlParams.toString()
  // Follow the server's parameter defaults, while distinguishing missing
  // record context from a valid query that happens to return no rows.
  const missingRequiredParameters = Object.entries(pageConfig?.config?.parameters || {})
    .filter(([name, rawSpec]) => {
      const spec = rawSpec as { required?: boolean; default?: unknown }
      if (!spec || spec.required !== true) return false
      const value = dataUrlParams.has(name) ? dataUrlParams.get(name) : spec.default
      return value == null || String(value).trim() === ''
    })
    .map(([name, rawSpec]) => ({ name, ...(rawSpec as { label?: string; description?: string }) }))
  const missingContext = missingRequiredParameters.map(spec => spec.description || spec.name).join(', ')
  // The user can supply a filter's value, so the page stays open for them to choose one.
  const needsRelatedRecord = missingRequiredParameters.some(spec => !spec.label)

  // Depend on query values, not array identities recreated by URL/view effects.
  useEffect(() => {
    if (!pageConfig) return
    if (pageConfig?.page?.type !== 'Table') return
    if (missingContext) {
      setData([])
      setLoading(false)
      setSmoothLoading(false)
      return
    }
    if (viewsReadyPage !== pageName || restoringView) return

    let mounted = true
    // A timed refresh updates the rows in place without the loading overlay.
    const silent = silentReload.current && data.length > 0
    silentReload.current = false
    const loadTableData = async () => {
      rowRequestsInFlight.current += 1
      try {
        // If we already have data, use "smooth" loading instead of full-screen loading
        if (silent) {
          // keep the current rows on screen
        } else if (data.length > 0) {
          setSmoothLoading(true)
        } else {
          setLoading(true)
        }

        const params: DataTableParams = {
          start: pagination.pageIndex * pagination.pageSize,
          length: pagination.pageSize,
          draw: draw,
        }

        // Add sorting if present
        if (sorting.length > 0) {
          const sort = sorting[0]
          const columnKeys = Object.keys(pageConfig.config.elements.table.columns)
          const columnIndex = columnKeys.indexOf(sort.id)
          if (columnIndex >= 0) {
            params['order[0][column]'] = columnIndex
            // The position alone is ambiguous: the server may hold the columns in another order.
            params['order[0][name]'] = sort.id
            params['order[0][dir]'] = sort.desc ? 'desc' : 'asc'
          }
        }

        // Add filters if present
        if (filters) {
          params.filters = filters
        }
        if (searchTerm) params.search = searchTerm
        params.timezone = browserTimeZone

        // Add URL parameters from live hash (like po_number=PO000010)
        const liveParams = pageParams ?? new URLSearchParams(window.location.hash.split('?')[1] || '')
        if (liveParams) {
          liveParams.forEach((value, key) => {
            // Don't override internal DataTable params
            if (
              ![
                'start',
                'length',
                'draw',
                'order[0][column]',
                'order[0][dir]',
                'order[0][name]',
                'filters',
                'timezone',
                'page',
                'page_size',
                'sort_column',
                'sort_dir',
                'hidden_columns',
                'view',
              ].includes(key)
            ) {
              params[key] = value
            }
          })
        }

        lastRequest.current = params
        const response = pageConfig.previewRows
          ? { data: pageConfig.previewRows, recordsTotal: pageConfig.previewRows.length }
          : await getTableData(pageName, params)
        if (!mounted) return
        setError(null)
        keepSelection.current = silent
        setData(response.data)
        setTotalRecords(response.recordsTotal)
        setDraw(prev => prev + 1)
      } catch (err) {
        if (!mounted) return
        console.error('Failed to load table data:', err)
        if (err instanceof HttpError) {
          setError({ message: err.message, status: err.status, data: err.data })
        } else {
          setError({ message: err instanceof Error ? err.message : 'Failed to load table data' })
        }
      } finally {
        rowRequestsInFlight.current -= 1
        if (mounted) {
          setLoading(false)
          setSmoothLoading(false)
        }
      }
    }

    loadTableData()
    return () => {
      mounted = false
    }
  }, [
    pageConfig,
    sorting[0]?.id,
    sorting[0]?.desc,
    pagination.pageIndex,
    pagination.pageSize,
    pageName,
    filters,
    refreshToken,
    dataRefreshToken,
    autoRefreshToken,
    searchTerm,
    browserTimeZone,
    dataParamsKey,
    missingContext,
    viewsReadyPage,
    restoringView,
  ])

  const searchColumns: string[] = Array.isArray(pageConfig?.config?.elements?.table?.search_columns)
    ? pageConfig.config.elements.table.search_columns
    : []
  // Search as the user types, after a short pause; a new term starts at page 1.
  useEffect(() => {
    const term = searchDraft.trim()
    if (term === searchTerm) return
    const timer = window.setTimeout(() => {
      setSearchTerm(term)
      setPagination(current => (current.pageIndex === 0 ? current : { ...current, pageIndex: 0 }))
    }, 300)
    return () => window.clearTimeout(timer)
  }, [searchDraft, searchTerm])

  // Auto-refresh, as the dashboard's `refresh`: every N seconds (minimum 5)
  // while the tab is visible, and once on returning to it. A tick is skipped
  // while a row request is still running, so requests never stack.
  const refreshSeconds = Number(pageConfig?.config?.elements?.table?.refresh || 0)
  const autoRefreshActive = refreshSeconds >= 5 && !pageConfig?.previewRows && !layoutEditing
  useEffect(() => {
    if (!autoRefreshActive) return
    const tick = () => {
      if (document.hidden || rowRequestsInFlight.current > 0) return
      silentReload.current = true
      setAutoRefreshToken(token => token + 1)
    }
    const timer = window.setInterval(tick, refreshSeconds * 1000)
    document.addEventListener('visibilitychange', tick)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', tick)
    }
  }, [autoRefreshActive, refreshSeconds])

  // Global event listener for manual refreshes via window.refreshAllDataTables()
  // This provides a way to refresh even if the refreshToken prop isn't passed down correctly
  useEffect(() => {
    const handleRefresh = () => {
      // We don't need to do much here because PageSystemProvider will also
      // increment the refreshToken prop which is already in our dependency array above.
      // But this event listener is good for robustness and non-standard usages.
    }

    window.addEventListener('refresh-datatables', handleRefresh)
    return () => window.removeEventListener('refresh-datatables', handleRefresh)
  }, [pageName])

  const buttonsList = useMemo<ButtonConfig[]>(() => {
    const list: ButtonConfig[] = []
    const buttonsConfig = pageConfig?.config?.elements?.table?.buttons
    if (!buttonsConfig || typeof buttonsConfig !== 'object') return list
    try {
      for (const [key, value] of Object.entries(buttonsConfig)) {
        if (value && typeof value === 'object') {
          list.push({ key, ...(value as any) })
        }
      }
      list.sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0))
    } catch (error) {
      console.warn('Error processing buttons list:', error)
    }
    return list
  }, [pageConfig])

  const requiresMultiSelect = useMemo(
    () => buttonsList.some(button => getActionSelectionRequirement(button) === 'multiple'),
    [buttonsList]
  )

  // Build table columns from page config
  const hiddenColumnSet = useMemo(() => new Set(hiddenColumns), [hiddenColumns])
  const originalColumns = useMemo(() => {
    if (!pageConfig?.config?.elements?.table?.columns) return [] as Array<[string, TableColumn]>
    const tableColumns = pageConfig.config.elements.table.columns as Record<string, TableColumn>
    return Object.entries(tableColumns).sort((a, b) => {
      const aOrder = a[1].sort_order ?? 999
      const bOrder = b[1].sort_order ?? 999
      return aOrder - bOrder
    })
  }, [pageConfig])

  const columnLayout = useColumnLayout(pageConfig, layoutEditing, originalColumns, hiddenColumnSet)
  const orderedColumnEntries = columnLayout.columns
  const toggleableColumns = useMemo(
    () => orderedColumnEntries.filter(([_, config]) => config.visible !== false),
    [orderedColumnEntries]
  )

  const columns = useMemo<ColumnDef<any>[]>(() => {
    if (!pageConfig?.config?.elements?.table?.columns) return []

    const baseColumns = orderedColumnEntries
      .filter(([key, config]) => config.visible !== false && !hiddenColumnSet.has(key))
      .map(([key, config]) => ({
        id: key,
        accessorKey: key,
        header: config.title,
        enableSorting: true,
        cell: ({ getValue, row }: { getValue: () => unknown; row: { original: any } }) => {
          const value = getValue()

          // Handle links
          if (config.link) {
            const href = buildLinkHref(config.link, row.original)
            return (
              <a
                href={href}
                className="text-indigo-600 hover:underline"
                onClick={e => {
                  if (hasActiveTextSelection()) {
                    e.preventDefault()
                    e.stopPropagation()
                    return
                  }
                  e.preventDefault()
                  openLink({
                    link: config.link,
                    rowOriginal: row.original,
                    urlParams: pageParams,
                    setOverlay: openOverlay,
                    closeAllOverlays,
                  })
                }}
              >
                <TableColumnValue value={value} config={config} />
              </a>
            )
          }

          return <TableColumnValue value={value} config={config} />
        },
      }))

    if (!requiresMultiSelect) {
      return baseColumns
    }

    const visibleRowIds = data.map((_, index) => String(index))
    const allVisibleSelected = visibleRowIds.length > 0 && visibleRowIds.every(rowId => selectedRowIds.includes(rowId))
    const someVisibleSelected = visibleRowIds.some(rowId => selectedRowIds.includes(rowId))

    return [
      {
        id: '__select__',
        header: () => (
          <input
            type="checkbox"
            className="h-4 w-4"
            checked={allVisibleSelected}
            ref={node => {
              if (node) node.indeterminate = !allVisibleSelected && someVisibleSelected
            }}
            onChange={e => {
              const checked = e.target.checked
              setSelectedRowIds(prev =>
                checked
                  ? Array.from(new Set([...prev, ...visibleRowIds]))
                  : prev.filter(rowId => !visibleRowIds.includes(rowId))
              )
            }}
            onClick={e => e.stopPropagation()}
            aria-label="Select all visible rows"
          />
        ),
        enableSorting: false,
        size: 44,
        cell: ({ row }) => {
          const checked = selectedRowIds.includes(row.id)
          return (
            <input
              type="checkbox"
              className="h-4 w-4"
              checked={checked}
              onChange={e => {
                const nextChecked = e.target.checked
                setSelectedRowIds(prev =>
                  nextChecked ? Array.from(new Set([...prev, row.id])) : prev.filter(rowId => rowId !== row.id)
                )
              }}
              onClick={e => e.stopPropagation()}
              aria-label="Select row"
            />
          )
        },
      },
      ...baseColumns,
    ]
  }, [
    closeAllOverlays,
    data,
    hiddenColumnSet,
    openOverlay,
    orderedColumnEntries,
    pageConfig,
    requiresMultiSelect,
    selectedRowIds,
    pageParams,
  ])

  // Derive column data types from page configuration (if provided)
  const columnTypes = useMemo<Record<string, string | undefined>>(() => {
    const types: Record<string, string | undefined> = {}
    try {
      const cols = (pageConfig?.config?.elements?.table?.columns || {}) as Record<string, TableColumn>
      Object.entries(cols).forEach(([key, cfg]) => {
        types[key] = cfg?.filter_type || cfg?.type
      })
    } catch {}
    return types
  }, [pageConfig])

  const categorizeType = (dbType?: string): 'number' | 'date' | 'string' => {
    if (!dbType) return 'string'
    const t = dbType.toLowerCase()
    // Numeric families
    if (/(int|numeric|decimal|float|double|real|bigint|smallint|money)/.test(t)) return 'number'
    // Date/time families
    if (/(date|timestamp|timestamptz|time)/.test(t)) return 'date'
    return 'string'
  }

  const getAllowedOps = (category: 'number' | 'date' | 'string', dbType?: string): FilterOperator[] => {
    if (category === 'number') return ['more-than', 'less-than', 'equal-to', 'not-equal-to', 'is-blank', 'is-not-blank']
    if (category === 'date') {
      if (hasTimeComponent(dbType)) {
        return [
          'relative-date',
          'relative-time',
          'on-date',
          'not-on-date',
          'on-datetime',
          'not-on-datetime',
          'on-or-after-date',
          'on-or-after-time',
          'on-or-before-date',
          'on-or-before-time',
          'between-dates',
          'between-times',
          'is-blank',
          'is-not-blank',
        ]
      }
      return [
        'relative-date',
        'on-date',
        'not-on-date',
        'on-or-after-date',
        'on-or-before-date',
        'between-dates',
        'is-blank',
        'is-not-blank',
      ]
    }
    return ['is-like', 'is-not-like', 'is-exactly', 'not-equal-to', 'is-blank', 'is-not-blank']
  }

  const paginationSummary = summarizeTablePagination(totalRecords, pagination.pageIndex, pagination.pageSize)

  const table = useReactTable({
    data,
    columns,
    pageCount: paginationSummary.pageCount,
    state: {
      sorting,
      pagination,
    },
    columnResizeMode: 'onChange',
    onSortingChange: updater => {
      const newSorting = typeof updater === 'function' ? updater(sorting) : updater
      setSorting(newSorting)
      updateUrlParams(newSorting, pagination, filters, hiddenColumns, selectedViewId ?? VIEW_NONE_VALUE, true)
    },
    onPaginationChange: updater => {
      const newPagination = typeof updater === 'function' ? updater(pagination) : updater
      setPagination(newPagination)
      const nextViewSelection = hasExplicitDefaultView(urlParams)
        ? VIEW_DEFAULT_VALUE
        : (selectedViewId ?? VIEW_NONE_VALUE)
      updateUrlParams(sorting, newPagination, filters, hiddenColumns, nextViewSelection)
    },
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    manualPagination: true,
    manualSorting: true,
  })

  const selectedRows = useMemo(
    () =>
      selectedRowIds
        .map(rowId => {
          const index = Number.parseInt(rowId, 10)
          return Number.isFinite(index) ? data[index] : undefined
        })
        .filter((row): row is Record<string, any> => !!row),
    [data, selectedRowIds]
  )

  const wholePageSelected = data.length > 0 && selectedRows.length === data.length
  const canSelectAll =
    pageConfig?.config?.elements?.table?.select_all === true &&
    requiresMultiSelect &&
    !pageConfig?.previewRows &&
    wholePageSelected &&
    totalRecords > data.length
  const selectsAll = allMatching && canSelectAll
  const selectedRow = useMemo(() => (selectsAll ? null : (selectedRows[0] ?? null)), [selectedRows, selectsAll])

  const selectedCount = selectsAll ? totalRecords : selectedRows.length

  // Another page, sort order or filter (in the toolbar too) starts with nothing selected.
  useEffect(() => {
    setSelectedRowIds([])
  }, [pagination.pageIndex, sorting, filters, dataParamsKey])

  // Every row stays chosen only while the whole page does and the number shown is still right.
  useEffect(() => {
    if (!wholePageSelected) setAllMatching(false)
  }, [wholePageSelected])
  useEffect(() => setAllMatching(false), [totalRecords, searchTerm])

  // A timed reload keeps the selected records. After an action or a closed form, nothing stays
  // selected, so the next action cannot reach records chosen for the last one.
  const selectionData = useRef(data)
  useEffect(() => {
    const before = selectionData.current
    selectionData.current = data
    if (before === data) return
    setSelectedRowIds(prev =>
      prev.length ? (keepSelection.current ? keepSelectedRows(prev, before, data) : []) : prev
    )
  }, [data])

  const currentTableViewState = useMemo<TableViewState>(() => {
    const sort = sorting[0]
    const nextState: TableViewState = {}
    if (sort?.id) {
      nextState.sort_column = sort.id
      nextState.sort_dir = sort.desc ? 'desc' : 'asc'
    }
    if (Object.keys(filtersObj).length > 0) {
      nextState.filters = filtersObj
    }
    if (hiddenColumns.length > 0) {
      nextState.hidden_columns = dedupeStrings(hiddenColumns)
    }
    return nextState
  }, [sorting, filtersObj, hiddenColumns])

  const currentView = useMemo<TableViewSummary | null>(() => {
    if (!viewsData || selectedViewId == null) return null
    return viewsData.views.find(view => view.id === selectedViewId) ?? null
  }, [viewsData, selectedViewId])

  const hasCustomTableState = sorting.length > 0 || Object.keys(filtersObj).length > 0 || hiddenColumns.length > 0
  const viewSelectValue = selectedViewId != null ? String(selectedViewId) : hasCustomTableState ? CUSTOM_VIEW_VALUE : ''
  const canManageCurrentView = Boolean(currentView?.can_edit)
  const canDeleteCurrentView = Boolean(currentView?.can_delete)
  const hasUnsavedViewChanges = Boolean(
    currentView && comparableViewState(currentTableViewState) !== comparableViewState(currentView.state)
  )

  const applyFilters = (next: Record<string, ColumnFilter>) => {
    const nextPagination = { ...pagination, pageIndex: 0 }
    setFiltersObj(next)
    setPagination(nextPagination)
    setOpenFilterColumn(null)
    setFilterPosition(null)
    updateUrlParams(
      sorting,
      nextPagination,
      JSON.stringify(next),
      hiddenColumns,
      selectedViewId ?? VIEW_NONE_VALUE,
      true
    )
  }

  const toggleViewMenu = () => {
    setViewPanelMode(prev => (prev === 'menu' ? null : 'menu'))
  }

  const openCreateViewPanel = () => {
    setViewNameDraft('')
    setViewScopeDraft(currentView?.scope === 'GLOBAL' && viewsData?.capabilities.can_create_global ? 'GLOBAL' : 'USER')
    setViewDefaultDraft(false)
    setViewHiddenColumnsDraft([...hiddenColumns])
    setViewPanelMode('create')
  }

  const openEditViewPanel = () => {
    if (!currentView || !currentView.can_edit) return
    setViewNameDraft(currentView.name || '')
    setViewScopeDraft(currentView.scope || 'USER')
    setViewDefaultDraft(Boolean(currentView.is_default))
    setViewHiddenColumnsDraft([...hiddenColumns])
    setViewPanelMode('edit')
  }

  const handleSaveView = async (mode: 'create' | 'update') => {
    const trimmedName = viewNameDraft.trim()
    if (!trimmedName) {
      void alertDialog('Enter a view name first.')
      return
    }

    if (mode === 'update' && (!currentView || !currentView.can_edit)) {
      void alertDialog('Select a view you can edit first.')
      return
    }

    try {
      setViewBusy(mode)
      const payload = {
        name: trimmedName,
        scope: viewScopeDraft,
        is_default: viewDefaultDraft,
        state: { ...currentTableViewState, hidden_columns: viewHiddenColumnsDraft },
      } as const

      const response =
        mode === 'create'
          ? await createTableView(pageName, payload)
          : await updateTableView(pageName, currentView!.id, payload)

      setViewsData(response)
      setViewPanelMode(null)

      const resolvedView =
        mode === 'update'
          ? (response.views.find(view => view.id === currentView!.id) ?? null)
          : response.views
              .filter(view => view.name === trimmedName && view.scope === viewScopeDraft)
              .sort((a, b) => b.id - a.id)[0] || null

      const nextViewId = resolvedView?.id ?? null
      setHiddenColumns(viewHiddenColumnsDraft)
      setSelectedViewId(nextViewId)
      updateUrlParams(sorting, pagination, filters, viewHiddenColumnsDraft, nextViewId)
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Failed to save view'
      void alertDialog(message)
    } finally {
      setViewBusy(null)
    }
  }

  const handleDeleteView = async () => {
    if (!currentView || !currentView.can_delete) return
    if (!(await confirmDialog(`Delete the view "${currentView.name}"?`))) return

    try {
      setViewBusy('delete')
      const response = await deleteTableView(pageName, currentView.id)
      setViewsData(response)
      setSelectedViewId(null)
      setViewPanelMode(null)
      updateUrlParams(sorting, pagination, filters, hiddenColumns, VIEW_NONE_VALUE)
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Failed to delete view'
      void alertDialog(message)
    } finally {
      setViewBusy(null)
    }
  }

  const handleSelectView = (value: string) => {
    if (value === CUSTOM_VIEW_VALUE) return
    if (!value) {
      applyViewState({}, null, VIEW_NONE_VALUE)
      return
    }
    const nextId = Number(value)
    const nextView = viewsData?.views.find(view => view.id === nextId)
    if (!nextView) return
    applyViewState(nextView.state, nextView.id)
  }

  const toggleColumnVisibility = (columnKey: string, checked: boolean) => {
    // Keep edits local until Save so URL navigation cannot discard the form.
    setViewHiddenColumnsDraft(current =>
      checked ? current.filter(key => key !== columnKey) : dedupeStrings([...current, columnKey])
    )
  }

  const resetColumnVisibility = () => {
    setViewHiddenColumnsDraft([])
  }

  if (needsRelatedRecord) {
    return (
      <ErrorDisplay
        title="Missing page context"
        message={`Open this page from the related record or provide: ${missingContext}.`}
      />
    )
  }

  if (error) {
    return (
      <ErrorDisplay
        title="Error loading table"
        message={error.message}
        details={
          error.status != null || error.data !== undefined ? { status: error.status, data: error.data } : undefined
        }
      />
    )
  }

  if (!pageConfig) {
    return (
      <DelayedLoading>
        <div className="p-4">
          <div className="animate-pulse">
            <div className="h-8 bg-slate-200 rounded mb-4"></div>
            <div className="space-y-3">
              {[...Array(5)].map((_, i) => (
                <div key={i} className="h-12 bg-slate-100 rounded"></div>
              ))}
            </div>
          </div>
        </div>
      </DelayedLoading>
    )
  }

  const showViewsUi = shouldShowViews(urlParams)
  const hasSingleDefaultView = Boolean(viewsData && viewsData.views.length === 1 && viewsData.views[0]?.is_default)
  const showViewSelector =
    showViewsUi &&
    (!hasSingleDefaultView || hasCustomTableState || hasUnsavedViewChanges || hasExplicitNoView(urlParams))
  const canDownload = pageConfig.config.elements.table.export !== false && !pageConfig.previewRows
  // A small embedded table with nothing else to show keeps its rows clear of a toolbar.
  const showToolbar =
    showViewsUi || buttonsList.length > 0 || searchColumns.length > 0 || hasFilters || (canDownload && fitContainer)

  const executeButtonAction = async (button: ButtonConfig) => {
    const confirmTemplate = getConfirmMessage(button)
    const confirmMessage = confirmTemplate
      ? renderMessageTemplate(confirmTemplate, {
          row: selectedRow || {},
          params: Object.fromEntries(pageParams || []),
          record: record?.row,
        })
      : null
    if (
      confirmMessage &&
      !(await confirmDialog(confirmMessage, {
        title: button.title || 'Confirm action',
        confirmLabel: button.title || 'Confirm',
      }))
    ) {
      return
    }

    try {
      setRunning(true)
      const response = await executePageButtonAction(
        pageName,
        button.key,
        {
          ...(selectsAll && getActionSelectionRequirement(button) === 'multiple'
            ? {
                select_all: {
                  search: lastRequest.current.search || '',
                  filters: lastRequest.current.filters || '',
                  count: totalRecords,
                },
              }
            : { selected_row: selectedRow || undefined, selected_rows: selectedRows }),
          ...(record && { record: { page: record.page, params: record.params } }),
        },
        pageParams
      ).finally(() => setRunning(false))

      if (response.errors && Object.keys(response.errors).length > 0) {
        showFlash(Object.values(response.errors).join(', '), 'error')
        return
      }
      if (response.error) {
        showFlash(response.error, 'error')
        return
      }

      await showActionMessage(response, showFlash, {
        // Opening a page speaks for itself.
        fallback: response.navigate ? undefined : 'Action completed',
        title: button.title,
      })

      if (response.refresh === 'close_and_refresh') {
        const node = rootRef.current?.closest('[data-overlay-id]') as HTMLElement | null
        if (node) {
          const overlayId = node.getAttribute('data-overlay-id') || null
          ;(window as any).postMessage({ type: 'embedded:close_and_refresh', overlayId }, '*')
          return
        }
      }

      // Every successful data-changing table action may affect this table or
      // another visible table. Refresh data through the shared provider so
      // pagination, filters, sorting, and URL state stay untouched.
      refreshData()

      if (handleActionNavigate(button, response)) {
        return
      }
    } catch (err: any) {
      if (err instanceof HttpError) {
        const data = err.data as any
        showFlash(data?.error || err.message || 'Action failed', 'error')
        return
      }
      showFlash(err instanceof Error ? err.message : 'Action failed', 'error')
    }
  }

  const conditionContext = {
    params: Object.fromEntries(pageParams || []),
    row: selectedCount === 1 ? selectedRow || {} : {},
    selection: { count: selectedCount },
    record: record?.row,
  }

  const runButton = async (button: ButtonConfig) => {
    const behavior = behaviorState(button, conditionContext)
    if (!behavior.visible || behavior.disabled) return
    if (buttonHasTableAction(button)) {
      await executeButtonAction(button)
      return
    }
    if (button.link) {
      openLink({
        link: button.link,
        rowOriginal: selectedRow || {},
        record: record?.row,
        urlParams: pageParams,
        title: button.title,
        setOverlay: openOverlay,
        closeAllOverlays,
      })
    }
  }

  const toolbarActions: TableToolbarAction[] = buttonsList.flatMap(btn => {
    const mode = normalizeButtonMode(btn.display_mode)
    const visible = mode === 'ALWAYS' || (mode === 'LINE_SELECTED' ? selectedCount > 0 : selectedCount === 0)
    const behavior = behaviorState(btn, conditionContext)
    if (!visible || !behavior.visible) return []
    const selectionRequirement = getActionSelectionRequirement(btn)
    const selectionSatisfied =
      selectionRequirement === 'none'
        ? true
        : selectionRequirement === 'single'
          ? selectedCount === 1
          : selectedCount > 0
    const disabled =
      running || !selectionSatisfied || !(buttonHasTableAction(btn) || Boolean(btn.link)) || behavior.disabled
    const displayTitle = btn.title || (btn as any).label || btn.key
    return [
      {
        key: btn.key,
        label: displayTitle,
        title: behavior.disabled
          ? renderMessageTemplate(btn.disabled_reason || '', {
              row: conditionContext.row,
              params: conditionContext.params,
              record: record?.row,
            }) || displayTitle
          : displayTitle,
        disabled,
        style: btn.colour
          ? { backgroundColor: btn.colour, borderColor: btn.colour, color: getButtonTextColour(btn.colour) }
          : {},
        onClick: () => {
          if (!disabled) void runButton(btn)
        },
      },
    ]
  })

  return (
    <div ref={rootRef} className={`w-full max-w-full min-w-0 ${fitContainer ? 'flex h-full min-h-0 flex-col' : ''}`}>
      <div
        className={`rounded-2xl border shadow-sm bg-white overflow-visible relative ${fitContainer ? 'flex max-h-full min-h-0 flex-col' : ''}`}
      >
        <DelayedLoading
          active={loading || smoothLoading || running || viewsReadyPage !== pageName}
          fallback={
            loading || smoothLoading || running || viewsReadyPage !== pageName ? (
              <div className="absolute inset-0 z-10" />
            ) : null
          }
        >
          <div className="absolute inset-0 bg-white/50 flex items-center justify-center z-10 transition-opacity duration-200">
            <div className="flex flex-col items-center gap-2">
              <div className="w-8 h-8 border-2 border-indigo-600 border-t-transparent rounded-full animate-spin"></div>
              <div className="text-sm text-indigo-700 font-medium bg-white/80 px-2 py-0.5 rounded shadow-sm">
                {running ? 'Working...' : smoothLoading ? 'Updating...' : 'Loading...'}
              </div>
            </div>
          </div>
        </DelayedLoading>

        <div className={`relative ${fitContainer ? 'flex min-h-0 flex-1 flex-col' : ''}`}>
          {showToolbar && (
            <TableToolbar actions={toolbarActions} inline={hasFilters || canDownload}>
              {searchColumns.length > 0 && (
                <input
                  type="search"
                  aria-label="Search"
                  placeholder="Search"
                  className={`${toolbarFieldClass} w-56 min-w-0 max-w-full`}
                  value={searchDraft}
                  onChange={e => setSearchDraft(e.target.value)}
                />
              )}
              {hasFilters && (
                <PageParameterBar
                  pageName={pageName}
                  parameters={pageConfig.config.parameters}
                  urlParams={new URLSearchParams(addressKey)}
                  // A full page keeps its parameters in the address; an embedded one does not.
                  onChange={fitContainer ? undefined : onParamsChange}
                />
              )}
              {showViewsUi && (
                <div className="flex flex-wrap items-center gap-2 relative">
                  {showViewSelector && (
                    <div className="relative min-w-0 max-w-full">
                      <select
                        aria-label="View"
                        className={`${toolbarFieldClass} w-full min-w-0 max-w-full appearance-none pr-10`}
                        value={viewSelectValue}
                        onChange={e => handleSelectView(e.target.value)}
                      >
                        <option value="">No view</option>
                        {viewsData?.views.some(view => view.scope === 'GLOBAL') && (
                          <optgroup label="Global Views">
                            {viewsData.views
                              .filter(view => view.scope === 'GLOBAL')
                              .map(view => (
                                <option key={view.id} value={String(view.id)}>
                                  {view.name}
                                  {view.is_default ? ' (Default)' : ''}
                                </option>
                              ))}
                          </optgroup>
                        )}
                        {viewsData?.views.some(view => view.scope === 'USER') && (
                          <optgroup label="My Views">
                            {viewsData.views
                              .filter(view => view.scope === 'USER')
                              .map(view => (
                                <option key={view.id} value={String(view.id)}>
                                  {view.name}
                                  {view.is_default ? ' (Default)' : ''}
                                </option>
                              ))}
                          </optgroup>
                        )}
                        {viewSelectValue === CUSTOM_VIEW_VALUE && <option value={CUSTOM_VIEW_VALUE}>Custom</option>}
                      </select>
                      <span className="pointer-events-none absolute inset-y-0 right-3 flex items-center text-slate-500">
                        ▾
                      </span>
                    </div>
                  )}
                  <button
                    type="button"
                    className="relative inline-flex h-10 w-10 items-center justify-center rounded-xl border border-slate-200 bg-white text-slate-600 shadow-sm transition-all hover:bg-slate-50 hover:text-slate-800 focus:border-indigo-500 focus:outline-none focus:ring-4 focus:ring-indigo-500/10"
                    onClick={toggleViewMenu}
                    title="Edit views"
                    aria-label={hasUnsavedViewChanges ? 'Edit views (unsaved changes)' : 'Edit views'}
                    aria-expanded={viewPanelMode !== null}
                  >
                    <svg
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="2"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      className="h-4 w-4"
                      aria-hidden="true"
                    >
                      <path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12Z" />
                      <circle cx="12" cy="12" r="3" />
                    </svg>
                    {hasUnsavedViewChanges && (
                      <span
                        className="absolute right-1.5 top-1.5 h-1.5 w-1.5 rounded-full bg-amber-500"
                        aria-hidden="true"
                      />
                    )}
                  </button>
                  <DelayedLoading
                    active={viewsLoading}
                    fallback={
                      viewBusy ? (
                        <div className="text-xs text-slate-500">
                          {viewBusy === 'delete' ? 'Deleting...' : 'Saving...'}
                        </div>
                      ) : null
                    }
                  >
                    <div className="text-xs text-slate-500">Loading views...</div>
                  </DelayedLoading>

                  {viewPanelMode === 'menu' && (
                    <div
                      ref={viewPanelRef}
                      className="absolute left-0 top-[calc(100%+8px)] z-20 w-[240px] rounded-xl border bg-white p-2 shadow-lg"
                    >
                      {hasUnsavedViewChanges && currentView && (
                        <div className="mb-1 border-b border-slate-100 pb-1">
                          <div className="px-3 py-2 text-xs font-medium text-amber-700">Unsaved changes</div>
                          <button
                            type="button"
                            className="flex w-full items-center rounded-lg px-3 py-2 text-left text-sm text-indigo-700 transition hover:bg-indigo-50 disabled:cursor-not-allowed disabled:opacity-50"
                            onClick={canManageCurrentView ? openEditViewPanel : openCreateViewPanel}
                            disabled={viewBusy !== null}
                          >
                            {canManageCurrentView ? 'Save changes' : 'Save as new view'}
                          </button>
                          <button
                            type="button"
                            className="flex w-full items-center rounded-lg px-3 py-2 text-left text-sm text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                            onClick={() => {
                              applyViewState(currentView.state, currentView.id)
                              setViewPanelMode(null)
                            }}
                            disabled={viewBusy !== null}
                          >
                            Reset changes
                          </button>
                        </div>
                      )}
                      <button
                        type="button"
                        className="flex w-full items-center rounded-lg px-3 py-2 text-left text-sm text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                        onClick={openEditViewPanel}
                        disabled={!canManageCurrentView || viewBusy !== null}
                      >
                        Manage Current View
                      </button>
                      <button
                        type="button"
                        className="flex w-full items-center rounded-lg px-3 py-2 text-left text-sm text-red-700 transition hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-50"
                        onClick={handleDeleteView}
                        disabled={!canDeleteCurrentView || viewBusy !== null}
                      >
                        Delete Current View
                      </button>
                      <button
                        type="button"
                        className="flex w-full items-center rounded-lg px-3 py-2 text-left text-sm text-slate-700 transition hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                        onClick={openCreateViewPanel}
                        disabled={viewBusy !== null}
                      >
                        Create New View
                      </button>
                    </div>
                  )}

                  {(viewPanelMode === 'edit' || viewPanelMode === 'create') && (
                    <div
                      ref={viewPanelRef}
                      className="absolute left-0 top-[calc(100%+8px)] z-20 w-[360px] rounded-xl border bg-white p-3 shadow-lg"
                    >
                      <div className="flex items-start justify-between gap-3 mb-3">
                        <div>
                          <div className="text-sm font-semibold text-slate-800">
                            {viewPanelMode === 'edit' ? 'Manage Current View' : 'Create New View'}
                          </div>
                          <div className="text-xs text-slate-500">
                            {viewPanelMode === 'edit' && currentView
                              ? `Selected: ${currentView.name}`
                              : 'Managing current table state'}
                          </div>
                        </div>
                      </div>
                      <p className="mb-3 text-xs text-slate-500">
                        Saves the current filters, sort order and visible columns.
                        {viewPanelMode === 'edit' && currentView?.scope === 'GLOBAL'
                          ? ' Changes to this global view apply to everyone.'
                          : ''}
                      </p>
                      <label className="block text-xs text-slate-500 mb-1">Name</label>
                      <input
                        className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm mb-3 outline-none transition-all focus:border-indigo-500 focus:ring-4 focus:ring-indigo-500/10"
                        value={viewNameDraft}
                        onChange={e => setViewNameDraft(e.target.value)}
                        placeholder="e.g. Open Orders"
                      />
                      <label className="block text-xs text-slate-500 mb-1">Scope</label>
                      <select
                        className="w-full appearance-none rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm mb-3 outline-none transition-all focus:border-indigo-500 focus:ring-4 focus:ring-indigo-500/10"
                        value={viewScopeDraft}
                        onChange={e => setViewScopeDraft(e.target.value as 'GLOBAL' | 'USER')}
                      >
                        <option value="USER">User Defined</option>
                        {viewsData?.capabilities.can_create_global && <option value="GLOBAL">Global</option>}
                      </select>
                      <label className="flex items-center gap-2 text-sm text-slate-700 mb-4">
                        <input
                          type="checkbox"
                          className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                          checked={viewDefaultDraft}
                          onChange={e => setViewDefaultDraft(e.target.checked)}
                        />
                        Set as default for this scope
                      </label>
                      <div className="border-t pt-3 mt-3">
                        <div className="flex items-center justify-between gap-2 mb-3">
                          <div className="text-sm font-semibold text-slate-800">Visible Columns</div>
                          <button
                            type="button"
                            className="text-xs text-indigo-700 hover:underline"
                            onClick={resetColumnVisibility}
                          >
                            Reset
                          </button>
                        </div>
                        <div className="max-h-48 overflow-auto space-y-2 mb-4">
                          {toggleableColumns.map(([key, config]) => {
                            const checked = !viewHiddenColumnsDraft.includes(key)
                            return (
                              <label key={key} className="flex items-center gap-2 text-sm text-slate-700">
                                <input
                                  type="checkbox"
                                  className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                                  checked={checked}
                                  onChange={e => toggleColumnVisibility(key, e.target.checked)}
                                />
                                <span>{config.title || key}</span>
                              </label>
                            )
                          })}
                        </div>
                      </div>
                      <div className="flex items-center justify-between gap-2">
                        <button
                          type="button"
                          className="rounded border px-3 py-1.5 text-sm hover:bg-slate-50"
                          onClick={() => setViewPanelMode(null)}
                        >
                          Close
                        </button>
                        <div className="flex items-center gap-2">
                          {viewPanelMode === 'edit' && currentView?.can_edit && (
                            <button
                              type="button"
                              className="rounded bg-indigo-600 px-3 py-1.5 text-sm text-white hover:bg-indigo-700 disabled:opacity-50"
                              onClick={() => handleSaveView('update')}
                              disabled={viewBusy !== null}
                            >
                              Update
                            </button>
                          )}
                          {viewPanelMode === 'create' && (
                            <button
                              type="button"
                              className="rounded bg-indigo-600 px-3 py-1.5 text-sm text-white hover:bg-indigo-700 disabled:opacity-50"
                              onClick={() => handleSaveView('create')}
                              disabled={viewBusy !== null}
                            >
                              Save New
                            </button>
                          )}
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              )}
              {canDownload && (
                <TableDownload
                  pageName={pageName}
                  getParams={() => lastRequest.current}
                  getColumns={() => table.getVisibleLeafColumns().map(column => column.id)}
                  onError={message => showFlash(message, 'error')}
                />
              )}
            </TableToolbar>
          )}

          {canSelectAll && (
            <div
              data-select-all
              className="flex flex-wrap items-center gap-x-2 gap-y-1 border-b border-indigo-100 bg-indigo-50 px-4 py-2 text-sm text-slate-700"
            >
              <span role="status">
                {selectsAll
                  ? `All ${totalRecords.toLocaleString()} rows are selected.`
                  : `The ${data.length.toLocaleString()} rows on this page are selected.`}
              </span>
              {selectsAll ? (
                <button
                  type="button"
                  className="font-medium text-indigo-700 hover:underline"
                  onClick={() => setSelectedRowIds([])}
                >
                  Clear selection
                </button>
              ) : totalRecords <= SELECT_ALL_LIMIT ? (
                <button
                  type="button"
                  className="font-medium text-indigo-700 hover:underline"
                  onClick={() => setAllMatching(true)}
                >
                  Select all {totalRecords.toLocaleString()} rows
                </button>
              ) : (
                <span>Filter the list to {SELECT_ALL_LIMIT.toLocaleString()} rows or fewer to select them all.</span>
              )}
            </div>
          )}

          {/* Keep rows scrollable independently of the toolbar and pagination. */}
          <div
            data-table-scroll
            className={`max-w-full ${fitContainer ? 'min-h-0' : ''}`}
            style={{ maxWidth: '100%', overflowX: 'auto', overflowY: fitContainer ? 'auto' : 'visible' }}
          >
            <table className="w-full text-sm border-collapse table-auto" style={{ minWidth: '900px' }}>
              <thead className={`bg-slate-100 rounded-t-2xl ${fitContainer ? 'sticky top-0 z-10' : ''}`}>
                {table.getHeaderGroups().map(headerGroup => (
                  <tr key={headerGroup.id} {...columnLayout.rowEvents}>
                    {headerGroup.headers.map(header => {
                      const key = header.id
                      const active = !!filtersObj[key]
                      const current = filtersObj[key]
                      const columnConfig = pageConfig?.config?.elements?.table?.columns?.[key] as
                        TableColumn | undefined
                      const statusValues =
                        columnConfig?.display_type === 'status' ? columnConfig.status_values : undefined
                      const hasStatusValues = !!statusValues && Object.keys(statusValues).length > 0
                      const dbType = columnTypes[key]
                      const category = categorizeType(dbType)
                      const allowedOps: FilterOperator[] = hasStatusValues
                        ? ['is-exactly', 'not-equal-to', 'is-blank', 'is-not-blank', 'is-like', 'is-not-like']
                        : getAllowedOps(category, dbType)
                      const defaultFilterType = allowedOps[0]
                      const columnDraft = normalizeColumnFilter(filterDrafts[key] || current, defaultFilterType)
                      const canApplyColumn =
                        columnDraft.conditions.length > 0 && columnDraft.conditions.every(isFilterConditionComplete)
                      const setColumnDraft = (next: ColumnFilterGroup) =>
                        setFilterDrafts(previous => ({ ...previous, [key]: next }))
                      const applyColumnDraft = () => {
                        if (canApplyColumn) applyFilters({ ...filtersObj, [key]: compactColumnFilter(columnDraft) })
                      }
                      const currentSummary = formatColumnFilterSummary(current)

                      return (
                        <th
                          key={header.id}
                          data-layout-column={layoutEditing && columnConfig ? key : undefined}
                          className={`px-4 py-3 text-left font-semibold text-slate-700 border-b relative ${columnLayout.moving === key ? 'bg-slate-200' : ''}`}
                          style={{ width: header.getSize() }}
                        >
                          {header.isPlaceholder ? null : (
                            <div className="flex items-center justify-between gap-2">
                              {layoutEditing && !layoutEditing.paused && columnConfig ? (
                                columnLayout.header(key, String(header.column.columnDef.header || key))
                              ) : (
                                <div
                                  className={`flex items-center gap-1 ${header.column.getCanSort() ? 'cursor-pointer hover:underline' : ''}`}
                                  onClick={header.column.getToggleSortingHandler()}
                                >
                                  {flexRender(header.column.columnDef.header, header.getContext())}
                                  {{
                                    asc: ' ↑',
                                    desc: ' ↓',
                                  }[header.column.getIsSorted() as string] ?? null}
                                </div>
                              )}
                              <button
                                type="button"
                                className={`rounded p-1 text-[11px] border ${active ? 'border-indigo-300 text-indigo-700 bg-indigo-50' : 'border-slate-300 text-slate-600 bg-white hover:bg-slate-50'}`}
                                onClick={e => {
                                  e.stopPropagation()
                                  // Reopen from applied filters so dismissed edits are discarded.
                                  setColumnDraft(normalizeColumnFilter(current, defaultFilterType))

                                  // Calculate viewport-safe coordinates for fixed-position menu
                                  const rect = e.currentTarget.getBoundingClientRect()
                                  const viewportWidth = window.innerWidth
                                  const viewportHeight = window.innerHeight
                                  let left = rect.left
                                  let top = rect.bottom + 4

                                  // Keep menu fully visible horizontally
                                  if (left + FILTER_MENU_WIDTH + FILTER_MENU_VIEWPORT_PADDING > viewportWidth) {
                                    left = viewportWidth - FILTER_MENU_WIDTH - FILTER_MENU_VIEWPORT_PADDING
                                  }
                                  left = Math.max(FILTER_MENU_VIEWPORT_PADDING, left)

                                  // If there isn't room below, open upward
                                  if (
                                    top + FILTER_MENU_ESTIMATED_HEIGHT + FILTER_MENU_VIEWPORT_PADDING >
                                    viewportHeight
                                  ) {
                                    top = rect.top - FILTER_MENU_ESTIMATED_HEIGHT - 4
                                  }
                                  top = Math.max(FILTER_MENU_VIEWPORT_PADDING, top)

                                  setFilterPosition({
                                    top,
                                    left,
                                  })

                                  const isOpening = openFilterColumn !== key
                                  setOpenFilterColumn(c => (c === key ? null : key))
                                  if (!isOpening) {
                                    setFilterPosition(null)
                                  }
                                }}
                                aria-label={
                                  layoutEditing && columnConfig
                                    ? 'Filter ' + (columnLayout.titles.get(key) || key)
                                    : undefined
                                }
                                title={active ? currentSummary : 'Filter'}
                              >
                                <FilterIcon
                                  className={`h-3.5 w-3.5 ${openFilterColumn === key || active ? 'text-indigo-700' : 'text-slate-600'}`}
                                />
                                <span className="sr-only">Filter</span>
                              </button>
                            </div>
                          )}
                          {openFilterColumn === key && filterPosition && (
                            <div
                              ref={filterMenuRef}
                              className="fixed overflow-y-auto p-2 rounded border bg-white shadow-lg w-80"
                              role="dialog"
                              aria-label={`Filter ${columnLayout.titles.get(key) || columnConfig?.title || key}`}
                              style={{
                                top: filterPosition.top,
                                left: filterPosition.left,
                                zIndex: 9999,
                                maxHeight: `calc(100vh - ${filterPosition.top + FILTER_MENU_VIEWPORT_PADDING}px)`,
                              }}
                            >
                              <div className="text-xs text-slate-600 mb-2 font-semibold">
                                Filter {columnLayout.titles.get(key) || columnConfig?.title || key}
                              </div>
                              {columnDraft.conditions.length > 1 && (
                                <select
                                  aria-label="Match conditions"
                                  className="border rounded px-2 py-1 text-sm w-full mb-3"
                                  value={columnDraft.operator}
                                  onChange={e =>
                                    setColumnDraft({ ...columnDraft, operator: e.target.value as 'and' | 'or' })
                                  }
                                >
                                  <option value="and">Match all (AND)</option>
                                  <option value="or">Match any (OR)</option>
                                </select>
                              )}
                              <div className="space-y-3">
                                {columnDraft.conditions.map((condition, index) => (
                                  <div
                                    key={index}
                                    role="group"
                                    aria-label={`Condition ${index + 1}`}
                                    className={
                                      columnDraft.conditions.length > 1 ? 'rounded border border-slate-200 p-2' : ''
                                    }
                                  >
                                    {columnDraft.conditions.length > 1 && (
                                      <div className="mb-2 flex items-center justify-between text-xs text-slate-500">
                                        <span>
                                          {index === 0
                                            ? 'Condition 1'
                                            : `${columnDraft.operator.toUpperCase()} · Condition ${index + 1}`}
                                        </span>
                                        <button
                                          type="button"
                                          className="hover:text-red-700 hover:underline"
                                          aria-label={`Remove condition ${index + 1}`}
                                          onClick={() =>
                                            setColumnDraft({
                                              ...columnDraft,
                                              conditions: columnDraft.conditions.filter((_, i) => i !== index),
                                            })
                                          }
                                        >
                                          Remove
                                        </button>
                                      </div>
                                    )}
                                    <FilterConditionEditor
                                      condition={condition}
                                      allowedOps={allowedOps}
                                      category={category}
                                      dbType={dbType}
                                      statusValues={statusValues}
                                      columnKey={key}
                                      canApply={canApplyColumn}
                                      onApply={applyColumnDraft}
                                      onChange={next =>
                                        setColumnDraft({
                                          ...columnDraft,
                                          conditions: columnDraft.conditions.map((existing, i) =>
                                            i === index ? next : existing
                                          ),
                                        })
                                      }
                                    />
                                  </div>
                                ))}
                              </div>
                              <button
                                type="button"
                                className="mt-3 text-xs text-indigo-700 hover:underline disabled:text-slate-400"
                                disabled={columnDraft.conditions.length >= MAX_COLUMN_CONDITIONS}
                                onClick={() =>
                                  setColumnDraft({
                                    ...columnDraft,
                                    conditions: [
                                      ...columnDraft.conditions,
                                      { type: defaultFilterType, value: getEmptyFilterValue(defaultFilterType) },
                                    ],
                                  })
                                }
                              >
                                Add condition
                              </button>
                              {columnDraft.conditions.length > 1 && (
                                <p className="mt-2 text-xs font-normal text-slate-500">
                                  Filters on other columns must also match.
                                </p>
                              )}
                              <div className="flex justify-between items-center mt-3">
                                {filtersObj[key] && (
                                  <button
                                    className="text-xs text-slate-600 hover:underline"
                                    onClick={() => {
                                      const next = { ...filtersObj }
                                      delete next[key]
                                      applyFilters(next)
                                    }}
                                  >
                                    Clear
                                  </button>
                                )}
                                <div className="flex-grow"></div>
                                <button
                                  className={`text-xs ${canApplyColumn ? 'text-indigo-700 hover:underline' : 'text-slate-400 cursor-not-allowed'}`}
                                  disabled={!canApplyColumn}
                                  onClick={applyColumnDraft}
                                >
                                  Apply
                                </button>
                              </div>
                            </div>
                          )}
                          {/* Column resizer handle */}
                          {header.column.getCanResize?.() !== false && (
                            <div
                              onMouseDown={header.getResizeHandler()}
                              onTouchStart={header.getResizeHandler()}
                              className={`absolute right-0 top-0 h-full w-1 cursor-col-resize select-none touch-none ${header.column.getIsResizing() ? 'bg-indigo-500' : 'bg-transparent'}`}
                              title="Resize column"
                            />
                          )}
                        </th>
                      )
                    })}
                  </tr>
                ))}
              </thead>
              <tbody>
                {table.getRowModel().rows.map((row, i) => (
                  <tr
                    key={row.id}
                    onMouseDown={e => {
                      if (e.button !== 0) return
                      rowMouseDownRef.current = { rowId: row.id, x: e.clientX, y: e.clientY }
                    }}
                    onClick={e => {
                      // avoid toggling when clicking links
                      const target = e.target as HTMLElement
                      if (target.closest('a') || target.closest('input[type="checkbox"]')) return
                      const start = rowMouseDownRef.current
                      rowMouseDownRef.current = null
                      if (start?.rowId === row.id && Math.hypot(e.clientX - start.x, e.clientY - start.y) > 4) return
                      if (hasTextSelectionWithin(e.currentTarget)) return
                      setSelectedRowIds(prev => (prev.length === 1 && prev[0] === row.id ? [] : [row.id]))
                    }}
                    className={`transition cursor-pointer ${selectedRowIds.includes(row.id) ? 'bg-indigo-50' : i % 2 ? 'bg-white' : 'bg-slate-50'} hover:bg-indigo-50`}
                  >
                    {row.getVisibleCells().map(cell => (
                      <td
                        key={cell.id}
                        data-preview-column={layoutEditing?.paused ? cell.column.id : undefined}
                        className="px-4 py-2 border-b whitespace-nowrap"
                        style={{ width: cell.column.getSize?.() }}
                      >
                        <div className="copy-friendly-cell">
                          {flexRender(cell.column.columnDef.cell, cell.getContext())}
                        </div>
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        {columnLayout.actions}
        {/* Pagination */}
        <div
          className="flex min-w-0 shrink-0 flex-col items-stretch gap-3 rounded-b-2xl border-t bg-slate-50 px-3 py-3 sm:flex-row sm:items-center sm:justify-between sm:px-4"
          data-table-pagination
        >
          <div className="shrink-0 whitespace-nowrap text-center text-sm text-slate-600 sm:text-left">
            Showing {paginationSummary.rangeStart} to {paginationSummary.rangeEnd} of {totalRecords} results
          </div>
          <div className="grid min-w-0 w-full grid-cols-4 gap-2 sm:flex sm:w-auto sm:items-center">
            <button
              onClick={() => table.setPageIndex(0)}
              disabled={!paginationSummary.canPrevious}
              className="order-2 min-w-0 whitespace-nowrap rounded border px-2 py-2 text-sm hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50 sm:order-1 sm:px-3 sm:py-1"
            >
              First
            </button>
            <button
              onClick={() => table.previousPage()}
              disabled={!paginationSummary.canPrevious}
              className="order-3 min-w-0 whitespace-nowrap rounded border px-2 py-2 text-sm hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50 sm:order-2 sm:px-3 sm:py-1"
            >
              Previous
            </button>
            <span className="order-1 col-span-4 whitespace-nowrap text-center text-sm text-slate-600 sm:order-3 sm:col-auto">
              Page {paginationSummary.currentPage} of {paginationSummary.pageCount}
            </span>
            <button
              onClick={() => table.nextPage()}
              disabled={!paginationSummary.canNext}
              className="order-4 min-w-0 whitespace-nowrap rounded border px-2 py-2 text-sm hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50 sm:px-3 sm:py-1"
            >
              Next
            </button>
            <button
              onClick={() => table.setPageIndex(paginationSummary.pageCount - 1)}
              disabled={!paginationSummary.canNext}
              className="order-5 min-w-0 whitespace-nowrap rounded border px-2 py-2 text-sm hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50 sm:px-3 sm:py-1"
            >
              Last
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
