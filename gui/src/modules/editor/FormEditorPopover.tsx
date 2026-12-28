import { DialogOverlay, DialogPanel } from '../../components/core/DialogOverlay'
import React, { useEffect, useMemo, useState } from 'react'
import { X, Settings, Save } from 'lucide-react'
import type { PageConfig } from '../../lib/api'
import {
  savePageConfig,
  listFoldersWithPages,
  loadFormData,
  previewLoadSql,
  type FolderSummary,
  listRoles,
  getPagePermissionsById,
  setPagePermissionsById,
} from '../../lib/api'
import { ensureFormStructure, buildDiff, cls, serializeConfigForPersistence } from './utils'
import type { FormField } from './types'
import type { FormLayoutConfig } from '../../lib/formLayout'
import GeneralTab from './tabs/GeneralTab'
import ParametersTab from './tabs/ParametersTab'
import FormBuilderTab from './tabs/FormBuilderTab'
import LoadSqlTab from './tabs/LoadSqlTab'
import TableRowSource from './components/TableRowSource'
import JsonTab from './tabs/JsonTab'
import VersionsTab from './tabs/VersionsTab'
import PermissionsTab from './tabs/PermissionsTab'
import WaveScreenTab from './tabs/WaveScreenTab'
import PackingBenchTab from './tabs/PackingBenchTab'
import InboundScheduleTab from './tabs/InboundScheduleTab'

type FormEditorPopoverProps = {
  initialConfig: PageConfig
  onClose: () => void
  onDeployed?: () => void
}

type TabKey =
  | 'general'
  | 'parameters'
  | 'form'
  | 'load_sql'
  | 'wave_screen'
  | 'packing_bench'
  | 'inbound_schedule'
  | 'permissions'
  | 'json'
  | 'versions'

