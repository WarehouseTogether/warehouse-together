import { http, HttpError, fetchCsrfToken } from './http'
import { saveFile } from './download'
import { newRequestId } from './requestId'

export type CurrentUser = {
  id: number | null
  email: string | null
  username: string | null
  roles: string[]
  default_page: string | null
  handset_token: string | null
  handset_reauthentication_required?: boolean
  force_password_change: boolean
}

export type WhoAmIResponse = {
  authenticated: boolean
  user?: CurrentUser
}

export type MenuItem = {
  id: string
  name: string
  icon?: string
  url?: string
  children?: MenuItem[]
}

export type DynamicMenuFolder = {
  id: number
  name: string
  icon: string
  weight: number
  parent_id?: number | null
  pages: Array<{
    id: number
    name: string
    weight: number
    alias: string
  }>
  children?: DynamicMenuFolder[]
}

export type MenuResponse = {
  dynamic_menu: DynamicMenuFolder[]
  dynamic_menu_tree?: DynamicMenuFolder[]
  static_menu: MenuItem[]
}

export async function getWhoAmI(): Promise<WhoAmIResponse> {
  try {
    return await http.get<WhoAmIResponse>('/api/session/whoami')
  } catch {
    return { authenticated: false }
  }
}

export async function getMenu(): Promise<MenuResponse> {
  return http.get<MenuResponse>('/gui/menu')
}

export async function login(payload: any): Promise<any> {
  return http.post('/api/session/login', payload)
}

export async function changeOwnPassword(payload: {
  current_password: string
  new_password: string
}): Promise<{ status: string }> {
  return http.post('/api/session/change-password', payload)
}

export type GettingStartedStep = {
  key: 'location_types' | 'locations' | 'clients' | 'items' | 'email' | 'users'
  done: boolean
}

export async function getGettingStarted(): Promise<{ steps: GettingStartedStep[] }> {
  return http.get('/api/session/getting-started')
}

export async function hideGettingStarted(): Promise<{ status: string }> {
  return http.post('/api/session/getting-started/hide', {})
}

export async function setOwnDefaultPage(
  defaultPage: string | null
): Promise<{ status: string; default_page: string | null }> {
  return http.put('/api/session/default-page', { default_page: defaultPage })
}

export async function getBranding(): Promise<{ logo_url: string | null; password_reset?: boolean }> {
  return http.get('/api/session/branding')
}

export async function getCsrfToken(): Promise<string | null> {
  return fetchCsrfToken()
}

export type PageConfig = {
  previewDraftId?: number
  previewRows?: Record<string, any>[]
  page: {
    id: number
    name: string
    alias: string
    type: string
    folder_id: number
  }
  version: {
    id: number
    version: string
  }
  config: any // The JSON configuration data
}

export type ApiListResponse<T> = {
  data: T[]
  meta?: {
    page?: {
      number: number
      size: number
      total: number
      total_pages: number
    }
  }
}

export type ReceivingSlot = {
  id: string
  name: string
  active: boolean
  sort_order: number
}

export type InboundShipment = {
  id: string
  reference?: string | null
  client_id?: string | null
  type?: string | null
  status?: string | null
  planned_start_at?: string | null
  planned_end_at?: string | null
  receiving_slot_id?: string | null
  receiving_slot?: ReceivingSlot | null
  indicative_quantity?: number | null
}

export type TimelineData = {
  lanes: Array<{ id: string | number; title: string; group_title?: string | null }>
  items: Array<{
    id: string | number
    lane_id: string | number | null
    start_at: string
    end_at: string
    title: string
    subtitle?: string | null
    status?: string | null
    locked?: boolean | null
    link_page?: string | null
    [key: string]: any
  }>
  summary: Array<{ start_at: string; value: number | string | null }> | null
  truncated: boolean
}

export type MatrixCell = {
  row_key: string | number
  row_title: string
  col_key: string | number
  col_title: string
  value: number | string | null
  parent_key?: string | number | null
  editable?: boolean | null
}

export async function getMatrixData(
  pageName: string,
  params: URLSearchParams
): Promise<{ cells: MatrixCell[]; truncated: boolean }> {
  return http.get(`/gui/page/${encodeURIComponent(pageName)}/matrix?${params.toString()}`)
}

export async function saveMatrixCells(
  pageName: string,
  cells: Array<{ row_key: string | number; col_key: string | number; value: number | string | null }>,
  params: URLSearchParams
): Promise<{ status: 'ok'; saved: number; message: string }> {
  return http.post(`/gui/page/${encodeURIComponent(pageName)}/matrix/save?${params.toString()}`, { cells })
}

export async function getTimelineData(pageName: string, params: URLSearchParams): Promise<TimelineData> {
  return http.get<TimelineData>(`/gui/page/${encodeURIComponent(pageName)}/timeline?${params.toString()}`)
}

/** The row a record page shows, or null when there is no such record. */
export async function getRecordData(
  pageName: string,
  params: URLSearchParams
): Promise<{ record: Record<string, any> | null }> {
  return http.get(`/gui/page/${encodeURIComponent(pageName)}/record?${params.toString()}`)
}

export async function getPageConfig(pageName: string, params?: URLSearchParams): Promise<PageConfig> {
  const qs = params && params.toString() ? `?${params.toString()}` : ''
  return http.get<PageConfig>(`/gui/page/${encodeURIComponent(pageName)}${qs}`)
}

export async function listReceivingSlots(params?: URLSearchParams): Promise<ApiListResponse<ReceivingSlot>> {
  const qs = params && params.toString() ? `?${params.toString()}` : ''
  return http.get<ApiListResponse<ReceivingSlot>>(`/api/receiving-slots${qs}`)
}

export async function listInboundShipments(params?: URLSearchParams): Promise<ApiListResponse<InboundShipment>> {
  const qs = params && params.toString() ? `?${params.toString()}` : ''
  return http.get<ApiListResponse<InboundShipment>>(`/api/inbound-shipments${qs}`)
}

export type InboundShipmentScheduleUpdate = {
  planned_start_at?: string | null
  planned_end_at?: string | null
  receiving_slot_id?: string | null
  status?: string | null
  reference?: string | null
  client_id?: string | null
  type?: string | null
  indicative_quantity?: number | null
}

export async function updateInboundShipmentSchedule(
  shipmentId: string,
  payload: InboundShipmentScheduleUpdate
): Promise<{ data: InboundShipment }> {
  return http.patch<{ data: InboundShipment }>(`/api/inbound-shipments/${encodeURIComponent(shipmentId)}`, payload)
}

export async function savePageHeader(pageName: string, header: { title: string }): Promise<{ status: string }> {
  return http.post<{ status: string }>(`/gui/page/${encodeURIComponent(pageName)}/save-header`, { header })
}

export async function savePageConfig(pageName: string, config: any) {
  return http.post<{ status: string; version: PageConfig['version'] }>(
    `/gui/page/${encodeURIComponent(pageName)}/save-config`,
    { config }
  )
}

export type ReportRenderResponse = {
  title: string
  parameters: Record<string, any>
  html: string
}

