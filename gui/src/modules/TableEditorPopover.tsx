import { promptDialog } from '../lib/dialogs'
import { DialogOverlay, DialogPanel } from '../components/core/DialogOverlay'
import BehaviorEditor from '../components/core/BehaviorEditor'
import type { ConditionalBehavior } from '../lib/pageConditions'
import { STATUS_SEVERITIES, StatusBadge, type StatusMapping, type StatusSeverity } from '../components/core/StatusBadge'
import React, { useEffect, useMemo, useState } from 'react'
import {
  X,
  Settings,
  GripVertical,
  Plus,
  Trash2,
  Link as LinkIcon,
  Filter as FilterIcon,
  Save,
  Copy,
  Loader2,
  ChevronUp,
  ChevronDown,
  ChevronRight,
  Database,
} from 'lucide-react'
import type { ButtonActionConfig, PageConfig } from '../lib/api'
import {
  listFoldersWithPages,
  getPageConfig,
  savePageConfig,
  previewTableSql,
  proposeReconciledColumns,
  type FolderSummary,
  listRoles,
  getPagePermissionsById,
  setPagePermissionsById,
} from '../lib/api'
import LinkMappingEditor, { type LinkConfigValue } from './LinkMappingEditor'
import { describeLinkPage } from '../lib/linkBuilder'
import PageDescriptionField from './editor/components/PageDescriptionField'
import SqlEditor from './editor/components/SqlEditor'
import SuccessDialogFields from './editor/components/SuccessDialogFields'
import TableRowSource from './editor/components/TableRowSource'
import ParametersHelper from './editor/components/ParametersHelper'
import ParametersTab from './editor/tabs/ParametersTab'
import PermissionsTab from './editor/tabs/PermissionsTab'
import VersionsTab from './editor/tabs/VersionsTab'
import { colourInputValue } from '../lib/buttonStyle'

type TableEditorPopoverProps = {
  initialConfig: PageConfig
  onClose: () => void
  onDeployed?: () => void
}

type ColumnConfig = {
  title: string
  visible: boolean
  sort_order?: number
  type?: string
  filter_type?: 'string' | 'number' | 'date'
  display_type?: 'text' | 'number' | 'percentage' | 'date' | 'datetime' | 'status'
  status_values?: StatusMapping
  decimal_places?: number
  show_progress_bar?: boolean
  date_style?: 'short' | 'medium' | 'long' | 'full'
  time_style?: 'short' | 'medium' | 'long'
  link?: any
}

type ButtonConfig = ConditionalBehavior & {
  title: string
  display_mode?: 'ALWAYS' | 'LINE_SELECTED' | 'LINE_UNSELECTED' | 'row' | 'toolbar' | 'inline'
  sort_order?: number
  colour?: string
  action?: ButtonActionConfig
  link?: any
}

function cls(...a: Array<string | false | null | undefined>) {
  return a.filter(Boolean).join(' ')
}

const FILTER_TYPE_OPTIONS: Array<{ value: '' | 'string' | 'number' | 'date'; label: string }> = [
  { value: '', label: 'Automatic' },
  { value: 'string', label: 'Text' },
  { value: 'number', label: 'Number' },
  { value: 'date', label: 'Date' },
]

const DISPLAY_TYPE_OPTIONS: Array<{ value: '' | NonNullable<ColumnConfig['display_type']>; label: string }> = [
  { value: '', label: 'Automatic' },
  { value: 'text', label: 'Text' },
  { value: 'status', label: 'Status badge' },
  { value: 'number', label: 'Number' },
  { value: 'percentage', label: 'Percentage' },
  { value: 'date', label: 'Date' },
  { value: 'datetime', label: 'Date & time' },
]