export default function FormEditorPopover({ initialConfig, onClose, onDeployed }: FormEditorPopoverProps) {
  const isWaveScreen = initialConfig.page.type === 'wave_order_selection'
  const isPackingBench = initialConfig.page.type === 'packing_bench'
  const isInboundSchedule = initialConfig.page.type === 'inbound_schedule'
  const isReport = initialConfig.page.type === 'report'
  const isWorkbench = initialConfig.page.type === 'workbench'
  const isRecord = initialConfig.page.type === 'record'
  const [activeTab, setActiveTab] = useState<TabKey>(
    isWaveScreen
      ? 'wave_screen'
      : isPackingBench
        ? 'packing_bench'
        : isInboundSchedule
          ? 'inbound_schedule'
          : isReport || isWorkbench || isRecord
            ? 'json'
            : 'form'
  )
  const [working, setWorking] = useState<PageConfig>(() => JSON.parse(JSON.stringify(initialConfig)))
  const [jsonText, setJsonText] = useState('')
  const [jsonError, setJsonError] = useState<string | null>(null)
  const [selectedFieldIndex, setSelectedFieldIndex] = useState<number | null>(null)
  const [pages, setPages] = useState<string[]>([])
  const [folders, setFolders] = useState<FolderSummary[]>([])
  const [loadSqlColumns, setLoadSqlColumns] = useState<string[]>([])

  const originalConfig = useMemo(() => JSON.parse(JSON.stringify(initialConfig.config || {})), [initialConfig])

  const formStructure = useMemo(() => ensureFormStructure(working.config || {}), [working])

  const diffEntries = useMemo(() => buildDiff(originalConfig, working.config || {}), [originalConfig, working])

  // Load pages list for forwarding target (all pages, not only visible menu)
  useEffect(() => {
    const loadPages = async () => {
      try {
        const res = await listFoldersWithPages()
        setFolders(res.folders)
        const pageList: string[] = []
        res.folders.forEach(folder => folder.pages.forEach(page => pageList.push(page.name)))
        setPages(pageList.sort())
      } catch {
        // Ignore errors
      }
    }
    loadPages()
  }, [])

  // Update JSON text when switching to JSON tab
  useEffect(() => {
    if (activeTab === 'json') {
      setJsonText(JSON.stringify(serializeConfigForPersistence(working.config), null, 2))
      setJsonError(null)
    }
  }, [activeTab, working])

  const updateConfig = (updater: (config: any) => void) => {
    setWorking(prev => {
      const next = JSON.parse(JSON.stringify(prev))
      updater(next.config)
      return next
    })
  }

  const handleUpdateTitle = (title: string) => {
    updateConfig(config => {
      config.header = config.header || {}
      config.header.title = title
    })
  }

  const handleUpdateParameter = (paramName: string, updates: any) => {
    updateConfig(config => {
      config.parameters = config.parameters || {}
      config.parameters[paramName] = { ...config.parameters[paramName], ...updates }
    })
  }

  const handleAddParameter = (name: string, initial?: any) => {
    updateConfig(config => {
      config.parameters = config.parameters || {}
      if (!(name in config.parameters)) config.parameters[name] = { type: 'string', ...(initial || {}) }
    })
  }

  const handleDeleteParameter = (name: string) => {
    updateConfig(config => {
      if (config.parameters && name in config.parameters) {
        delete config.parameters[name]
      }
    })
  }

  const handleUpdateFormStructure = (structure: FormField[]) => {
    updateConfig(config => {
      config.form_structure = structure
    })
  }

  const handleUpdateFormLayout = (layout: FormLayoutConfig) => {
    updateConfig(config => {
      config.form_layout = layout
    })
  }

  const handleUpdateLoadSql = (sql: string) => {
    updateConfig(config => {
      config.load_sql = sql
    })
  }

  const handleJsonReset = () => {
    setJsonText(JSON.stringify(serializeConfigForPersistence(working.config), null, 2))
    setJsonError(null)
  }

  const handleJsonApply = () => {
    try {
      const parsed = JSON.parse(jsonText)
      setWorking(prev => ({ ...prev, config: parsed }))
      setJsonError(null)
    } catch (error: any) {
      setJsonError(error?.message || 'Invalid JSON')
    }
  }

  const handleJsonCopy = async () => {
    try {
      await navigator.clipboard.writeText(JSON.stringify(serializeConfigForPersistence(working.config), null, 2))
    } catch {
      // Ignore clipboard errors
    }
  }

  const handleCopyChangeLog = async () => {
    const log = diffEntries
      .map(entry => {
        const { type, path, before, after } = entry
        switch (type) {
          case 'added':
            return `ADDED ${path} = ${JSON.stringify(after)}`
          case 'removed':
            return `REMOVED ${path} was ${JSON.stringify(before)}`
          case 'changed':
            return `CHANGED ${path} from ${JSON.stringify(before)} to ${JSON.stringify(after)}`
        }
      })
      .join('\n')

    try {
      await navigator.clipboard.writeText(log)
    } catch {
      // Ignore clipboard errors
    }
  }

  const handleDeploy = async () => {
    try {
      await savePageConfig(working.page.name, serializeConfigForPersistence(working.config))
      onDeployed?.()
    } catch {
      // Handle error appropriately
    }
  }

  const handlePreviewLoadSql = async (pageName: string, params: URLSearchParams) => {
    // Prefer table preview to expose headers; fall back to values JSON
    const table = await previewLoadSql(pageName, params)
    if (table && Array.isArray(table.headers)) return table as any
    const response = await loadFormData(pageName, params)
    return response.values || {}
  }

  const handleRegenerateColumns = (columns: string[]) => {
    setLoadSqlColumns(columns)
  }

  const tabs = [
    { key: 'general' as const, label: 'General' },
    { key: 'parameters' as const, label: 'Parameters' },
    ...(!isWaveScreen && !isPackingBench && !isInboundSchedule && !isReport && !isWorkbench && !isRecord
      ? [{ key: 'form' as const, label: 'Form Builder' }]
      : []),
    ...(!isWaveScreen && !isPackingBench && !isInboundSchedule && !isReport && !isWorkbench && !isRecord
      ? [{ key: 'load_sql' as const, label: 'Load SQL' }]
      : []),
    ...(isWaveScreen ? [{ key: 'wave_screen' as const, label: 'Wave Screen' }] : []),
    ...(isPackingBench ? [{ key: 'packing_bench' as const, label: 'Packing Config' }] : []),
    ...(isInboundSchedule ? [{ key: 'inbound_schedule' as const, label: 'Inbound Schedule' }] : []),
    { key: 'permissions' as const, label: 'Permissions' },
    { key: 'json' as const, label: 'JSON' },
    { key: 'versions' as const, label: 'Version Control' },
  ]

  return (
    <DialogOverlay label="Configure Page" onClose={onClose} placement="bottom">
      <DialogPanel className="relative w-full md:w-[1200px] max-h-[92vh] bg-white rounded-t-2xl md:rounded-2xl shadow-xl grid grid-rows-[52px_1fr_48px]">
        {/* Header */}
        <div className="h-[52px] border-b flex items-center px-4 gap-2">
          <Settings className="h-4 w-4 text-slate-600" />
          <div className="font-semibold text-slate-800">Configure Page: {working.page.alias}</div>
          <div className="ml-auto flex items-center gap-2">
            <button className="text-slate-500 hover:text-slate-700" onClick={onClose}>
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        {/* Main Content */}
        <div className="grid grid-cols-[180px_1fr] min-h-0">
          {/* Sidebar */}
          <aside className="border-r p-2 space-y-1 bg-slate-50">
            {tabs.map(tab => (
              <button
                key={tab.key}
                className={cls(
                  'w-full text-left px-3 py-2 rounded text-sm',
                  activeTab === tab.key ? 'bg-indigo-600 text-white' : 'hover:bg-white text-slate-700'
                )}
                onClick={() => setActiveTab(tab.key)}
              >
                {tab.label}
              </button>
            ))}
          </aside>

          {/* Content */}
          <section className="p-4 overflow-auto">
            {activeTab === 'general' && (
              <GeneralTab
                title={working.config?.header?.title || ''}
                onChangeTitle={handleUpdateTitle}
                description={working.config?.header?.header_text || ''}
                onChangeDescription={value => {
                  updateConfig(config => {
                    config.header = config.header || {}
                    config.header.header_text = value
                  })
                }}
                modalMinWidth={Number((working.config as any)?.ui?.modal_min_width || 0) || null}
                onChangeModalMinWidth={v => {
                  setWorking(current => {
                    const cfg: any = current.config || {}
                    cfg.ui = cfg.ui || {}
                    if (v && v > 0) cfg.ui.modal_min_width = v
                    else delete cfg.ui.modal_min_width
                    return { ...current, config: cfg }
                  })
                }}
              />
            )}

            {activeTab === 'parameters' && (
              <ParametersTab
                parameters={(working.config as any)?.parameters || {}}
                onChangeParam={handleUpdateParameter}
                onAddParam={handleAddParameter}
                onDeleteParam={handleDeleteParameter}
              />
            )}

            {activeTab === 'form' && (
              <FormBuilderTab
                parameters={Object.keys((working.config as any)?.parameters || {})}
                formStructure={formStructure}
                formLayout={(working.config as any)?.form_layout}
                selectedIndex={selectedFieldIndex}
                pages={pages}
                folders={folders}
                onUpdateStructure={handleUpdateFormStructure}
                onUpdateFormLayout={handleUpdateFormLayout}
                onSelectField={setSelectedFieldIndex}
                loadSqlColumns={loadSqlColumns}
              />
            )}

            {activeTab === 'load_sql' && (
              <TableRowSource
                label="Values from"
                sqlLabel="Load SQL"
                idPrefix="form_load_source"
                hint="Called with the page parameters; returns an object whose keys fill fields by Auto-populate Column."
                source={(working.config as any)?.load_source}
                onChange={source =>
                  updateConfig(config => {
                    if (source) {
                      config.load_source = source
                      config.load_sql = ''
                    } else delete config.load_source
                  })
                }
              />
            )}
            {activeTab === 'load_sql' && !(working.config as any)?.load_source && (
              <LoadSqlTab
                loadSql={(working.config as any)?.load_sql || ''}
                pageName={working.page.name}
                onUpdateLoadSql={handleUpdateLoadSql}
                onPreview={handlePreviewLoadSql}
                parameters={(working.config as any)?.parameters || {}}
                onRegenerateColumns={handleRegenerateColumns}
              />
            )}

            {activeTab === 'wave_screen' && (
              <WaveScreenTab config={working.config || {}} onUpdateConfig={updateConfig} />
            )}

            {activeTab === 'packing_bench' && (
              <PackingBenchTab config={working.config || {}} onUpdateConfig={updateConfig} />
            )}

            {activeTab === 'inbound_schedule' && (
              <InboundScheduleTab config={working.config || {}} onUpdateConfig={updateConfig} />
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
              <JsonTab
                jsonText={jsonText}
                error={jsonError}
                onChangeText={setJsonText}
                onReset={handleJsonReset}
                onApply={handleJsonApply}
                onCopy={handleJsonCopy}
              />
            )}

            {activeTab === 'versions' && (
              <VersionsTab
                diffEntries={diffEntries}
                onCopyChangeLog={handleCopyChangeLog}
                onDeployRemotely={handleDeploy}
                pageId={working.page.id}
                pageName={working.page.alias || working.page.name}
              />
            )}
          </section>
        </div>

        {/* Footer */}
        <div className="h-[48px] border-t bg-slate-50 rounded-b-2xl flex items-center justify-end gap-2 px-3">
          <button
            className="text-white bg-indigo-600 hover:bg-indigo-700 text-sm rounded px-3 py-1.5 flex items-center gap-1"
            onClick={async () => {
              await handleDeploy()
            }}
          >
            <Save className="h-4 w-4" />
            Deploy to Server
          </button>
        </div>
      </DialogPanel>
    </DialogOverlay>
  )
}