export type LabelRenderResponse = {
  title: string
  parameters: Record<string, any>
  media: {
    width_mm: number
    height_mm: number
    dpmm: number
    dpi: number
    orientation?: 'portrait' | 'landscape'
  }
  zpl: string
}

export type ReportDatasetPreviewResponse = {
  name: string
  mode: 'many' | 'one' | 'scalar'
  headers: string[]
  sample_data: any
  shape: any
  parameters: Record<string, any>
  page: {
    id: number
    name: string
    alias: string
    type: string
  }
}

export async function renderReportPage(pageName: string, params?: URLSearchParams): Promise<ReportRenderResponse> {
  const qs = params && params.toString() ? `?${params.toString()}` : ''
  return http.get<ReportRenderResponse>(`/gui/page/${encodeURIComponent(pageName)}/report/render${qs}`)
}

export async function renderLabelPage(pageName: string, params?: URLSearchParams): Promise<LabelRenderResponse> {
  const qs = params && params.toString() ? `?${params.toString()}` : ''
  return http.get<LabelRenderResponse>(`/gui/page/${encodeURIComponent(pageName)}/label/render${qs}`)
}

export async function previewReportDataset(
  pageName: string,
  datasetName: string,
  config?: any,
  params?: Record<string, any>
): Promise<ReportDatasetPreviewResponse> {
  return http.post<ReportDatasetPreviewResponse>(`/gui/page/${encodeURIComponent(pageName)}/report/preview-dataset`, {
    dataset_name: datasetName,
    config,
    params,
  })
}

export async function previewLabelDataset(
  pageName: string,
  datasetName: string,
  config?: any,
  params?: Record<string, any>
): Promise<ReportDatasetPreviewResponse> {
  return http.post<ReportDatasetPreviewResponse>(`/gui/page/${encodeURIComponent(pageName)}/label/preview-dataset`, {
    dataset_name: datasetName,
    config,
    params,
  })
}

export type SqlPreview = { headers: string[]; rows: any[][]; types: string[] }
export async function previewTableSql(pageName: string, config?: any): Promise<SqlPreview> {
  return http.post<SqlPreview>(
    `/gui/page/${encodeURIComponent(pageName)}/preview-sql`,
    config ? { config } : { config: undefined }
  )
}

export async function proposeReconciledColumns(
  pageName: string,
  config?: any
): Promise<{ columns: Record<string, any> }> {
  return http.post<{ columns: Record<string, any> }>(
    `/gui/page/${encodeURIComponent(pageName)}/reconcile-columns-proposed`,
    config ? { config } : {}
  )
}

export type DataTableParams = {
  start?: number
  length?: number
  draw?: number
  'order[0][column]'?: number
  'order[0][name]'?: string
  'order[0][dir]'?: 'asc' | 'desc'
  filters?: string
  [key: string]: any // For dynamic parameters
}

export type DataTableResponse = {
  draw: number
  recordsTotal: number
  recordsFiltered: number
  data: any[]
}

export type TableViewFilterCondition = {
  type: string
  value: any
}

export type TableViewColumnFilter =
  | TableViewFilterCondition
  | {
      operator: 'and' | 'or'
      conditions: TableViewFilterCondition[]
    }

export type TableViewState = {
  sort_column?: string
  sort_dir?: 'asc' | 'desc'
  filters?: Record<string, TableViewColumnFilter>
  hidden_columns?: string[]
}

export type TableViewSummary = {
  id: number
  name: string
  scope: 'GLOBAL' | 'USER'
  owner_user_id: number | null
  owner_label: string | null
  is_default: boolean
  state: TableViewState
  can_edit: boolean
  can_delete: boolean
}

export type TableViewListResponse = {
  views: TableViewSummary[]
  default_view_id: number | null
  capabilities: {
    can_create_global: boolean
  }
}

export type TableViewPayload = {
  name?: string
  scope?: 'GLOBAL' | 'USER'
  is_default?: boolean
  state?: TableViewState
}

export type ZoneSummary = {
  id: string
  description: string | null
}

export type AreaSummary = {
  id: string
  name: string | null
}

export type AreaZoneMapping = {
  area_id: string
  zone_id: string
}

function tableQuery(params: DataTableParams): URLSearchParams {
  const queryString = new URLSearchParams()

  // Add standard DataTable parameters
  if (params.start !== undefined) queryString.set('start', params.start.toString())
  if (params.length !== undefined) queryString.set('length', params.length.toString())
  if (params.draw !== undefined) queryString.set('draw', params.draw.toString())
  if (params['order[0][column]'] !== undefined)
    queryString.set('order[0][column]', params['order[0][column]'].toString())
  if (params['order[0][dir]']) queryString.set('order[0][dir]', params['order[0][dir]'])
  if (params.filters) queryString.set('filters', params.filters)

  // Add any other dynamic parameters
  Object.entries(params).forEach(([key, value]) => {
    if (
      !['start', 'length', 'draw', 'order[0][column]', 'order[0][dir]', 'filters'].includes(key) &&
      value !== undefined
    ) {
      queryString.set(key, value.toString())
    }
  })

  return queryString
}

export async function getTableData(pageName: string, params: DataTableParams = {}): Promise<DataTableResponse> {
  return http.get<DataTableResponse>(`/pages/${pageName}/table/datatables/json/?${tableQuery(params)}`)
}

export type TableExportLayout = { id: number; name: string; file_format: 'xlsx' | 'csv' }

export async function getTableExportLayouts(pageName: string): Promise<TableExportLayout[]> {
  const response = await http.get<{ data: TableExportLayout[] }>(
    `/pages/${encodeURIComponent(pageName)}/table/export/layouts`
  )
  return response.data
}

export function tableExportUrl(
  pageName: string,
  params: DataTableParams,
  choice: { format?: 'xlsx' | 'csv'; layout?: number; columns: string[] }
): string {
  const query = tableQuery(params)
  if (choice.format) query.set('format', choice.format)
  if (choice.layout) query.set('layout', String(choice.layout))
  query.set('columns', choice.columns.join(','))
  return `/pages/${encodeURIComponent(pageName)}/table/export?${query}`
}

export async function listTableViews(pageName: string): Promise<TableViewListResponse> {
  return http.get<TableViewListResponse>(`/gui/page/${encodeURIComponent(pageName)}/views`)
}

export async function createTableView(pageName: string, payload: TableViewPayload): Promise<TableViewListResponse> {
  return http.post<TableViewListResponse>(`/gui/page/${encodeURIComponent(pageName)}/views`, payload)
}

export async function updateTableView(
  pageName: string,
  viewId: number,
  payload: TableViewPayload
): Promise<TableViewListResponse> {
  return http.patch<TableViewListResponse>(`/gui/page/${encodeURIComponent(pageName)}/views/${viewId}`, payload)
}

export async function deleteTableView(pageName: string, viewId: number): Promise<TableViewListResponse> {
  return http.delete<TableViewListResponse>(`/gui/page/${encodeURIComponent(pageName)}/views/${viewId}`)
}