export default function TableEditorPopover({ initialConfig, onClose, onDeployed }: TableEditorPopoverProps) {
  const initialTab = 'general'
  const [activeTab, setActiveTab] = useState<
    'general' | 'parameters' | 'columns' | 'buttons' | 'sql' | 'permissions' | 'json' | 'versions'
  >(initialTab as any)
  const [working, setWorking] = useState<PageConfig>(() => JSON.parse(JSON.stringify(initialConfig)))
  const [pages, setPages] = useState<string[]>([])
  const [folders, setFolders] = useState<FolderSummary[]>([])
  const [loadingTargetParamsFor, setLoadingTargetParamsFor] = useState<string | null>(null)

  const [jsonText, setJsonText] = useState('')
  const [jsonError, setJsonError] = useState<string | null>(null)
  const [openColumnLinkKey, setOpenColumnLinkKey] = useState<string | null>(null)
  const [openColumnFilterKey, setOpenColumnFilterKey] = useState<string | null>(null)
  const [openColumnDisplayKey, setOpenColumnDisplayKey] = useState<string | null>(null)
  const [openButtonLinkKey, setOpenButtonLinkKey] = useState<string | null>(null)
  const [openButtonSetupKey, setOpenButtonSetupKey] = useState<string | null>(null)
  const [openButtonDetailsKeys, setOpenButtonDetailsKeys] = useState<Set<string>>(() => new Set())
  const [draggingColKey, setDraggingColKey] = useState<string | null>(null)
  const [dragOverColKey, setDragOverColKey] = useState<string | null>(null)
  const originalConfig = useMemo(() => JSON.parse(JSON.stringify(initialConfig.config || {})), [initialConfig])
  const [sqlPreview, setSqlPreview] = useState<{
    headers: string[]
    rows: any[][]
    types: string[]
    error?: string
  } | null>(null)
  const [sqlBusy, setSqlBusy] = useState(false)

  type ChangeEntry = { path: string; type: 'added' | 'removed' | 'changed'; before?: any; after?: any }
  const stringifyShort = (v: any) => {
    try {
      return JSON.stringify(v)
    } catch {
      return String(v)
    }
  }
  const buildDiff = (before: any, after: any, basePath = ''): ChangeEntry[] => {
    const changes: ChangeEntry[] = []
    const beforeKeys = before && typeof before === 'object' ? Object.keys(before) : []
    const afterKeys = after && typeof after === 'object' ? Object.keys(after) : []
    const allKeys = Array.from(new Set([...beforeKeys, ...afterKeys])).sort()
    for (const k of allKeys) {
      const path = basePath ? `${basePath}.${k}` : k
      const bv = before ? before[k] : undefined
      const av = after ? after[k] : undefined
      const bObj = bv && typeof bv === 'object'
      const aObj = av && typeof av === 'object'
      if (bv === undefined && av !== undefined) {
        changes.push({ path, type: 'added', after: av })
      } else if (bv !== undefined && av === undefined) {
        changes.push({ path, type: 'removed', before: bv })
      } else if (bObj || aObj) {
        changes.push(...buildDiff(bv, av, path))
      } else if (bv !== av) {
        changes.push({ path, type: 'changed', before: bv, after: av })
      }
    }
    return changes
  }
  const diffEntries = useMemo(() => buildDiff(originalConfig, working.config || {}), [originalConfig, working])

  // Helpers to access table section
  const tableCfg = useMemo(() => {
    const cfg: any = working.config || {}
    cfg.elements = cfg.elements || {}
    cfg.elements.table = cfg.elements.table || { columns: {} }
    cfg.elements.table.columns = cfg.elements.table.columns || {}
    cfg.elements.table.buttons = cfg.elements.table.buttons || {}
    return cfg.elements.table as {
      columns: Record<string, ColumnConfig>
      buttons: Record<string, ButtonConfig>
      sql?: string
      source?: { type: 'operation'; operation: string }
    }
  }, [working])

  const columnEntries = useMemo(() => {
    const entries = Object.entries(tableCfg.columns || {}) as Array<[string, ColumnConfig]>
    return entries.sort((a, b) => (a[1].sort_order ?? 999) - (b[1].sort_order ?? 999))
  }, [tableCfg])

  const buttonEntries = useMemo(() => {
    const entries = Object.entries(tableCfg.buttons || {}) as Array<[string, ButtonConfig]>
    return entries.sort((a, b) => (a[1].sort_order ?? 0) - (b[1].sort_order ?? 0))
  }, [tableCfg])

  const setWorkingConfig = (updater: (current: PageConfig) => PageConfig) => {
    setWorking(prev => updater(JSON.parse(JSON.stringify(prev))))
  }

  const moveColumn = (key: string, direction: -1 | 1) => {
    const ordered = columnEntries
    const index = ordered.findIndex(([k]) => k === key)
    if (index < 0) return
    const swapWith = index + direction
    if (swapWith < 0 || swapWith >= ordered.length) return
    const a = ordered[index]
    const b = ordered[swapWith]
    const newOrder = ordered.slice()
    newOrder[index] = b
    newOrder[swapWith] = a
    setWorkingConfig(current => {
      const cols = (current.config as any).elements.table.columns
      newOrder.forEach(([k, v], i) => {
        cols[k] = { ...cols[k], sort_order: i + 1 }
      })
      return current
    })
  }

  const reorderColumns = (fromKey: string, toKey: string) => {
    if (fromKey === toKey) return
    const ordered = columnEntries.map(([k]) => k)
    const fromIndex = ordered.indexOf(fromKey)
    const toIndex = ordered.indexOf(toKey)
    if (fromIndex === -1 || toIndex === -1) return
    const newOrder = ordered.slice()
    const [moved] = newOrder.splice(fromIndex, 1)
    newOrder.splice(toIndex, 0, moved)
    setWorkingConfig(current => {
      const cols = (current.config as any).elements.table.columns
      newOrder.forEach((k, i) => {
        cols[k] = { ...cols[k], sort_order: i + 1 }
      })
      return current
    })
  }

  const addButton = () => {
    const key = `btn_${Date.now()}`
    setWorkingConfig(current => {
      const table = (current.config as any).elements.table
      table.buttons[key] = {
        title: 'New Button',
        display_mode: 'ALWAYS',
        sort_order: Object.keys(table.buttons).length + 1,
      }
      return current
    })
  }

  const deleteButton = (key: string) => {
    setWorkingConfig(current => {
      const table = (current.config as any).elements.table
      delete table.buttons[key]
      return current
    })
  }

  const resetButtonColour = (key: string) => {
    setWorkingConfig(current => {
      delete (current.config as any).elements.table.buttons[key].colour
      return current
    })
  }

  const copyJson = async () => {
    try {
      await navigator.clipboard.writeText(JSON.stringify(working.config, null, 2))
    } catch {}
  }

  // Load all pages (not only those on menu) for link targets
  useEffect(() => {
    ;(async () => {
      try {
        const res = await listFoldersWithPages()
        setFolders(res.folders)
        const list: string[] = []
        res.folders.forEach(folder => folder.pages.forEach(p => list.push(p.name)))
        setPages(list.sort())
      } catch {}
    })()
  }, [])

  const urlParamKeys = useMemo(() => Object.keys((working.config as any)?.parameters || {}), [working])
  const handleUpdateParameter = (paramName: string, updates: any) => {
    setWorkingConfig(cur => {
      ;(cur.config as any).parameters = (cur.config as any).parameters || {}
      ;(cur.config as any).parameters[paramName] = { ...((cur.config as any).parameters[paramName] || {}), ...updates }
      return cur
    })
  }

  const handleAddParameter = (name: string, initial?: any) => {
    setWorkingConfig(cur => {
      ;(cur.config as any).parameters = (cur.config as any).parameters || {}
      if (!(cur.config as any).parameters[name]) {
        ;(cur.config as any).parameters[name] = { type: 'string', ...(initial || {}) }
      }
      return cur
    })
  }

  const handleDeleteParameter = (name: string) => {
    setWorkingConfig(cur => {
      if ((cur.config as any).parameters && (cur.config as any).parameters[name] !== undefined) {
        delete (cur.config as any).parameters[name]
      }
      return cur
    })
  }

  const ensureColumnLink = (key: string) => {
    setWorkingConfig(current => {
      const col = (current.config as any).elements.table.columns[key] || {}
      if (!col.link) col.link = { link_page: '', parameters: {} }
      else if (typeof col.link === 'string') col.link = { link_page: col.link, parameters: {} }
      else if (!col.link.parameters) col.link.parameters = {}
      ;(current.config as any).elements.table.columns[key] = col
      return current
    })
  }

  const ensureButtonLink = (key: string) => {
    setWorkingConfig(current => {
      const btn = (current.config as any).elements.table.buttons[key] || {}
      if (!btn.link) btn.link = { link_page: '', parameters: {} }
      else if (typeof btn.link === 'string') btn.link = { link_page: btn.link, parameters: {} }
      else if (!btn.link.parameters) btn.link.parameters = {}
      ;(current.config as any).elements.table.buttons[key] = btn
      return current
    })
  }

  const updateButtonLinkOpenMode = (key: string, openMode: 'direct' | 'modal' | 'side') => {
    setWorkingConfig(current => {
      const btn = (current.config as any).elements.table.buttons[key] || {}
      if (!btn.link) btn.link = { link_page: '', parameters: {}, open_mode: openMode }
      else if (typeof btn.link === 'string') btn.link = { link_page: btn.link, parameters: {}, open_mode: openMode }
      else btn.link = { ...btn.link, parameters: btn.link.parameters || {}, open_mode: openMode }
      ;(current.config as any).elements.table.buttons[key] = btn
      return current
    })
  }

  const openButtonDetails = (key: string) => {
    setOpenButtonDetailsKeys(prev => {
      const next = new Set(prev)
      next.add(key)
      return next
    })
  }

  const toggleButtonDetails = (key: string) => {
    setOpenButtonDetailsKeys(prev => {
      const next = new Set(prev)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  }

  const startButtonSqlAction = (key: string) => {
    updateButtonAction(key, {})
    openButtonDetails(key)
    setOpenButtonSetupKey(null)
  }

  const startButtonDirectLink = (key: string) => {
    ensureButtonLink(key)
    setOpenButtonLinkKey(key)
    setOpenButtonSetupKey(null)
  }

  const loadTargetParams = async (targetPage: string, storePath: { kind: 'column' | 'button'; key: string }) => {
    try {
      setLoadingTargetParamsFor(`${storePath.kind}:${storePath.key}`)
      const cfg = await getPageConfig(targetPage)
      const targetParams = Object.keys((cfg.config as any)?.parameters || {})
      setWorkingConfig(current => {
        const base = current.config as any
        const target =
          storePath.kind === 'column'
            ? base.elements.table.columns[storePath.key]
            : base.elements.table.buttons[storePath.key]

        const link = target.link
        const existingParams = link.parameters || {}
        const newParams: Record<string, any> = {}

        // Only keep parameters that exist on the target page
        targetParams.forEach(p => {
          newParams[p] = existingParams[p] || { type: 'literal', value: '' }
        })

        link.parameters = newParams
        return current
      })
    } finally {
      setLoadingTargetParamsFor(null)
    }
  }

  const getEffectiveButtonAction = (button: ButtonConfig & Record<string, any>): ButtonActionConfig | null => {
    if (button.action && typeof button.action === 'object') {
      return {
        type: button.action.type || 'sql',
        ...button.action,
      }
    }
    return null
  }

  const updateButtonAction = (key: string, updates: Partial<ButtonActionConfig>) => {
    setWorkingConfig(current => {
      const button = (current.config as any).elements.table.buttons[key] || {}
      const existing = getEffectiveButtonAction(button) || { type: 'sql', sql: '', selection: 'single' }
      button.action = {
        ...existing,
        ...updates,
        type: existing.type || 'sql',
      }
      ;(current.config as any).elements.table.buttons[key] = button
      return current
    })
  }

  const updateButtonSuccess = (key: string, updates: Record<string, any>) => {
    setWorkingConfig(current => {
      const button = (((current.config as any).elements?.table?.buttons || {})[key] || {}) as ButtonConfig &
        Record<string, any>
      const existing = getEffectiveButtonAction(button) || { type: 'sql', sql: '', selection: 'single' }
      button.action = {
        ...existing,
        on_success: {
          ...(existing.on_success || {}),
          ...updates,
        },
        type: existing.type || 'sql',
      }
      ;(current.config as any).elements.table.buttons[key] = button
      return current
    })
  }

  useEffect(() => {
    if (activeTab === 'json') {
      setJsonText(JSON.stringify(working.config, null, 2))
      setJsonError(null)
    }
  }, [activeTab, working])

  return (
    <DialogOverlay label="Configure Page" onClose={onClose} placement="bottom">
      <DialogPanel className="relative w-full md:w-[1200px] max-h-[94vh] bg-white rounded-t-2xl md:rounded-2xl shadow-xl grid grid-rows-[52px_1fr_48px]">
        <div className="h-[52px] border-b flex items-center px-4 gap-2">
          <Settings className="h-4 w-4 text-slate-600" />
          <div className="font-semibold text-slate-800">Configure Page: {working.page.alias}</div>
          <div className="ml-auto flex items-center gap-2">
            <button className="text-slate-500 hover:text-slate-700" onClick={onClose}>
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        <div className="grid grid-cols-[220px_1fr] min-h-0">
          <aside className="border-r p-2 space-y-1 bg-slate-50">
            {(() => {
              const tabs: Array<{ key: any; label: string }> = [
                { key: 'general', label: 'General' },
                { key: 'parameters', label: 'Parameters' },
              ]
              if (working.page.type === 'Table') {
                // Desired order: General -> Parameters -> SQL -> Columns -> Buttons -> JSON -> Version Control
                tabs.push(
                  { key: 'sql', label: 'SQL' },
                  { key: 'columns', label: 'Columns' },
                  { key: 'buttons', label: 'Buttons' }
                )
              }
              tabs.push({ key: 'permissions', label: 'Permissions' })
              tabs.push({ key: 'json', label: 'JSON' })
              tabs.push({ key: 'versions', label: 'Version Control' })
              return tabs
            })().map(t => (
              <button
                key={t.key}
                className={cls(
                  'w-full text-left px-3 py-2 rounded text-sm',
                  activeTab === t.key ? 'bg-indigo-600 text-white' : 'hover:bg-white text-slate-700'
                )}
                onClick={() => setActiveTab(t.key as any)}
              >
                {t.label}
              </button>
            ))}
          </aside>
          <section className="p-4 overflow-auto">
            {activeTab === 'general' && (
              <div className="space-y-4">
                <div>
                  <label className="block text-sm text-slate-600 mb-1">Page Title</label>
                  <input
                    className="border rounded px-3 py-2 w-full"
                    value={working.config?.header?.title || ''}
                    onChange={e =>
                      setWorkingConfig(cur => {
                        ;(cur.config as any).header = (cur.config as any).header || {}
                        ;(cur.config as any).header.title = e.target.value
                        return cur
                      })
                    }
                  />
                </div>
                <PageDescriptionField
                  value={working.config?.header?.header_text || ''}
                  onChange={value =>
                    setWorkingConfig(cur => {
                      cur.config.header = cur.config.header || {}
                      cur.config.header.header_text = value
                      return cur
                    })
                  }
                />
                <div className="grid grid-cols-1 md:grid-cols-3 gap-2 items-center">
                  <div className="text-[11px] text-slate-500">Modal Min Width (px)</div>
                  <input
                    className="border rounded px-2 py-1 w-full md:col-span-2"
                    type="number"
                    min={320}
                    placeholder="e.g. 600"
                    value={Number((working.config as any)?.ui?.modal_min_width || '') || ''}
                    onChange={e => {
                      const v = e.target.value
                      setWorkingConfig(cur => {
                        ;(cur.config as any).ui = (cur.config as any).ui || {}
                        ;(cur.config as any).ui.modal_min_width = v ? Number(v) : undefined
                        return cur
                      })
                    }}
                  />
                </div>
                {working.page.type === 'Table' && (
                  <div className="grid grid-cols-1 md:grid-cols-3 gap-2 items-center">
                    <label htmlFor="table_refresh_seconds" className="text-[11px] text-slate-500">
                      Auto-refresh (seconds, 5 or more; blank for off)
                    </label>
                    <input
                      id="table_refresh_seconds"
                      className="border rounded px-2 py-1 w-full md:col-span-2"
                      type="number"
                      min={5}
                      max={86400}
                      placeholder="Off"
                      value={Number((working.config as any)?.elements?.table?.refresh || '') || ''}
                      onChange={e => {
                        const v = e.target.value
                        setWorkingConfig(cur => {
                          const table = (cur.config as any).elements?.table
                          if (!table) return cur
                          if (v) table.refresh = Math.round(Number(v))
                          else delete table.refresh
                          return cur
                        })
                      }}
                    />
                  </div>
                )}
                {working.page.type === 'Table' && (
                  <fieldset className="grid grid-cols-1 md:grid-cols-3 gap-2 items-start">
                    <legend className="sr-only">Search box</legend>
                    <div className="text-[11px] text-slate-500">Search box matches (any of)</div>
                    <div className="md:col-span-2 flex flex-wrap gap-x-4 gap-y-1">
                      {Object.keys((working.config as any)?.elements?.table?.columns || {}).map(column => {
                        const selected: string[] = (working.config as any)?.elements?.table?.search_columns || []
                        return (
                          <label key={column} className="flex items-center gap-1 text-sm text-slate-700">
                            <input
                              type="checkbox"
                              checked={selected.includes(column)}
                              onChange={e =>
                                setWorkingConfig(cur => {
                                  const table = (cur.config as any).elements?.table
                                  if (!table) return cur
                                  const current: string[] = table.search_columns || []
                                  const next = e.target.checked
                                    ? [...current, column]
                                    : current.filter(name => name !== column)
                                  if (next.length) table.search_columns = next
                                  else delete table.search_columns
                                  return cur
                                })
                              }
                            />
                            {column}
                          </label>
                        )
                      })}
                    </div>
                  </fieldset>
                )}
                <div className="text-xs text-slate-600">
                  <span className="text-slate-500">Page type:</span>{' '}
                  <span className="font-medium">{working.page.type}</span>
                </div>
              </div>
            )}

            {activeTab === 'parameters' && (
              <ParametersTab
                parameters={(working.config as any)?.parameters || {}}
                onChangeParam={handleUpdateParameter}
                onAddParam={handleAddParameter}
                onDeleteParam={handleDeleteParameter}
              />
            )}

            {activeTab === 'columns' && working.page.type === 'Table' && (
              <div className="space-y-3">
                {columnEntries.length === 0 && <div className="text-sm text-slate-500">No columns defined.</div>}
                {columnEntries.map(([key, col]) => {
                  const rawLink: any = (working.config as any).elements.table.columns[key]?.link
                  const linkPage = typeof rawLink === 'string' ? rawLink : describeLinkPage(rawLink?.link_page)
                  const isLinked = !!linkPage
                  const filterTypeValue = col.filter_type || ''
                  const filterTypeLabel =
                    FILTER_TYPE_OPTIONS.find(option => option.value === filterTypeValue)?.label || 'Automatic'
                  const hasFilterOverride = !!col.filter_type
                  const displayTypeValue = col.display_type || ''
                  const displayTypeLabel =
                    DISPLAY_TYPE_OPTIONS.find(option => option.value === displayTypeValue)?.label || 'Automatic'
                  const hasDisplayOverride = !!col.display_type
                  const linkBtnClass = isLinked
                    ? 'text-xs rounded px-2 py-1 flex items-center gap-1 bg-indigo-600 text-white border border-indigo-600 hover:bg-indigo-700'
                    : 'text-xs border rounded px-2 py-1 flex items-center gap-1 text-slate-700 hover:bg-slate-50'
                  const filterBtnClass = hasFilterOverride
                    ? 'text-xs rounded px-2 py-1 flex items-center gap-1 bg-slate-900 text-white border border-slate-900 hover:bg-slate-800'
                    : 'text-xs border rounded px-2 py-1 flex items-center gap-1 text-slate-700 hover:bg-slate-50'
                  const displayBtnClass = hasDisplayOverride
                    ? 'text-xs rounded px-2 py-1 flex items-center gap-1 bg-indigo-600 text-white border border-indigo-600 hover:bg-indigo-700'
                    : 'text-xs border rounded px-2 py-1 flex items-center gap-1 text-slate-700 hover:bg-slate-50'
                  return (
                    <div
                      key={key}
                      className={`border rounded-xl p-3 bg-white grid grid-cols-[16px_minmax(0,1fr)_auto] items-center gap-3 ${dragOverColKey === key ? 'ring-2 ring-indigo-300' : ''}`}
                      draggable
                      onDragStart={() => setDraggingColKey(key)}
                      onDragOver={e => {
                        e.preventDefault()
                        setDragOverColKey(key)
                      }}
                      onDrop={() => {
                        if (draggingColKey) reorderColumns(draggingColKey, key)
                        setDraggingColKey(null)
                        setDragOverColKey(null)
                      }}
                      onDragEnd={() => {
                        setDraggingColKey(null)
                        setDragOverColKey(null)
                      }}
                      aria-grabbed={draggingColKey === key}
                    >
                      <div className="pt-1 text-slate-400">
                        <GripVertical className="h-4 w-4" />
                      </div>
                      <div className="min-w-0">
                        <div className="text-sm font-mono text-slate-900">{key}</div>
                        <input
                          className="mt-2 w-full max-w-full rounded border px-2.5 py-1.5 text-sm md:max-w-[320px]"
                          value={col.title || ''}
                          placeholder="Column title"
                          onChange={e =>
                            setWorkingConfig(cur => {
                              ;(cur.config as any).elements.table.columns[key].title = e.target.value
                              return cur
                            })
                          }
                        />
                      </div>
                      <div className="relative flex flex-wrap items-center justify-end gap-2">
                        <div className="flex items-center gap-2">
                          <input
                            id={`vis_${key}`}
                            type="checkbox"
                            className="h-4 w-4"
                            checked={col.visible !== false}
                            onChange={e =>
                              setWorkingConfig(cur => {
                                ;(cur.config as any).elements.table.columns[key].visible = e.target.checked
                                return cur
                              })
                            }
                          />
                          <label htmlFor={`vis_${key}`} className="text-sm text-slate-700">
                            Visible
                          </label>
                        </div>
                        <div className="relative">
                          <button
                            className={displayBtnClass}
                            onClick={() => setOpenColumnDisplayKey(current => (current === key ? null : key))}
                            title={`Display type: ${displayTypeLabel}`}
                          >
                            <Settings className="h-3.5 w-3.5" />
                            <span>{displayTypeLabel}</span>
                          </button>
                          {openColumnDisplayKey === key && (
                            <div className="absolute right-0 top-full z-20 mt-2 w-64 max-h-96 overflow-y-auto space-y-3 rounded-lg border bg-white p-3 text-slate-700 shadow-lg">
                              <div>
                                <div className="mb-1 text-[11px] font-medium text-slate-600">Display type</div>
                                <select
                                  className="w-full rounded border px-2 py-1 text-sm"
                                  value={displayTypeValue}
                                  onChange={e => {
                                    const nextValue = e.target.value as ColumnConfig['display_type'] | ''
                                    setWorkingConfig(cur => {
                                      const column = (cur.config as any).elements.table.columns[key]
                                      if (nextValue) {
                                        column.display_type = nextValue
                                      } else {
                                        delete column.display_type
                                        delete column.decimal_places
                                        delete column.show_progress_bar
                                        delete column.date_style
                                        delete column.time_style
                                      }
                                      if (nextValue !== 'status') delete column.status_values
                                      if (nextValue !== 'percentage') delete column.show_progress_bar
                                      if (nextValue !== 'number' && nextValue !== 'percentage') {
                                        delete column.decimal_places
                                      }
                                      if (nextValue !== 'date' && nextValue !== 'datetime') {
                                        delete column.date_style
                                        delete column.time_style
                                      }
                                      if (nextValue === 'date') delete column.time_style
                                      return cur
                                    })
                                  }}
                                >
                                  {DISPLAY_TYPE_OPTIONS.map(option => (
                                    <option key={option.value || 'auto'} value={option.value}>
                                      {option.label}
                                    </option>
                                  ))}
                                </select>
                              </div>

                              {displayTypeValue === 'status' && (
                                <div className="space-y-2">
                                  <p className="text-xs text-slate-500">
                                    Match exact data values. Unmapped values stay neutral.
                                  </p>
                                  {Object.entries(col.status_values || {}).map(([raw, entry]) => (
                                    <div key={raw} className="space-y-1 rounded border p-2">
                                      <div className="flex items-center justify-between gap-2">
                                        <span className="break-all text-xs font-mono">{raw}</span>
                                        <button
                                          type="button"
                                          aria-label={`Remove status ${raw}`}
                                          onClick={() =>
                                            setWorkingConfig(cur => {
                                              delete (cur.config as any).elements.table.columns[key].status_values[raw]
                                              return cur
                                            })
                                          }
                                        >
                                          Remove
                                        </button>
                                      </div>
                                      <input
                                        aria-label={`Label for ${raw}`}
                                        className="w-full rounded border px-2 py-1 text-sm"
                                        value={entry.label}
                                        onChange={e =>
                                          setWorkingConfig(cur => {
                                            ;(cur.config as any).elements.table.columns[key].status_values[raw].label =
                                              e.target.value
                                            return cur
                                          })
                                        }
                                      />
                                      <select
                                        aria-label={`Severity for ${raw}`}
                                        className="w-full rounded border px-2 py-1 text-sm"
                                        value={entry.severity}
                                        onChange={e =>
                                          setWorkingConfig(cur => {
                                            ;(cur.config as any).elements.table.columns[key].status_values[
                                              raw
                                            ].severity = e.target.value as StatusSeverity
                                            return cur
                                          })
                                        }
                                      >
                                        {STATUS_SEVERITIES.map(severity => (
                                          <option key={severity} value={severity}>
                                            {severity}
                                          </option>
                                        ))}
                                      </select>
                                      <label className="flex items-center gap-2 text-sm">
                                        <input
                                          type="checkbox"
                                          checked={entry.icon_only === true}
                                          onChange={e =>
                                            setWorkingConfig(cur => {
                                              const value = (cur.config as any).elements.table.columns[key]
                                                .status_values[raw]
                                              if (e.target.checked) value.icon_only = true
                                              else delete value.icon_only
                                              return cur
                                            })
                                          }
                                        />
                                        Icon only (keep accessible label)
                                      </label>
                                      <StatusBadge value={raw} mapping={col.status_values} />
                                    </div>
                                  ))}
                                  <button
                                    type="button"
                                    className="text-xs text-indigo-600"
                                    onClick={async () => {
                                      const raw = await promptDialog(
                                        'Exact status value from the data (for example ON_HOLD)'
                                      )
                                      if (raw === null || !raw.trim()) return
                                      setWorkingConfig(cur => {
                                        const column = (cur.config as any).elements.table.columns[key]
                                        if (Object.prototype.hasOwnProperty.call(column.status_values || {}, raw))
                                          return cur
                                        column.status_values = {
                                          ...column.status_values,
                                          [raw]: { label: raw, severity: 'neutral' },
                                        }
                                        return cur
                                      })
                                    }}
                                  >
                                    Add status value
                                  </button>
                                </div>
                              )}

                              {(displayTypeValue === 'number' || displayTypeValue === 'percentage') && (
                                <div>
                                  <div className="mb-1 text-[11px] font-medium text-slate-600">Decimal places</div>
                                  <select
                                    className="w-full rounded border px-2 py-1 text-sm"
                                    value={col.decimal_places ?? ''}
                                    onChange={e =>
                                      setWorkingConfig(cur => {
                                        const column = (cur.config as any).elements.table.columns[key]
                                        if (e.target.value === '') delete column.decimal_places
                                        else column.decimal_places = Number(e.target.value)
                                        return cur
                                      })
                                    }
                                  >
                                    <option value="">Automatic (up to 2)</option>
                                    {[0, 1, 2, 3, 4].map(value => (
                                      <option key={value} value={value}>
                                        {value}
                                      </option>
                                    ))}
                                  </select>
                                </div>
                              )}

                              {displayTypeValue === 'percentage' && (
                                <label className="flex items-center gap-2 text-sm">
                                  <input
                                    type="checkbox"
                                    className="h-4 w-4"
                                    checked={col.show_progress_bar !== false}
                                    onChange={e =>
                                      setWorkingConfig(cur => {
                                        ;(cur.config as any).elements.table.columns[key].show_progress_bar =
                                          e.target.checked
                                        return cur
                                      })
                                    }
                                  />
                                  Show progress bar
                                </label>
                              )}

                              {(displayTypeValue === 'date' || displayTypeValue === 'datetime') && (
                                <div>
                                  <div className="mb-1 text-[11px] font-medium text-slate-600">Date format</div>
                                  <select
                                    className="w-full rounded border px-2 py-1 text-sm"
                                    value={col.date_style || 'medium'}
                                    onChange={e =>
                                      setWorkingConfig(cur => {
                                        ;(cur.config as any).elements.table.columns[key].date_style = e.target.value
                                        return cur
                                      })
                                    }
                                  >
                                    <option value="short">Short</option>
                                    <option value="medium">Medium</option>
                                    <option value="long">Long</option>
                                    <option value="full">Full</option>
                                  </select>
                                </div>
                              )}

                              {displayTypeValue === 'datetime' && (
                                <div>
                                  <div className="mb-1 text-[11px] font-medium text-slate-600">Time format</div>
                                  <select
                                    className="w-full rounded border px-2 py-1 text-sm"
                                    value={col.time_style || 'short'}
                                    onChange={e =>
                                      setWorkingConfig(cur => {
                                        ;(cur.config as any).elements.table.columns[key].time_style = e.target.value
                                        return cur
                                      })
                                    }
                                  >
                                    <option value="short">Hours & minutes</option>
                                    <option value="medium">Include seconds</option>
                                    <option value="long">Include time zone</option>
                                  </select>
                                </div>
                              )}

                              <div className="text-[11px] text-slate-500">
                                SQL type: <span className="font-mono">{col.type || 'unknown'}</span>
                              </div>
                            </div>
                          )}
                        </div>
                        <div className="relative">
                          <button
                            className={filterBtnClass}
                            onClick={() => setOpenColumnFilterKey(current => (current === key ? null : key))}
                            title={`Filter type: ${filterTypeLabel}`}
                          >
                            <FilterIcon className="h-3.5 w-3.5" />
                            <span>{filterTypeLabel}</span>
                          </button>
                          {openColumnFilterKey === key && (
                            <div className="absolute right-0 top-full z-10 mt-2 w-52 rounded-lg border bg-white p-2 shadow-lg">
                              <div className="mb-1 text-[11px] font-medium text-slate-600">Filter type</div>
                              <select
                                className="w-full rounded border px-2 py-1 text-sm"
                                value={filterTypeValue}
                                onChange={e => {
                                  const nextValue = e.target.value as ColumnConfig['filter_type'] | ''
                                  setWorkingConfig(cur => {
                                    if (nextValue) {
                                      ;(cur.config as any).elements.table.columns[key].filter_type = nextValue
                                    } else {
                                      delete (cur.config as any).elements.table.columns[key].filter_type
                                    }
                                    return cur
                                  })
                                  setOpenColumnFilterKey(null)
                                }}
                              >
                                {FILTER_TYPE_OPTIONS.map(option => (
                                  <option key={option.value || 'auto'} value={option.value}>
                                    {option.label}
                                  </option>
                                ))}
                              </select>
                              <div className="mt-2 text-[11px] text-slate-500">
                                SQL type: <span className="font-mono">{col.type || 'unknown'}</span>
                              </div>
                            </div>
                          )}
                        </div>
                        <button
                          className={linkBtnClass}
                          onClick={() => {
                            ensureColumnLink(key)
                            setOpenColumnLinkKey(key)
                          }}
                          title={isLinked ? `Linked to ${linkPage}` : 'Configure link'}
                        >
                          <LinkIcon className="h-3.5 w-3.5" />
                          <span>{isLinked ? linkPage : 'Link'}</span>
                        </button>
                        <button
                          className="p-1 text-slate-600 hover:text-indigo-700 border rounded"
                          aria-label="Move up"
                          onClick={() => moveColumn(key, -1)}
                        >
                          <ChevronUp className="h-4 w-4" />
                        </button>
                        <button
                          className="p-1 text-slate-600 hover:text-indigo-700 border rounded"
                          aria-label="Move down"
                          onClick={() => moveColumn(key, 1)}
                        >
                          <ChevronDown className="h-4 w-4" />
                        </button>
                      </div>
                    </div>
                  )
                })}
              </div>
            )}

            {activeTab === 'buttons' && working.page.type === 'Table' && (
              <div className="space-y-3">
                <div className="flex justify-between items-center">
                  <div className="text-sm text-slate-700">Buttons displayed for this table</div>
                  <button
                    className="flex items-center gap-1 text-sm text-white bg-indigo-600 hover:bg-indigo-700 px-3 py-1.5 rounded"
                    onClick={addButton}
                  >
                    <Plus className="h-4 w-4" /> Add Button
                  </button>
                </div>
                {buttonEntries.length === 0 && <div className="text-sm text-slate-500">No buttons yet.</div>}
                {buttonEntries.map(([key, btn]) => {
                  const effectiveAction = getEffectiveButtonAction(btn as any)
                  const rawLink: any = (working.config as any).elements.table.buttons[key]?.link
                  const linkPage = typeof rawLink === 'string' ? rawLink : describeLinkPage(rawLink?.link_page)
                  const hasLinkDraft = typeof rawLink === 'string' ? rawLink.trim().length > 0 : !!rawLink
                  const linkOpenMode = typeof rawLink === 'object' && rawLink ? rawLink.open_mode || 'direct' : 'direct'
                  const isLinked = !!linkPage
                  const hasSqlAction = !!effectiveAction
                  const actionNavigate = effectiveAction?.on_success?.navigate
                  const successRefresh = effectiveAction?.on_success?.refresh || 'none'
                  const detailsOpen = openButtonDetailsKeys.has(key)
                  const currentMode = (() => {
                    const m = String(btn.display_mode || 'ALWAYS').toUpperCase()
                    if (m === 'ALWAYS' || m === 'LINE_SELECTED' || m === 'LINE_UNSELECTED') return m
                    if (m === 'TOOLBAR' || m === 'INLINE') return 'ALWAYS'
                    if (m === 'ROW') return 'LINE_SELECTED'
                    return 'ALWAYS'
                  })()

                  return (
                    <div key={key} className="border rounded-xl p-3 bg-white space-y-3">
                      <div className="overflow-x-auto pb-1">
                        <div className="flex min-w-max flex-nowrap items-center gap-3" data-table-button-row>
                          <div className="shrink-0 text-slate-400">
                            <GripVertical className="h-4 w-4" />
                          </div>
                          <input
                            className="w-72 shrink-0 border rounded px-2 py-1 text-sm"
                            value={btn.title || ''}
                            onChange={e =>
                              setWorkingConfig(cur => {
                                ;(cur.config as any).elements.table.buttons[key].title = e.target.value
                                return cur
                              })
                            }
                          />
                          <select
                            className="w-64 shrink-0 border rounded px-2 py-1 text-sm"
                            value={currentMode}
                            onChange={e =>
                              setWorkingConfig(cur => {
                                ;(cur.config as any).elements.table.buttons[key].display_mode = e.target.value
                                return cur
                              })
                            }
                          >
                            <option value="ALWAYS">Always visible</option>
                            <option value="LINE_SELECTED">Only when a row is selected</option>
                            <option value="LINE_UNSELECTED">Only when no row is selected</option>
                          </select>
                          <div className="flex shrink-0 items-center gap-1.5">
                            <label
                              className="text-[11px] text-slate-500 whitespace-nowrap"
                              htmlFor={`button-colour-${key}`}
                            >
                              Colour
                            </label>
                            <input
                              id={`button-colour-${key}`}
                              type="color"
                              className="h-8 w-10 cursor-pointer rounded border border-slate-300 bg-white p-0.5"
                              value={colourInputValue(btn.colour)}
                              onChange={e =>
                                setWorkingConfig(cur => {
                                  ;(cur.config as any).elements.table.buttons[key].colour = e.target.value
                                  return cur
                                })
                              }
                              aria-label={`${btn.title || key} button colour`}
                            />
                            {btn.colour && (
                              <button
                                type="button"
                                className="text-xs text-slate-500 hover:text-indigo-700"
                                onClick={() => resetButtonColour(key)}
                                title="Use the default button colour"
                              >
                                Default
                              </button>
                            )}
                          </div>
                          <button
                            className={
                              hasSqlAction
                                ? 'shrink-0 whitespace-nowrap text-xs rounded px-2 py-1 flex items-center gap-1 bg-slate-800 text-white border border-slate-800 hover:bg-slate-700'
                                : isLinked
                                  ? 'shrink-0 whitespace-nowrap text-xs rounded px-2 py-1 flex items-center gap-1 bg-indigo-600 text-white border border-indigo-600 hover:bg-indigo-700'
                                  : 'shrink-0 whitespace-nowrap text-xs border rounded px-2 py-1 flex items-center gap-1'
                            }
                            onClick={() => {
                              if (hasSqlAction) {
                                openButtonDetails(key)
                                return
                              }
                              if (hasLinkDraft) {
                                ensureButtonLink(key)
                                setOpenButtonLinkKey(key)
                                return
                              }
                              setOpenButtonSetupKey(key)
                            }}
                            title={
                              hasSqlAction
                                ? 'Configure SQL action'
                                : isLinked
                                  ? `Linked to ${linkPage}`
                                  : 'Choose button action'
                            }
                          >
                            {hasSqlAction ? <Database className="h-3.5 w-3.5" /> : <LinkIcon className="h-3.5 w-3.5" />}
                            <span>{hasSqlAction ? 'SQL Action' : isLinked ? linkPage : 'Configure'}</span>
                          </button>
                          {!hasSqlAction && hasLinkDraft && (
                            <div className="flex w-[260px] shrink-0 items-center gap-1">
                              <label className="text-[11px] text-slate-500 whitespace-nowrap">Open Mode</label>
                              <select
                                className="border rounded px-2 py-1 text-sm min-w-0 flex-1"
                                value={linkOpenMode}
                                onChange={e => updateButtonLinkOpenMode(key, e.target.value as any)}
                              >
                                <option value="direct">Open directly</option>
                                <option value="modal">Open in popover</option>
                                <option value="side">Open in side panel</option>
                              </select>
                            </div>
                          )}
                          <button
                            className="shrink-0 text-red-600 hover:text-red-700"
                            onClick={() => deleteButton(key)}
                            title="Delete button"
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        </div>
                      </div>

                      <BehaviorEditor
                        value={btn}
                        references={[
                          ...Object.keys(tableCfg.columns || {}).map(field => ({
                            source: 'row' as const,
                            field,
                            label: `Selected row: ${field}`,
                          })),
                          ...Object.keys((working.config as any).parameters || {}).map(field => ({
                            source: 'params' as const,
                            field,
                            label: `Parameter: ${field}`,
                          })),
                          { source: 'selection', field: 'count', label: 'Selection count' },
                        ]}
                        onChange={updates =>
                          setWorkingConfig(cur => {
                            const button = (cur.config as any).elements.table.buttons[key]
                            Object.entries(updates).forEach(([property, value]) => {
                              if (value === undefined) delete button[property]
                              else button[property] = value
                            })
                            return cur
                          })
                        }
                      />

                      {hasSqlAction && (
                        <button
                          type="button"
                          className="flex w-full items-center justify-between rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-left text-sm text-slate-700 hover:bg-slate-100"
                          onClick={() => toggleButtonDetails(key)}
                        >
                          <span className="font-medium">Action details</span>
                          {detailsOpen ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
                        </button>
                      )}

                      {detailsOpen && (
                        <>
                          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                            <div>
                              <label className="block text-[11px] text-slate-500 mb-1">Selection</label>
                              <select
                                className="border rounded px-2 py-1 w-full text-sm"
                                value={effectiveAction?.selection || 'single'}
                                onChange={e => updateButtonAction(key, { selection: e.target.value as any })}
                              >
                                <option value="single">Single row</option>
                                <option value="multiple">Multiple rows</option>
                                <option value="none">No selection</option>
                              </select>
                            </div>
                            <div>
                              <label className="block text-[11px] text-slate-500 mb-1">Confirm Message</label>
                              <input
                                className="border rounded px-2 py-1 text-sm w-full"
                                value={
                                  typeof effectiveAction?.confirm === 'string'
                                    ? effectiveAction.confirm
                                    : (effectiveAction?.confirm as any)?.message || ''
                                }
                                onChange={e => updateButtonAction(key, { confirm: e.target.value || undefined })}
                                placeholder="Optional confirmation"
                              />
                            </div>
                          </div>

                          <div>
                            <label className="block text-[11px] text-slate-500 mb-1">Action SQL</label>
                            <SqlEditor
                              value={effectiveAction?.sql || ''}
                              onChange={sql => updateButtonAction(key, { sql })}
                              placeholder="UPDATE ... WHERE id = :id"
                            />
                          </div>

                          <div className="border rounded-xl p-3 bg-slate-50">
                            <div className="flex items-center justify-between mb-2">
                              <div className="text-[11px] text-slate-500">Action Input Mappings</div>
                              <button
                                type="button"
                                className="text-xs text-indigo-700 hover:underline"
                                onClick={() => {
                                  const inputMappings = { ...((effectiveAction?.input as any) || {}) }
                                  const nextParamKey = `param_${Object.keys(inputMappings).length + 1}`
                                  inputMappings[nextParamKey] = { type: 'table_column', value: '' }
                                  updateButtonAction(key, { input: inputMappings })
                                }}
                              >
                                Add mapping
                              </button>
                            </div>
                            {Object.keys((effectiveAction?.input as any) || {}).length === 0 && (
                              <div className="text-xs text-slate-500">
                                Optional. Add mappings when the SQL needs custom bind names, selected row arrays,
                                literals, or URL params.
                              </div>
                            )}
                            {Object.entries((effectiveAction?.input as any) || {}).map(
                              ([paramName, mapping]: [string, any]) => {
                                const sourceType = mapping?.type || 'table_column'
                                const sourceValue = mapping?.value || ''
                                const optionValues =
                                  sourceType === 'url_param' ? urlParamKeys : columnEntries.map(([colKey]) => colKey)
                                const useSelect =
                                  sourceType === 'table_column' ||
                                  sourceType === 'selected_rows' ||
                                  sourceType === 'url_param'

                                return (
                                  <div
                                    key={paramName}
                                    className="grid grid-cols-[minmax(0,1fr)_160px_minmax(0,1fr)_auto] gap-2 items-center py-1"
                                  >
                                    <input
                                      className="border rounded px-2 py-1 text-sm"
                                      value={paramName}
                                      onChange={e => {
                                        const nextMappings = { ...((effectiveAction?.input as any) || {}) }
                                        delete nextMappings[paramName]
                                        nextMappings[e.target.value || paramName] = {
                                          type: sourceType,
                                          value: sourceValue,
                                        }
                                        updateButtonAction(key, { input: nextMappings })
                                      }}
                                      placeholder="SQL bind name"
                                    />
                                    <select
                                      className="border rounded px-2 py-1 text-sm"
                                      value={sourceType}
                                      onChange={e => {
                                        const nextMappings = { ...((effectiveAction?.input as any) || {}) }
                                        nextMappings[paramName] = { type: e.target.value, value: '' }
                                        updateButtonAction(key, { input: nextMappings })
                                      }}
                                    >
                                      <option value="table_column">Selected row column</option>
                                      <option value="selected_rows">Selected rows column array</option>
                                      <option value="url_param">Page URL param</option>
                                      <option value="literal">Literal</option>
                                    </select>
                                    {useSelect ? (
                                      <select
                                        className="border rounded px-2 py-1 text-sm"
                                        value={sourceValue}
                                        onChange={e => {
                                          const nextMappings = { ...((effectiveAction?.input as any) || {}) }
                                          nextMappings[paramName] = { type: sourceType, value: e.target.value }
                                          updateButtonAction(key, { input: nextMappings })
                                        }}
                                      >
                                        <option value="">-- Select --</option>
                                        {optionValues.map(value => (
                                          <option key={value} value={value}>
                                            {value}
                                          </option>
                                        ))}
                                      </select>
                                    ) : (
                                      <input
                                        className="border rounded px-2 py-1 text-sm"
                                        value={sourceValue}
                                        onChange={e => {
                                          const nextMappings = { ...((effectiveAction?.input as any) || {}) }
                                          nextMappings[paramName] = { type: sourceType, value: e.target.value }
                                          updateButtonAction(key, { input: nextMappings })
                                        }}
                                        placeholder="Value"
                                      />
                                    )}
                                    <button
                                      type="button"
                                      className="text-red-600 hover:text-red-700"
                                      onClick={() => {
                                        const nextMappings = { ...((effectiveAction?.input as any) || {}) }
                                        delete nextMappings[paramName]
                                        updateButtonAction(key, { input: nextMappings })
                                      }}
                                      title="Remove mapping"
                                    >
                                      <Trash2 className="h-4 w-4" />
                                    </button>
                                  </div>
                                )
                              }
                            )}
                          </div>

                          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                            <div>
                              <label className="block text-[11px] text-slate-500 mb-1">Success Message</label>
                              <input
                                className="border rounded px-2 py-1 text-sm w-full"
                                value={effectiveAction?.on_success?.message || ''}
                                onChange={e => updateButtonSuccess(key, { message: e.target.value || undefined })}
                                placeholder="Optional user message"
                              />
                            </div>
                            <div>
                              <label className="block text-[11px] text-slate-500 mb-1">Refresh</label>
                              <select
                                className="border rounded px-2 py-1 w-full text-sm"
                                value={successRefresh}
                                onChange={e => updateButtonSuccess(key, { refresh: e.target.value })}
                              >
                                <option value="none">None</option>
                                <option value="table">Table</option>
                                <option value="page">Page</option>
                                <option value="close_and_refresh">Close overlay and refresh</option>
                              </select>
                            </div>
                          </div>
                          <SuccessDialogFields
                            id={`table_success_dialog_${key}`}
                            success={effectiveAction?.on_success}
                            onChange={updates => updateButtonSuccess(key, updates)}
                          />

                          <div>
                            <div className="text-[11px] text-slate-500 mb-1">On success navigate (optional)</div>
                            <LinkMappingEditor
                              value={
                                {
                                  link_page: actionNavigate?.page,
                                  parameters: (actionNavigate?.params as any) || {},
                                  open_mode: actionNavigate?.open_mode || 'direct',
                                } as any
                              }
                              onChange={(next: any) => {
                                if (!next || typeof next === 'string' || !next.link_page) {
                                  const nextSuccess = { ...(effectiveAction?.on_success || {}) }
                                  delete (nextSuccess as any).navigate
                                  updateButtonAction(key, { on_success: nextSuccess })
                                  return
                                }
                                updateButtonSuccess(key, {
                                  navigate: {
                                    page: next.link_page,
                                    params: next.parameters || {},
                                    open_mode: next.open_mode || 'direct',
                                  },
                                })
                              }}
                              pages={pages}
                              folders={folders}
                              loading={loadingTargetParamsFor === `button_action:${key}`}
                              onLoadParams={async targetPage => {
                                try {
                                  setLoadingTargetParamsFor(`button_action:${key}`)
                                  const cfg = await getPageConfig(targetPage)
                                  const targetParams = Object.keys((cfg.config as any)?.parameters || {})
                                  const existingMappings = (actionNavigate?.params as any) || {}
                                  const nextMappings: Record<string, any> = {}
                                  targetParams.forEach(paramName => {
                                    nextMappings[paramName] = existingMappings[paramName] || {
                                      type: 'literal',
                                      value: '',
                                    }
                                  })
                                  updateButtonSuccess(key, {
                                    navigate: {
                                      page: targetPage,
                                      params: nextMappings,
                                      open_mode: actionNavigate?.open_mode || 'direct',
                                    },
                                  })
                                } finally {
                                  setLoadingTargetParamsFor(null)
                                }
                              }}
                              showOpenMode={true}
                              mappingOptions={[
                                {
                                  type: 'table_column',
                                  label: 'Table column',
                                  options: columnEntries.map(([colKey]) => colKey),
                                },
                                { type: 'url_param', label: 'Page URL param', options: urlParamKeys },
                                { type: 'action_result', label: 'Action result value', inputPlaceholder: 'Result key' },
                                { type: 'literal', label: 'Literal', inputPlaceholder: 'Value' },
                                { type: 'default', label: 'Use target default' },
                              ]}
                            />
                          </div>

                          <div className="text-xs text-slate-500">
                            Action takes precedence when both an action and a link are configured.
                          </div>
                        </>
                      )}
                    </div>
                  )
                })}
              </div>
            )}

            {activeTab === 'sql' && working.page.type === 'Table' && tableCfg.source && (
              <div className="space-y-3">
                <TableRowSource
                  source={tableCfg.source}
                  onChange={source =>
                    setWorkingConfig(cur => {
                      const table = (cur.config as any).elements.table
                      if (source) table.source = source
                      else delete table.source
                      return cur
                    })
                  }
                />
              </div>
            )}
            {activeTab === 'sql' && working.page.type === 'Table' && !tableCfg.source && (
              <div className="space-y-3">
                <TableRowSource
                  source={undefined}
                  onChange={source =>
                    setWorkingConfig(cur => {
                      const table = (cur.config as any).elements.table
                      if (source) {
                        table.source = source
                        table.sql = ''
                      }
                      return cur
                    })
                  }
                />
                <div className="text-sm text-slate-700">Auto-populate SQL</div>
                <ParametersHelper parameters={(working.config as any)?.parameters || {}} title="Parameters" />
                <SqlEditor
                  value={tableCfg.sql || ''}
                  onChange={next =>
                    setWorkingConfig(cur => {
                      ;(cur.config as any).elements.table.sql = next
                      return cur
                    })
                  }
                  placeholder="SELECT column1, column2 FROM table WHERE condition = :param LIMIT 50"
                />
                <div className="flex items-center gap-2">
                  <button
                    className="text-sm border rounded px-3 py-1.5"
                    onClick={async () => {
                      try {
                        setSqlBusy(true)
                        const res = await previewTableSql(working.page.name, working.config)
                        setSqlPreview({ headers: res.headers, rows: res.rows, types: res.types })
                      } catch (e: any) {
                        setSqlPreview({ headers: [], rows: [], types: [], error: e?.message || 'Preview failed' })
                      } finally {
                        setSqlBusy(false)
                      }
                    }}
                  >
                    Preview
                  </button>
                  {sqlPreview && !sqlPreview.error && (
                    <button
                      className="text-sm border rounded px-3 py-1.5"
                      onClick={async () => {
                        try {
                          setSqlBusy(true)
                          const res = await proposeReconciledColumns(working.page.name, working.config)
                          // Preserve existing order where possible when regenerating
                          const existingOrder = columnEntries.map(([k]) => k)
                          const existingColumns: Record<string, any> =
                            (working.config as any)?.elements?.table?.columns || {}
                          const proposedColumns: Record<string, any> = res.columns || {}
                          // Keep existing keys that still exist, in their prior order; append any new ones
                          const orderedExisting = existingOrder.filter(k =>
                            Object.prototype.hasOwnProperty.call(proposedColumns, k)
                          )
                          const newOnly = Object.keys(proposedColumns).filter(k => !existingOrder.includes(k))
                          const finalOrder = [...orderedExisting, ...newOnly]
                          const merged: Record<string, any> = {}
                          finalOrder.forEach((k, idx) => {
                            const proposed = proposedColumns[k] || {}
                            const old = existingColumns[k] || {}
                            // Merge keeping existing user-facing settings (title/visible/link), but prefer proposed type
                            const combined = { ...proposed, ...old }
                            if (proposed.type !== undefined) combined.type = proposed.type
                            combined.sort_order = idx + 1
                            merged[k] = combined
                          })
                          setWorkingConfig(cur => {
                            ;(cur.config as any).elements = (cur.config as any).elements || {}
                            ;(cur.config as any).elements.table = (cur.config as any).elements.table || {}
                            ;(cur.config as any).elements.table.columns = merged
                            return cur
                          })
                        } catch {
                        } finally {
                          setSqlBusy(false)
                        }
                      }}
                    >
                      Regenerate Columns
                    </button>
                  )}
                  {sqlBusy && <Loader2 className="h-4 w-4 animate-spin text-slate-500" />}
                </div>
                {sqlPreview && (
                  <div className="border rounded-xl overflow-hidden">
                    {sqlPreview.error ? (
                      <div className="text-sm text-red-600 p-3">{sqlPreview.error}</div>
                    ) : (
                      <table className="w-full text-sm">
                        <thead className="bg-slate-50">
                          <tr>
                            {sqlPreview.headers.map(h => (
                              <th key={h} className="text-left px-3 py-2 border-b">
                                {h}
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {sqlPreview.rows.map((r, i) => (
                            <tr key={i} className={i % 2 ? 'bg-white' : 'bg-slate-50'}>
                              {r.map((c, j) => (
                                <td key={j} className="px-3 py-2 border-b text-xs">
                                  {String(c)}
                                </td>
                              ))}
                            </tr>
                          ))}
                          {sqlPreview.rows.length === 0 && (
                            <tr>
                              <td className="px-3 py-2 text-sm text-slate-500">No rows</td>
                            </tr>
                          )}
                        </tbody>
                      </table>
                    )}
                  </div>
                )}
              </div>
            )}

            {activeTab === 'permissions' && (
              <PermissionsTab
                pageId={working.page.id}
                loadAllRoles={async () => {
                  const res = await listRoles()
                  return res.roles
                }}
                loadAssignedRoleIds={async () => {
                  const res = await getPagePermissionsById(working.page.id)
                  return res.role_ids || []
                }}
                onSave={async ids => {
                  await setPagePermissionsById(working.page.id, ids)
                }}
              />
            )}

            {activeTab === 'json' && (
              <div className="space-y-2">
                <div className="text-sm text-slate-700">Configuration JSON</div>
                <textarea
                  className="border rounded w-full h-72 p-2 font-mono text-xs"
                  value={jsonText}
                  onChange={e => {
                    setJsonText(e.target.value)
                    setJsonError(null)
                  }}
                />
                {jsonError && <div className="text-sm text-red-600">{jsonError}</div>}
                <div className="flex items-center gap-2">
                  <button
                    className="text-sm border rounded px-3 py-1.5"
                    onClick={() => {
                      setJsonText(JSON.stringify(working.config, null, 2))
                      setJsonError(null)
                    }}
                  >
                    Reset
                  </button>
                  <button
                    className="text-sm border rounded px-3 py-1.5"
                    onClick={() => {
                      try {
                        const parsed = JSON.parse(jsonText)
                        setWorking(prev => ({ ...prev, config: parsed }))
                        setJsonError(null)
                      } catch (e: any) {
                        setJsonError(e?.message || 'Invalid JSON')
                      }
                    }}
                  >
                    Apply JSON
                  </button>
                  <button className="text-sm border rounded px-3 py-1.5" onClick={copyJson}>
                    Copy
                  </button>
                </div>
              </div>
            )}

            {activeTab === 'versions' && (
              <VersionsTab
                diffEntries={diffEntries}
                onCopyChangeLog={async () => {
                  const log = diffEntries
                    .map(
                      d =>
                        `${d.type.toUpperCase()} ${d.path} ${d.type === 'changed' ? `from ${stringifyShort(d.before)} to ${stringifyShort(d.after)}` : d.type === 'added' ? `= ${stringifyShort(d.after)}` : `was ${stringifyShort(d.before)}`}`
                    )
                    .join('\n')
                  try {
                    await navigator.clipboard.writeText(log)
                  } catch {}
                }}
                onDeployRemotely={async () => {
                  try {
                    await savePageConfig(working.page.name, working.config)
                    if (onDeployed) onDeployed()
                  } catch {}
                }}
                pageId={working.page.id}
                pageName={working.page.alias || working.page.name}
              />
            )}
          </section>
        </div>

        {/* Column Link Mapping Popover */}
        {openColumnLinkKey && (
          <DialogOverlay label="Column link" onClose={() => setOpenColumnLinkKey(null)}>
            <DialogPanel className="relative bg-white rounded-2xl shadow-xl w-[min(720px,96vw)] max-h-[90vh] overflow-auto">
              <div className="px-4 py-3 border-b text-sm font-semibold text-slate-800">
                Link for column: <span className="font-mono">{openColumnLinkKey}</span>
              </div>
              <div className="p-4">
                {(() => {
                  const key = openColumnLinkKey!
                  const currentLink: LinkConfigValue = (working.config as any).elements.table.columns[key]?.link || {
                    link_page: '',
                    parameters: {},
                  }
                  return (
                    <LinkMappingEditor
                      value={currentLink}
                      onChange={next =>
                        setWorkingConfig(cur => {
                          ;(cur.config as any).elements.table.columns[key].link = next
                          return cur
                        })
                      }
                      pages={pages}
                      folders={folders}
                      loading={loadingTargetParamsFor === `column:${key}`}
                      onLoadParams={target => loadTargetParams(target, { kind: 'column', key })}
                      mappingOptions={[
                        {
                          type: 'table_column',
                          label: 'Table column',
                          options: columnEntries.map(([colKey]) => colKey),
                        },
                        { type: 'url_param', label: 'Page URL param', options: urlParamKeys },
                        { type: 'literal', label: 'Literal', inputPlaceholder: 'Value' },
                        { type: 'default', label: 'Use target default' },
                      ]}
                    />
                  )
                })()}
              </div>
              <div className="px-4 py-3 border-t bg-slate-50 flex justify-end">
                <button className="border rounded px-3 py-1.5 text-sm" onClick={() => setOpenColumnLinkKey(null)}>
                  Close
                </button>
              </div>
            </DialogPanel>
          </DialogOverlay>
        )}

        {/* Button First-use Setup Popover */}
        {openButtonSetupKey && (
          <DialogOverlay label="Configure button action" onClose={() => setOpenButtonSetupKey(null)}>
            <DialogPanel className="relative bg-white rounded-2xl shadow-xl w-[min(520px,96vw)] overflow-hidden">
              <div className="px-4 py-3 border-b">
                <div className="text-sm font-semibold text-slate-800">Configure button action</div>
                <div className="text-xs text-slate-500 mt-0.5">Choose what this button should do when clicked.</div>
              </div>
              <div className="p-4 grid grid-cols-1 md:grid-cols-2 gap-3">
                <button
                  type="button"
                  className="border rounded-xl p-3 text-left hover:border-indigo-300 hover:bg-indigo-50 transition-colors"
                  onClick={() => startButtonDirectLink(openButtonSetupKey)}
                >
                  <div className="flex items-center gap-2 text-sm font-medium text-slate-800">
                    <LinkIcon className="h-4 w-4 text-indigo-600" />
                    Direct link
                  </div>
                  <div className="text-xs text-slate-500 mt-2">Open another page with mapped parameters.</div>
                </button>
                <button
                  type="button"
                  className="border rounded-xl p-3 text-left hover:border-slate-400 hover:bg-slate-50 transition-colors"
                  onClick={() => startButtonSqlAction(openButtonSetupKey)}
                >
                  <div className="flex items-center gap-2 text-sm font-medium text-slate-800">
                    <Database className="h-4 w-4 text-slate-700" />
                    SQL action
                  </div>
                  <div className="text-xs text-slate-500 mt-2">Run SQL, then optionally refresh or navigate.</div>
                </button>
              </div>
              <div className="px-4 py-3 border-t bg-slate-50 flex justify-end">
                <button className="border rounded px-3 py-1.5 text-sm" onClick={() => setOpenButtonSetupKey(null)}>
                  Cancel
                </button>
              </div>
            </DialogPanel>
          </DialogOverlay>
        )}

        {/* Button Link Mapping Popover */}
        {openButtonLinkKey && (
          <DialogOverlay label="Button link" onClose={() => setOpenButtonLinkKey(null)}>
            <DialogPanel className="relative bg-white rounded-2xl shadow-xl w-[min(720px,96vw)] max-h-[90vh] overflow-auto">
              <div className="px-4 py-3 border-b text-sm font-semibold text-slate-800">
                Link for button: <span className="font-mono">{openButtonLinkKey}</span>
              </div>
              <div className="p-4">
                {(() => {
                  const key = openButtonLinkKey!
                  const currentLink: LinkConfigValue = (working.config as any).elements.table.buttons[key]?.link || {
                    link_page: '',
                    parameters: {},
                  }
                  return (
                    <LinkMappingEditor
                      value={currentLink}
                      onChange={next =>
                        setWorkingConfig(cur => {
                          ;(cur.config as any).elements.table.buttons[key].link = next
                          return cur
                        })
                      }
                      pages={pages}
                      folders={folders}
                      loading={loadingTargetParamsFor === `button:${key}`}
                      onLoadParams={target => loadTargetParams(target, { kind: 'button', key })}
                      showOpenMode={false}
                      mappingOptions={[
                        {
                          type: 'table_column',
                          label: 'Table column',
                          options: columnEntries.map(([colKey]) => colKey),
                        },
                        { type: 'url_param', label: 'Page URL param', options: urlParamKeys },
                        { type: 'literal', label: 'Literal', inputPlaceholder: 'Value' },
                        { type: 'default', label: 'Use target default' },
                      ]}
                    />
                  )
                })()}
              </div>
              <div className="px-4 py-3 border-t bg-slate-50 flex justify-end">
                <button className="border rounded px-3 py-1.5 text-sm" onClick={() => setOpenButtonLinkKey(null)}>
                  Close
                </button>
              </div>
            </DialogPanel>
          </DialogOverlay>
        )}

        <div className="h-[48px] border-t bg-slate-50 rounded-b-2xl flex items-center justify-end gap-2 px-3">
          <button className="text-slate-600 hover:underline text-sm" onClick={copyJson} title="Copy JSON to clipboard">
            <Copy className="h-4 w-4 inline -mt-0.5 mr-1" />
            Copy JSON
          </button>
          <button
            className="text-white bg-indigo-600 hover:bg-indigo-700 text-sm rounded px-3 py-1.5 flex items-center gap-1"
            title="Saves as a new version and makes it live"
            onClick={async () => {
              try {
                await savePageConfig(working.page.name, working.config)
                if (onDeployed) onDeployed()
              } catch {}
            }}
          >
            <Save className="h-4 w-4" /> Deploy to Server
          </button>
        </div>
      </DialogPanel>
    </DialogOverlay>
  )
}