export async function listZones(opts?: {
  q?: string
  page?: number
  size?: number
  sort?: string
}): Promise<{ data: ZoneSummary[]; meta: any }> {
  const params = new URLSearchParams()
  if (opts?.q) params.set('filter[q]', opts.q)
  if (opts?.page) params.set('page[number]', String(opts.page))
  if (opts?.size) params.set('page[size]', String(opts.size))
  if (opts?.sort) params.set('sort', opts.sort)
  const qs = params.toString()
  return http.get<{ data: ZoneSummary[]; meta: any }>(`/api/zones${qs ? `?${qs}` : ''}`)
}

export async function listAreas(opts?: {
  q?: string
  page?: number
  size?: number
  sort?: string
}): Promise<{ data: AreaSummary[]; meta: any }> {
  const params = new URLSearchParams()
  if (opts?.q) params.set('filter[q]', opts.q)
  if (opts?.page) params.set('page[number]', String(opts.page))
  if (opts?.size) params.set('page[size]', String(opts.size))
  if (opts?.sort) params.set('sort', opts.sort)
  const qs = params.toString()
  return http.get<{ data: AreaSummary[]; meta: any }>(`/api/areas${qs ? `?${qs}` : ''}`)
}

export async function listAreaZoneMappings(opts?: {
  area_id?: string
  zone_id?: string
  page?: number
  size?: number
  sort?: string
}): Promise<{ data: AreaZoneMapping[]; meta: any }> {
  const params = new URLSearchParams()
  if (opts?.area_id) params.set('filter[area_id]', opts.area_id)
  if (opts?.zone_id) params.set('filter[zone_id]', opts.zone_id)
  if (opts?.page) params.set('page[number]', String(opts.page))
  if (opts?.size) params.set('page[size]', String(opts.size))
  if (opts?.sort) params.set('sort', opts.sort)
  const qs = params.toString()
  return http.get<{ data: AreaZoneMapping[]; meta: any }>(`/api/area-zones${qs ? `?${qs}` : ''}`)
}

// ------------------------
// Dynamic Form API helpers
// ------------------------

export type FormLoadResponse = {
  values: Record<string, any>
  autocomplete_texts?: Record<string, string>
}

export async function loadFormData(pageName: string, params?: URLSearchParams): Promise<FormLoadResponse> {
  const qs = params && params.toString() ? `?${params.toString()}` : ''
  return http.get<FormLoadResponse>(`/gui/page/${encodeURIComponent(pageName)}/form/load${qs}`)
}

export type LoadSqlPreview = { headers: string[]; rows: any[][]; error?: string }
export async function previewLoadSql(pageName: string, params?: URLSearchParams): Promise<LoadSqlPreview> {
  const qs = params && params.toString() ? `?${params.toString()}` : ''
  return http.get<LoadSqlPreview>(`/gui/page/${encodeURIComponent(pageName)}/form/preview-load${qs}`)
}

export type FormSubmitPayload = {
  action_id: string
  form_data: Record<string, any>
}

export type ActionSelectionMode = 'none' | 'single' | 'multiple'

export type ActionMapping = {
  type?: string
  value?: any
  ['mapping-type']?: string
  column?: string
}

export type ActionNavigateConfig = {
  /** A page name, an app route ("#/admin/pages"), or a value source resolved after the action. */
  page?: string | { type: string; value: string }
  params?: Record<string, ActionMapping | string>
  open_mode?: 'direct' | 'modal' | 'side'
}

export type ActionSuccessConfig = {
  /** May use {result.key}, {form.field}, {row.column} and {params.name}; missing values render empty. */
  message?: string
  /** "dialog" shows the message in a dialog the user closes, with a Copy button. */
  message_mode?: 'toast' | 'dialog'
  /** Dialog only: what Copy copies (same placeholders); defaults to the whole message. */
  copy?: string
  /** Dialog only: text of a tick box that must be ticked before the dialog can close. */
  acknowledge?: string
  refresh?: 'none' | 'page' | 'table' | 'close_and_refresh'
  navigate?: ActionNavigateConfig
}

export type ButtonActionConfig = {
  type?: 'sql' | 'request' | 'operation' | 'navigate'
  sql?: string
  operation?: string
  request?: {
    method: string
    url: string
    json_mapping?: Record<string, any>
    query_mapping?: Record<string, any>
    path_mapping?: Record<string, any>
  }
  selection?: ActionSelectionMode
  input?: Record<string, ActionMapping | string>
  confirm?: string | { message?: string }
  on_success?: ActionSuccessConfig
}

export type PageButtonActionPayload = {
  form_data?: Record<string, any>
  selected_row?: Record<string, any>
  selected_rows?: Array<Record<string, any>>
  /** Act on every row matching this search and these filters. `count` is the number the user was shown. */
  select_all?: { search: string; filters: string; count: number }
  /** The record page this page is a section of. The server loads the record itself. */
  record?: { page: string; params: Record<string, string> }
}

export type PageButtonNavigateResponse = {
  page?: string
  params?: Record<string, any>
  open_mode?: 'direct' | 'modal' | 'side'
}

export type PageButtonActionResponse = {
  status?: 'ok'
  message?: string
  message_mode?: 'dialog'
  copy_text?: string
  acknowledge?: string
  result?: any
  refresh?: 'none' | 'page' | 'table' | 'close_and_refresh'
  navigate?: PageButtonNavigateResponse
  redirect_url?: string
  action_result?: any
  errors?: Record<string, string>
  error?: string
  details?: string
  code?: string
  error_id?: string
}

export type FormSubmitResponse = PageButtonActionResponse

// An action whose answer never arrived may still have been carried out. Trying the same thing again
// sends the same key, so an operation that records its requests answers instead of repeating the work.
const RETRY_WINDOW_MS = 10 * 60 * 1000
const unansweredActions = new Map<string, { key: string; sentAt: number }>()

function actionRequestKey(request: string): string {
  const now = Date.now()
  unansweredActions.forEach((entry, name) => now - entry.sentAt > RETRY_WINDOW_MS && unansweredActions.delete(name))
  const key = unansweredActions.get(request)?.key || newRequestId()
  unansweredActions.set(request, { key, sentAt: now })
  return key
}

export async function executePageButtonAction(
  pageName: string,
  buttonId: string,
  payload: PageButtonActionPayload,
  params?: URLSearchParams
): Promise<PageButtonActionResponse> {
  const actionParams = new URLSearchParams(params)
  actionParams.set('timezone', Intl.DateTimeFormat().resolvedOptions().timeZone)
  const url = `/gui/page/${encodeURIComponent(pageName)}/actions/${encodeURIComponent(buttonId)}/execute?${actionParams.toString()}`
  const request = `${url} ${JSON.stringify(payload)}`
  const headers = { 'Idempotency-Key': actionRequestKey(request) }
  try {
    const response = await http.post<PageButtonActionResponse>(url, payload, { headers })
    unansweredActions.delete(request)
    // An operation can answer with a file, such as a blank template.
    if (response?.result?.download?.content) saveFile(response.result.download)
    return response
  } catch (e: any) {
    // A refusal is an answer. A gateway error or a lost connection is not.
    if (e instanceof HttpError && e.status < 500) unansweredActions.delete(request)
    if (e instanceof HttpError && e.status === 400) {
      const data = e.data || {}
      const errors =
        data && typeof data.errors === 'object' && Object.keys(data.errors).length > 0
          ? (data.errors as Record<string, string>)
          : undefined
      return {
        errors,
        error: data.error || undefined,
        details: data.details || undefined,
        code: data.code || undefined,
        error_id: data.error_id || undefined,
      }
    }
    throw e
  }
}

export async function submitFormAction(
  pageName: string,
  payload: FormSubmitPayload,
  params?: URLSearchParams
): Promise<FormSubmitResponse> {
  return executePageButtonAction(pageName, payload.action_id, { form_data: payload.form_data }, params)
}

// Autocomplete suggestions helper
export type AutocompleteItem = { id: string | number; name: string }
export type LookupSourceSummary = {
  id: number
  code: string
  description?: string | null
  sql_query?: string
  is_active: boolean
  min_term_length: number
  default_limit: number
  max_limit: number
  timeout_ms: number
  created_at?: string | null
  updated_at?: string | null
}
export type GlobalSearchResult = {
  source_code: string
  result_type: string
  title: string
  subtitle?: string | null
  badge?: string | null
  target_page: string
  params: Record<string, string | number | boolean | null>
}
export type SearchSourceSummary = {
  id: number
  code: string
  description?: string | null
  result_type: string
  sql_query?: string
  target_page: string
  param_mapping: Record<string, string>
  is_active: boolean
  min_term_length: number
  max_results: number
  timeout_ms: number
  created_at?: string | null
  updated_at?: string | null
}
export async function fetchLookup(
  lookupSource: string,
  term: string,
  limit = 10,
  lookupParams?: Record<string, string | number | boolean | null | undefined>
): Promise<AutocompleteItem[]> {
  const searchParams = new URLSearchParams({ term, limit: String(limit) })
  if (lookupParams) {
    Object.entries(lookupParams).forEach(([name, value]) => {
      if (value === undefined || value === null) return
      searchParams.set(`param[${name}]`, String(value))
    })
  }
  const response = await http.get<{ data: AutocompleteItem[] }>(
    `/api/lookups/${encodeURIComponent(lookupSource)}?${searchParams.toString()}`
  )
  return response.data
}

// Unified Logs API
export type LogService = {
  id: string
  name: string
  exists: boolean
  entry_count: number
  type: 'json_lines'
}

export type LogServicesResponse = {
  services: LogService[]
}

export type LogEntry = {
  timestamp: string
  level: string
  service: string
  logger: string
  message: string
  module: string
  function: string
  line: number | null
  [key: string]: any
}

export type LogEntriesResponse = {
  service: string
  service_name: string
  type: 'json_lines'
  filters?: {
    level?: string
    search?: string
    limit: number
  }
  count: number
  entries: LogEntry[]
}

export type LogStatsResponse = {
  total_size_bytes: number
  total_size_mb: number
  services: Record<
    string,
    {
      name: string
      exists: boolean
      size_bytes?: number
      size_mb?: number
      file_count?: number
    }
  >
}

export async function getLogServices(): Promise<LogServicesResponse> {
  return http.get<LogServicesResponse>('/api/logs/services')
}

export async function getLogEntries(
  service: string,
  opts?: { level?: string; limit?: number; search?: string; sessionId?: string }
): Promise<LogEntriesResponse> {
  const params = new URLSearchParams()
  if (opts?.level) params.set('level', opts.level)
  if (opts?.limit) params.set('limit', String(opts.limit))
  if (opts?.search) params.set('search', opts.search)
  if (opts?.sessionId) params.set('session_id', opts.sessionId)
  const qs = params.toString()
  return http.get<LogEntriesResponse>(`/api/logs/${service}${qs ? `?${qs}` : ''}`)
}

export async function getLogStats(): Promise<LogStatsResponse> {
  return http.get<LogStatsResponse>('/api/logs/stats')
}

// Get available models and their attributes for autocomplete configuration
export type ModelAttribute = { name: string; type: string }
export async function listLookupSources(opts?: {
  active?: boolean
  q?: string
  page?: number
  pageSize?: number
  sort?: string
}): Promise<{ data: LookupSourceSummary[]; meta: any }> {
  const params = new URLSearchParams()
  if (opts?.active !== undefined) params.set('filter[active]', String(opts.active))
  if (opts?.q) params.set('filter[q]', opts.q)
  if (opts?.page) params.set('page[number]', String(opts.page))
  if (opts?.pageSize) params.set('page[size]', String(opts.pageSize))
  if (opts?.sort) params.set('sort', opts.sort)
  const qs = params.toString()
  return http.get<{ data: LookupSourceSummary[]; meta: any }>(`/api/engine/lookup-sources${qs ? `?${qs}` : ''}`)
}

export async function updateLookupSource(
  code: string,
  payload: {
    description?: string | null
    sql_query?: string
    is_active?: boolean
    min_term_length?: number
    default_limit?: number
    max_limit?: number
    timeout_ms?: number
  }
): Promise<{ data: LookupSourceSummary }> {
  return http.patch<{ data: LookupSourceSummary }>(`/api/engine/lookup-sources/${encodeURIComponent(code)}`, payload)
}

export async function setLookupSourceActive(code: string, isActive: boolean): Promise<{ data: LookupSourceSummary }> {
  return updateLookupSource(code, { is_active: isActive })
}

export async function deactivateLookupSource(code: string): Promise<void> {
  await setLookupSourceActive(code, false)
}

export async function searchGlobalSources(
  term: string,
  opts?: { signal?: AbortSignal }
): Promise<{ data: GlobalSearchResult[] }> {
  const params = new URLSearchParams({ term })
  return http.get<{ data: GlobalSearchResult[] }>(`/api/search?${params.toString()}`, { signal: opts?.signal })
}

export async function updateSearchSource(
  code: string,
  payload: {
    description?: string | null
    result_type?: string
    sql_query?: string
    target_page?: string
    param_mapping?: Record<string, string>
    is_active?: boolean
    min_term_length?: number
    max_results?: number
    timeout_ms?: number
  }
): Promise<{ data: SearchSourceSummary }> {
  return http.patch<{ data: SearchSourceSummary }>(`/api/engine/search-sources/${encodeURIComponent(code)}`, payload)
}

export async function setSearchSourceActive(code: string, isActive: boolean): Promise<{ data: SearchSourceSummary }> {
  return updateSearchSource(code, { is_active: isActive })
}

export async function deactivateSearchSource(code: string): Promise<void> {
  await setSearchSourceActive(code, false)
}

export type ModelOption = { value: string; label: string }
export async function fetchLookupOptions(
  lookupSource: string,
  opts?: {
    limit?: number
    term?: string
    params?: Record<string, string | number | boolean | null | undefined>
  }
): Promise<{ options: ModelOption[]; count: number }> {
  const params = new URLSearchParams()
  if (opts?.limit) params.set('limit', String(opts.limit))
  if (opts?.term) params.set('term', opts.term)
  if (opts?.params) {
    Object.entries(opts.params).forEach(([name, value]) => {
      if (value === undefined || value === null) return
      params.set(`param[${name}]`, String(value))
    })
  }
  const qs = params.toString()
  const response = await http.get<{ data: AutocompleteItem[] }>(
    `/api/lookups/${encodeURIComponent(lookupSource)}${qs ? `?${qs}` : ''}`
  )
  const options = response.data.map(item => ({ value: String(item.id), label: item.name }))
  return { options, count: options.length }
}

// ---------------------------
// Page Manager (Admin) API
// ---------------------------

export type PageSummary = {
  id: number
  name: string
  alias: string
  weight: number
  active: boolean
  visible_on_menu: boolean
  type: string
  live_version?: { id: number; version: string } | null
}

export type FolderSummary = {
  id: number
  name: string
  icon: string
  weight: number
  parent_id?: number | null
  pages: PageSummary[]
}

export async function listFoldersWithPages(): Promise<{ folders: FolderSummary[] }> {
  return http.get<{ folders: FolderSummary[] }>(`/gui/admin/pages/folders`)
}

export async function reorderPages(folderId: number, orderedIds: number[]): Promise<{ status: string }> {
  return http.post<{ status: string }>(`/gui/admin/pages/reorder`, { folder_id: folderId, ordered_ids: orderedIds })
}

export async function reorderFolders(orderedIds: number[]): Promise<{ status: string }> {
  return http.post<{ status: string }>(`/gui/admin/pages/folders/reorder`, { ordered_ids: orderedIds })
}

export async function setPageVisibility(
  pageId: number,
  visible: boolean
): Promise<{ status: string; visible_on_menu: boolean }> {
  return http.post<{ status: string; visible_on_menu: boolean }>(`/gui/admin/pages/page/${pageId}/visibility`, {
    visible,
  })
}

export async function setPageActive(pageId: number, active: boolean): Promise<{ status: string; active: boolean }> {
  return http.post<{ status: string; active: boolean }>(`/gui/admin/pages/page/${pageId}/active`, { active })
}

export async function movePage(pageId: number, folderId: number): Promise<{ status: string }> {
  return http.post<{ status: string }>(`/gui/admin/pages/page/${pageId}/move`, { folder_id: folderId })
}

// Versions & Page admin
export type PageVersion = { id: number; version: string; live: boolean }
export async function listVersions(pageId: number): Promise<{ versions: PageVersion[] }> {
  return http.get<{ versions: PageVersion[] }>(`/gui/admin/pages/page/${pageId}/versions`)
}
export async function setLiveVersion(pageId: number, versionId: number): Promise<{ status: string }> {
  return http.post<{ status: string }>(`/gui/admin/pages/page/${pageId}/versions/set-live`, { version_id: versionId })
}
export async function duplicateVersion(
  pageId: number,
  versionId: number,
  newName?: string
): Promise<{ status: string; version: PageVersion }> {
  return http.post<{ status: string; version: PageVersion }>(`/gui/admin/pages/page/${pageId}/versions/duplicate`, {
    version_id: versionId,
    new_name: newName,
  })
}
export async function renameVersion(pageId: number, versionId: number, newName: string): Promise<{ status: string }> {
  return http.post<{ status: string }>(`/gui/admin/pages/page/${pageId}/versions/rename`, {
    version_id: versionId,
    new_name: newName,
  })
}
export async function deleteVersion(pageId: number, versionId: number): Promise<{ status: string }> {
  return http.post<{ status: string }>(`/gui/admin/pages/page/${pageId}/versions/delete`, { version_id: versionId })
}
export async function revertVersion(
  pageId: number,
  versionId: number,
  newName?: string
): Promise<{ status: string; version: PageVersion }> {
  return http.post<{ status: string; version: PageVersion }>(`/gui/admin/pages/page/${pageId}/versions/revert`, {
    version_id: versionId,
    new_name: newName,
  })
}
export async function createPage(payload: {
  folder_id: number
  name: string
  alias: string
  type: string
}): Promise<any> {
  return http.post(`/gui/admin/pages/page/create`, payload)
}
export async function duplicatePage(
  pageId: number,
  payload: { name: string; alias: string; folder_id?: number }
): Promise<any> {
  return http.post(`/gui/admin/pages/page/${pageId}/duplicate`, payload)
}
export async function updatePageAttributes(pageId: number, payload: { name?: string; alias?: string }): Promise<any> {
  return http.post(`/gui/admin/pages/page/${pageId}/attributes`, payload)
}

export async function updateFolder(
  folderId: number,
  payload: { name?: string; icon?: string; weight?: number; parent_id?: number | null }
): Promise<any> {
  return http.post(`/gui/admin/pages/folder/${folderId}`, payload)
}

export async function deletePage(pageId: number): Promise<{ status: string; folder_id: number }> {
  return http.post(`/gui/admin/pages/page/${pageId}/delete`, {})
}

export async function createFolder(payload: {
  name: string
  icon?: string
  weight?: number
  parent_id?: number | null
}): Promise<{ status: string; folder: FolderSummary }> {
  try {
    return await http.post(`/gui/page-manager/folders/create`, payload)
  } catch {
    // Fallback to legacy alias
    return http.post(`/gui/admin/pages/folder/create`, payload)
  }
}

export async function deleteFolder(folderId: number): Promise<{ status: string }> {
  return http.delete(`/gui/page-manager/folders/${folderId}`)
}

// ---------------------------
// Admin: Global settings & branding
// ---------------------------

export type GlobalSetting = {
  key: string
  value: string | null
  description?: string | null
  updated_at?: string | null
}

export async function getAdminSettings(): Promise<{ settings: GlobalSetting[] }> {
  return http.get<{ settings: GlobalSetting[] }>(`/gui/admin/settings`)
}

export async function upsertAdminSetting(payload: {
  key: string
  value: string | null
  description?: string | null
}): Promise<{ status: string }> {
  return http.post<{ status: string }>(`/gui/admin/settings`, payload)
}

export async function deleteAdminSetting(key: string): Promise<{ status: string }> {
  return http.delete(`/gui/admin/settings/${encodeURIComponent(key)}`)
}

// ---------------------------------------------------------------------------
// Lifecycle (configurable wave/order status engine)
// ---------------------------------------------------------------------------

export type LifecycleRule = {
  status: string
  when: Record<string, boolean>
}

export type LifecycleSection = {
  terminal_statuses: string[]
  rules: LifecycleRule[]
}

export type LifecycleConfig = {
  wave: LifecycleSection & { order_status_groups?: Record<string, string[]> }
  order: LifecycleSection
}

export type LifecycleConfigEnvelope = {
  config: LifecycleConfig
  is_default: boolean
  available_signals: { wave: string[]; order: string[] }
  default_config: LifecycleConfig
}

export type LifecycleDiagnose = {
  wave_id?: number | null
  order_id?: string | null
  current_status: string | null
  is_terminal: boolean
  released_at?: string | null
  cancelled_at?: string | null
  computed_status: string | null
  signals: Record<string, boolean>
  matched_rules: LifecycleRule[]
}

export async function getLifecycleConfig(): Promise<LifecycleConfigEnvelope> {
  return http.get<LifecycleConfigEnvelope>('/api/lifecycle/config')
}

export async function putLifecycleConfig(config: LifecycleConfig): Promise<LifecycleConfigEnvelope> {
  return http.put<LifecycleConfigEnvelope>('/api/lifecycle/config', config)
}

export async function validateLifecycleConfig(config: LifecycleConfig): Promise<LifecycleConfigEnvelope> {
  return http.post<LifecycleConfigEnvelope>('/api/lifecycle/config/validate', config)
}

export async function resetLifecycleConfig(): Promise<LifecycleConfigEnvelope> {
  return http.post<LifecycleConfigEnvelope>('/api/lifecycle/config/reset')
}

export async function diagnoseLifecycleWave(waveId: number): Promise<LifecycleDiagnose> {
  return http.get<LifecycleDiagnose>(`/api/lifecycle/diagnose/waves/${waveId}`)
}

export async function diagnoseLifecycleOrder(orderId: string): Promise<LifecycleDiagnose> {
  return http.get<LifecycleDiagnose>(`/api/lifecycle/diagnose/orders/${encodeURIComponent(orderId)}`)
}

export async function recomputeLifecycleWave(waveId: number): Promise<{ id: number; status: string | null }> {
  return http.post<{ id: number; status: string | null }>(`/api/lifecycle/recompute/waves/${waveId}`)
}

export async function recomputeLifecycleOrder(orderId: string): Promise<{ id: string; status: string | null }> {
  return http.post<{ id: string; status: string | null }>(
    `/api/lifecycle/recompute/orders/${encodeURIComponent(orderId)}`
  )
}

export async function recomputeLifecycleAll(): Promise<{ waves_processed: number; orders_processed: number }> {
  return http.post<{ waves_processed: number; orders_processed: number }>(`/api/lifecycle/recompute/all`)
}

export type ClientSummary = {
  id: string
  name: string
  active: boolean
}

export type OwnerSummary = {
  id: string
  client_id: string
  name: string
  active: boolean
}

export async function listClients(): Promise<{ data: ClientSummary[]; meta?: any }> {
  return http.get<{ data: ClientSummary[]; meta?: any }>('/api/clients')
}

export async function createClient(payload: ClientSummary): Promise<{ data: ClientSummary }> {
  return http.post<{ data: ClientSummary }>('/api/clients', payload)
}

export async function updateClient(
  clientId: string,
  payload: Partial<Omit<ClientSummary, 'id'>>
): Promise<{ data: ClientSummary }> {
  return http.patch<{ data: ClientSummary }>(`/api/clients/${encodeURIComponent(clientId)}`, payload)
}

export async function listOwners(clientId?: string): Promise<{ data: OwnerSummary[]; meta?: any }> {
  const qs = clientId ? `?filter[client_id]=${encodeURIComponent(clientId)}` : ''
  return http.get<{ data: OwnerSummary[]; meta?: any }>(`/api/owners${qs}`)
}

export async function createOwner(payload: OwnerSummary): Promise<{ data: OwnerSummary }> {
  return http.post<{ data: OwnerSummary }>('/api/owners', payload)
}

export async function updateOwner(
  ownerId: string,
  payload: Partial<Omit<OwnerSummary, 'id' | 'client_id'>>
): Promise<{ data: OwnerSummary }> {
  return http.patch<{ data: OwnerSummary }>(`/api/owners/${encodeURIComponent(ownerId)}`, payload)
}

export type SequenceNextResponse = {
  code: string
  count: number
  values: number[]
  formatted: string[] | null
}

export async function getNextSequenceValues(
  code: string,
  count: number = 1,
  format: boolean = false
): Promise<{ data: SequenceNextResponse }> {
  return http.post<{ data: SequenceNextResponse }>(`/api/sequences/${encodeURIComponent(code)}/next`, { count, format })
}

// ---------------------------
// Handset Process Categories
// ---------------------------

export type HandsetProcessCategory = {
  id: number
  name: string
  sort_order: number
}

export async function listHandsetProcessCategories(): Promise<HandsetProcessCategory[]> {
  return http.get<HandsetProcessCategory[]>('/handset/process-categories')
}

export async function createHandsetProcessCategory(payload: {
  name: string
  sort_order?: number
}): Promise<HandsetProcessCategory> {
  return http.post<HandsetProcessCategory>('/handset/process-categories', payload)
}

export async function updateHandsetProcessCategory(
  id: number,
  payload: { name?: string; sort_order?: number }
): Promise<HandsetProcessCategory> {
  return http.patch<HandsetProcessCategory>(`/handset/process-categories/${id}`, payload)
}

export async function deleteHandsetProcessCategory(id: number): Promise<void> {
  await http.delete(`/handset/process-categories/${id}`)
}

export async function reorderHandsetProcessCategories(orderedIds: number[]): Promise<HandsetProcessCategory[]> {
  return http.post<HandsetProcessCategory[]>('/handset/process-categories/reorder', { ordered_ids: orderedIds })
}

// ---------------------------
// Handset configuration
// ---------------------------

export type HandsetConfig = {
  handset_server_port: number
  status: string
}

export async function getHandsetConfig(): Promise<HandsetConfig> {
  return http.get<HandsetConfig>('/handset/config')
}

// ---------------------------
// Handset Processes Admin API
// ---------------------------

export type HandsetProcess = {
  id: number
  name: string
  default_menu_path: string | null
  handset_path?: string | null
  description: string | null
  category: string | null
  script_location: string
  active: boolean
  settings: Record<string, any>
  process_key?: string | null
  is_library?: boolean
}

export type HandsetProcessInstall = {
  id: number
  process_id: number
  menu_path: string | null
  display_name: string
  category: string | null
  active: boolean
  sort_order?: number
  settings: Record<string, any>
  process?: HandsetProcess
}

export type DiscoveredScript = {
  name: string
  description: string
  category: string
  default_menu_path: string
  handset_path?: string
  script_location: string
  settings_definition: Record<string, any>
}

// Screens and flow derived from a process script's source (read-only).
/** Something shown only when a setting has (or lacks) a value. */
export type HandsetFlowCondition = {
  setting: string
  default: unknown
  op: 'truthy' | 'falsy' | 'eq' | 'ne'
  value: unknown
}

export type HandsetFlowText = {
  kind: 'literal' | 'template' | 'dynamic'
  text?: string
  source?: string
  placeholders?: string[]
  via?: 'inline' | 'variable' | 'constant' | 'parameter'
  name?: string
  span?: { line: number; col: number; end_line: number; end_col: number }
  /** Set when the text lives in another file, such as a shared flow; span is then a place in that file. */
  file?: string
  /** For text worked out at runtime: the first wording it may use, and all of them. */
  fallback?: HandsetFlowText
  variants?: HandsetFlowText[]
  /** The text as one app shows it, with that app's settings filled in. */
  preview?: string
  conditions?: HandsetFlowCondition[]
}

export type HandsetFlowScreen = {
  id: string
  kind: 'input' | 'alert' | 'title'
  function: string
  stage: string | null
  line: number
  text: HandsetFlowText
  input_type?: string
  options?: string[] | { dynamic: string } | null
  severity?: string
  /** Present when the screen is shown by a called flow or helper, not written in this stage. */
  origin?: { file: string; function: string; call_line: number }
  conditions?: HandsetFlowCondition[]
  option_conditions?: Record<string, HandsetFlowCondition[]>
}

export type HandsetFlowNode = {
  id: string
  kind: 'function' | 'stage' | 'external' | 'exit' | 'unknown'
  label: string
  line?: number | null
  end_line?: number | null
  function?: string
  file?: string
  screens: string[]
  missing_branch?: boolean
  unreachable?: boolean
  /** Every caller already shows this node's screens as its own. */
  folded?: boolean
}

export type HandsetFlowEdge = {
  from: string
  to: string
  kind: 'entry' | 'transition' | 'exit' | 'call'
  lines: number[]
  /** What the operator does to cause this step: "back", "continue", an option's text, or "not:<one>". */
  triggers?: string[]
}

export type HandsetProcessFlow = {
  script_location: string
  name: string
  style: 'stages' | 'functions'
  screens: HandsetFlowScreen[]
  nodes: HandsetFlowNode[]
  edges: HandsetFlowEdge[]
  summary: { screens: number; editable: number; stages: number; functions: number; shared_flows: number }
  /** The handset title bar text, when the script sets one. */
  title?: string | null
  /** Present when the flow was narrowed to one app: the settings that decided what is shown. */
  settings_applied?: Record<string, unknown>
}

/** With an install id, the flow is narrowed to what that app shows with its settings. */
export async function getHandsetProcessFlow(processId: number, installId?: number): Promise<HandsetProcessFlow> {
  return http.get<HandsetProcessFlow>(
    `/handset/processes/${processId}/flow${installId ? `?install_id=${installId}` : ''}`
  )
}

export async function updateHandsetProcessFlowText(
  processId: number,
  edit: {
    span: NonNullable<HandsetFlowText['span']>
    expected_text: string
    text: string
    install_id?: number
    /** The shared flow file the text lives in, when it is not in the process script. */
    file?: string
  }
): Promise<HandsetProcessFlow> {
  return http.patch<HandsetProcessFlow>(`/handset/processes/${processId}/flow/text`, edit)
}

/** Gives one app its own copy of its process script and moves the app onto it. */
export async function forkHandsetProcessInstall(installId: number): Promise<HandsetProcessInstall> {
  return http.post<HandsetProcessInstall>(`/handset/process-installs/${installId}/fork`, {})
}

export type HandsetFlowSource = { line: number; end_line: number; lines: string[] }

/** The source lines behind one part of a process, for reading only. */
export async function getHandsetProcessFlowSource(
  processId: number,
  range: { line: number; end_line: number; file?: string }
): Promise<HandsetFlowSource> {
  const query = new URLSearchParams({ line: String(range.line), end_line: String(range.end_line) })
  if (range.file) query.set('file', range.file)
  return http.get<HandsetFlowSource>(`/handset/processes/${processId}/flow/source?${query}`)
}

export async function listHandsetProcesses(): Promise<HandsetProcess[]> {
  return http.get<HandsetProcess[]>('/handset/processes')
}

export async function getHandsetProcess(processId: number): Promise<HandsetProcess> {
  return http.get<HandsetProcess>(`/handset/processes/${processId}`)
}

export async function listHandsetTemplates(): Promise<HandsetProcess[]> {
  return http.get<HandsetProcess[]>('/handset/processes/templates')
}

export async function discoverHandsetScripts(): Promise<DiscoveredScript[]> {
  return http.get<DiscoveredScript[]>('/handset/processes/discover')
}

export async function addHandsetProcess(payload: Partial<HandsetProcess>): Promise<HandsetProcess> {
  return http.post<HandsetProcess>('/handset/processes', payload)
}

export async function updateHandsetProcess(
  processId: number,
  payload: Partial<HandsetProcess>
): Promise<HandsetProcess> {
  return http.patch<HandsetProcess>(`/handset/processes/${processId}`, payload)
}

export async function duplicateHandsetProcess(
  processId: number,
  payload: { name?: string; default_menu_path?: string } = {}
): Promise<HandsetProcess> {
  return http.post<HandsetProcess>(`/handset/processes/${processId}/duplicate`, payload)
}

export async function deleteHandsetProcess(processId: number): Promise<void> {
  await http.delete(`/handset/processes/${processId}`)
}

export async function getHandsetProcessRoles(processId: number): Promise<number[]> {
  return http.get<number[]>(`/handset/processes/${processId}/roles`)
}

export async function setHandsetProcessRoles(
  processId: number,
  roleIds: number[]
): Promise<{ status: string; role_ids: number[] }> {
  return http.post<{ status: string; role_ids: number[] }>(`/handset/processes/${processId}/roles`, {
    role_ids: roleIds,
  })
}

export async function listHandsetProcessInstalls(): Promise<HandsetProcessInstall[]> {
  return http.get<HandsetProcessInstall[]>('/handset/process-installs')
}

export async function addHandsetProcessInstall(
  payload: Partial<HandsetProcessInstall>
): Promise<HandsetProcessInstall> {
  return http.post<HandsetProcessInstall>('/handset/process-installs', payload)
}

export async function updateHandsetProcessInstall(
  installId: number,
  payload: Partial<HandsetProcessInstall>
): Promise<HandsetProcessInstall> {
  return http.patch<HandsetProcessInstall>(`/handset/process-installs/${installId}`, payload)
}

export async function deleteHandsetProcessInstall(installId: number): Promise<void> {
  await http.delete(`/handset/process-installs/${installId}`)
}

export async function refreshHandsetProcessInstallSettings(installId: number): Promise<HandsetProcessInstall> {
  return http.post<HandsetProcessInstall>(`/handset/process-installs/${installId}/refresh-settings`, {})
}

export async function resetHandsetProcessInstallSettingsToDefaults(installId: number): Promise<HandsetProcessInstall> {
  return http.post<HandsetProcessInstall>(`/handset/process-installs/${installId}/reset-defaults`, {})
}

export async function getHandsetProcessInstallRoles(installId: number): Promise<number[]> {
  return http.get<number[]>(`/handset/process-installs/${installId}/roles`)
}

export async function setHandsetProcessInstallRoles(
  installId: number,
  roleIds: number[]
): Promise<{ status: string; role_ids: number[] }> {
  return http.post<{ status: string; role_ids: number[] }>(`/handset/process-installs/${installId}/roles`, {
    role_ids: roleIds,
  })
}

// ---------------------------
// Handset Process Design API
// ---------------------------

export type HandsetDesignNode = {
  id: string
  type: string
  data: Record<string, any>
  position: { x: number; y: number }
}

export type HandsetDesignEdge = {
  id: string
  source: string
  target: string
  sourceHandle?: string | null
  targetHandle?: string | null
  label?: any
  markerEnd?: any
}

export type HandsetDesignJson = {
  nodes: HandsetDesignNode[]
  edges: HandsetDesignEdge[]
  version?: string
  createdAt?: string
}

// ---------------------------
// Scheduler API
// ---------------------------

export type SchedulerJob = {
  running?: boolean
  running_seconds?: number
  overdue?: boolean
  last_success?: string | null
  consecutive_failures?: number
  history_available?: boolean
  history?: {
    started: string
    duration_ms: number | null
    manual: boolean
    error: string | null
    summary?: Record<string, number>
  }[]
  id: string
  func_ref: string
  trigger: string
  seconds?: number
  paused: boolean
  next_run_time?: string | null
  func?: string // Backwards-compat
}

export type SchedulerSetting = {
  value: any
  default: any
  type: 'String' | 'Boolean' | 'Integer'
  description: string
  options?: string[]
}

export type SchedulerSettings = Record<string, SchedulerSetting>

export async function listSchedulerJobs(): Promise<SchedulerJob[]> {
  return http.get<SchedulerJob[]>('/scheduler/jobs')
}

export type SchedulerTaskMetadata = {
  func_ref: string
  description: string
}

export async function getSchedulerTaskRegistry(): Promise<Record<string, SchedulerTaskMetadata>> {
  return http.get<Record<string, SchedulerTaskMetadata>>('/scheduler/task-registry')
}

export async function addSchedulerJob(payload: {
  id: string
  func: string
  trigger: string
  seconds?: number
  args?: any[]
  kwargs?: Record<string, any>
  replace_existing?: boolean
}): Promise<{ message: string }> {
  return http.post<{ message: string }>('/scheduler/jobs', payload)
}

export async function getSchedulerJob(jobId: string): Promise<SchedulerJob> {
  return http.get<SchedulerJob>(`/scheduler/jobs/${encodeURIComponent(jobId)}`)
}

export async function updateSchedulerJob(
  jobId: string,
  payload: {
    seconds?: number
    trigger?: string
  }
): Promise<SchedulerJob> {
  return http.patch<SchedulerJob>(`/scheduler/jobs/${encodeURIComponent(jobId)}`, payload)
}

export async function deleteSchedulerJob(jobId: string): Promise<{ message: string }> {
  return http.delete(`/scheduler/jobs/${encodeURIComponent(jobId)}`)
}

export async function runSchedulerJob(jobId: string): Promise<{ message: string }> {
  return http.post<{ message: string }>(`/scheduler/jobs/${encodeURIComponent(jobId)}/run`, {})
}

export async function pauseSchedulerJob(jobId: string): Promise<{ message: string }> {
  return http.post<{ message: string }>(`/scheduler/jobs/${encodeURIComponent(jobId)}/pause`, {})
}

export async function resumeSchedulerJob(jobId: string): Promise<{ message: string }> {
  return http.post<{ message: string }>(`/scheduler/jobs/${encodeURIComponent(jobId)}/resume`, {})
}

export async function renameSchedulerJob(jobId: string, newId: string): Promise<SchedulerJob> {
  return http.post<SchedulerJob>(`/scheduler/jobs/${encodeURIComponent(jobId)}/rename`, { new_id: newId })
}

export async function getSchedulerJobSettings(jobId: string): Promise<SchedulerSettings> {
  return http.get<SchedulerSettings>(`/scheduler/jobs/${encodeURIComponent(jobId)}/settings`)
}

export async function updateSchedulerJobSettings(
  jobId: string,
  settings: SchedulerSettings
): Promise<{ message: string }> {
  return http.post<{ message: string }>(`/scheduler/jobs/${encodeURIComponent(jobId)}/settings`, settings)
}

export async function discoverSchedulerTaskRegistry(): Promise<{ message: string; task_count?: number }> {
  return http.post<{ message: string; task_count?: number }>('/scheduler/task-registry/discover', {})
}

export async function syncSchedulerLibrary(): Promise<{ message: string }> {
  return http.post<{ message: string }>('/scheduler/sync-library', {})
}

export async function discoverSchedulerSettings(): Promise<{ message: string }> {
  // Backwards-compatible alias
  return syncSchedulerLibrary()
}

// ---------------------------
// Roles and Page Permissions (Admin JSON)
// ---------------------------

export type RoleSummary = { id: number; name: string; description?: string | null }

export async function listRoles(): Promise<{ roles: RoleSummary[] }> {
  const response = await http.get<{ data: RoleSummary[] }>(`/api/roles?page[size]=500`)
  return { roles: response.data }
}

export async function getPagePermissionsById(pageId: number): Promise<{ role_ids: number[]; role_names: string[] }> {
  return http.get<{ role_ids: number[]; role_names: string[] }>(`/gui/admin/pages/page/${pageId}/permissions`)
}

export async function setPagePermissionsById(
  pageId: number,
  roleIds: number[]
): Promise<{ status: string; role_ids: number[] }> {
  return http.post<{ status: string; role_ids: number[] }>(`/gui/admin/pages/page/${pageId}/permissions`, {
    role_ids: roleIds,
  })
}

// ---------------------------
// Printing API
// ---------------------------

export type Printer = {
  id: number
  code: string
  name: string
  kind: 'label' | 'document'
  is_active: boolean
}

export async function listPrinters(opts?: {
  active_only?: boolean
  kind?: Printer['kind']
}): Promise<{ printers: Printer[] }> {
  const params = new URLSearchParams({ 'page[size]': '500' })
  if (opts?.kind) params.set('filter[kind]', opts.kind)
  const printers: Printer[] = []
  const activeStates = opts?.active_only === false ? [true, false] : [true]
  for (const active of activeStates) {
    params.set('filter[active]', String(active))
    for (let page = 1; ; page += 1) {
      params.set('page[number]', String(page))
      const response = await http.get<{ data: Printer[]; meta: { page: { total_pages: number } } }>(
        `/api/printers?${params.toString()}`
      )
      printers.push(...response.data)
      if (page >= response.meta.page.total_pages) break
    }
  }
  printers.sort((a, b) => a.name.localeCompare(b.name))
  return { printers }
}

export async function findPrinterByCode(code: string): Promise<Printer | undefined> {
  const { printers } = await listPrinters({ active_only: true })
  return printers.find(p => p.code === code)
}

export type PrintJobRequest = {
  job_type: 'raw' | 'template'
  page_name?: string
  params?: Record<string, unknown>
  printer_id: number
  raw_content?: string
  raw_content_base64?: string
  content_type?: string
  copies?: number
  priority?: number
  metadata?: {
    page_name?: string
    parameters?: Record<string, unknown>
    media?: {
      width_mm?: number
      height_mm?: number
      dpmm?: number
      dpi?: number
      orientation?: 'portrait' | 'landscape'
    }
  }
}

export async function queuePrintJob(
  request: PrintJobRequest
): Promise<{ id: number; status: string; message: string }> {
  const response = await http.post<{ data: { id: number; status: string } }>('/api/print-jobs', request)
  return { ...response.data, message: 'Print job queued successfully' }
}
