import { DialogOverlay, DialogPanel } from '../../components/core/DialogOverlay'
import React, { useEffect, useMemo, useState } from 'react'
import { Settings, X } from 'lucide-react'
import {
  listRoles,
  getPagePermissionsById,
  setPagePermissionsById,
  previewLabelDataset,
  savePageConfig,
  type PageConfig,
} from '../../lib/api'
import { buildDiff, cls } from './utils'
import GeneralTab from './tabs/GeneralTab'
import ParametersTab from './tabs/ParametersTab'
import JsonTab from './tabs/JsonTab'
import VersionsTab from './tabs/VersionsTab'
import PermissionsTab from './tabs/PermissionsTab'
import ReportDatasetsTab from './tabs/ReportDatasetsTab'
import LabelTemplateTab from './tabs/LabelTemplateTab'
import LabelMediaTab from './tabs/LabelMediaTab'
import LabelPrintTab from './tabs/LabelPrintTab'
import LabelDesignTab from './tabs/LabelDesignTab'

import { compileLabelLayoutToZpl, createDefaultLabelLayout, normalizeLabelLayout } from './labelLayout'

type LabelEditorPopoverProps = {
  initialConfig: PageConfig
  onClose: () => void
  onDeployed?: () => void
}

type TabKey =
  | 'general'
  | 'parameters'
  | 'datasets'
  | 'design'
  | 'template'
  | 'media'
  | 'print'
  | 'permissions'
  | 'json'
  | 'versions'

function getCurrentHashParams(): Record<string, string> {
  try {
    return Object.fromEntries(new URLSearchParams(window.location.hash.split('?')[1] || '').entries())
  } catch {
    return {}
  }
}

function getInitialPreviewParams(config: any): Record<string, string> {
  const params = (config?.parameters || {}) as Record<string, { default?: any }>
  const defaults = Object.fromEntries(
    Object.entries(params).map(([name, spec]) => [name, spec?.default == null ? '' : String(spec.default)])
  ) as Record<string, string>
  return { ...defaults, ...getCurrentHashParams() }
}

export default function LabelEditorPopover({ initialConfig, onClose, onDeployed }: LabelEditorPopoverProps) {
  const [activeTab, setActiveTab] = useState<TabKey>('design')
  const [working, setWorking] = useState<PageConfig>(() => JSON.parse(JSON.stringify(initialConfig)))
  const [jsonText, setJsonText] = useState('')
  const [jsonError, setJsonError] = useState<string | null>(null)
  const [previewParams, setPreviewParams] = useState<Record<string, string>>(() =>
    getInitialPreviewParams(initialConfig.config)
  )

  const originalConfig = useMemo(() => JSON.parse(JSON.stringify(initialConfig.config || {})), [initialConfig])
  const diffEntries = useMemo(() => buildDiff(originalConfig, working.config || {}), [originalConfig, working])

  useEffect(() => {
    if (activeTab === 'json') {
      setJsonText(JSON.stringify(working.config, null, 2))
      setJsonError(null)
    }
  }, [activeTab, working])

  useEffect(() => {
    const parameterDefs = ((working.config as any)?.parameters || {}) as Record<string, { default?: any }>
    setPreviewParams(prev => {
      const next: Record<string, string> = {}
      Object.entries(parameterDefs).forEach(([name, spec]) => {
        if (prev[name] !== undefined) next[name] = prev[name]
        else next[name] = spec?.default == null ? '' : String(spec.default)
      })
      return next
    })
  }, [JSON.stringify((working.config as any)?.parameters || {})])

  const labelConfig = useMemo(() => {
    const cfg: any = working.config || {}
    cfg.parameters = cfg.parameters || {}
    cfg.label = cfg.label || {}
    cfg.label.datasets = cfg.label.datasets || {}
    cfg.label.media = cfg.label.media || { width_mm: 100, height_mm: 150, dpmm: 8, orientation: 'portrait' }
    cfg.label.printing = cfg.label.printing || { printer_code: '', copies: 1 }
    cfg.label.layout = normalizeLabelLayout(
      cfg.label.layout ||
        createDefaultLabelLayout(cfg.header?.title || working.page.alias || working.page.name, cfg.label.media),
      cfg.label.media
    )
    if (!cfg.label.template_zpl) {
      cfg.label.template_zpl = compileLabelLayoutToZpl(cfg.label.layout, cfg.label.media)
    }
    return cfg.label
  }, [working])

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

  const handleChangeDataset = (name: string, updates: any) => {
    updateConfig(config => {
      config.label = config.label || {}
      config.label.datasets = config.label.datasets || {}
      config.label.datasets[name] = updates
    })
  }

  const handleAddDataset = (name: string) => {
    updateConfig(config => {
      config.label = config.label || {}
      config.label.datasets = config.label.datasets || {}
      config.label.datasets[name] = { sql: '', mode: 'many' }
    })
  }

  const handleDeleteDataset = (name: string) => {
    updateConfig(config => {
      if (config.label?.datasets && name in config.label.datasets) {
        delete config.label.datasets[name]
      }
    })
  }

  const handlePreviewDataset = async (name: string) => {
    const preview = await previewLabelDataset(working.page.name, name, working.config, previewParams)
    updateConfig(config => {
      config.label = config.label || {}
      config.label.datasets = config.label.datasets || {}
      config.label.datasets[name] = {
        ...(config.label.datasets[name] || {}),
        mode: preview.mode,
        preview: {
          generated_at: new Date().toISOString(),
          headers: preview.headers,
          sample_data: preview.sample_data,
          shape: preview.shape,
          parameters: preview.parameters,
        },
      }
    })
    return preview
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

  const handleDeploy = async () => {
    try {
      await savePageConfig(working.page.name, working.config)
      onDeployed?.()
    } catch {
      // Keep current editor behaviour.
    }
  }

  const tabs = [
    { key: 'general' as const, label: 'General' },
    { key: 'parameters' as const, label: 'Parameters' },
    { key: 'datasets' as const, label: 'Datasets' },
    { key: 'design' as const, label: 'Design' },
    { key: 'template' as const, label: 'Template ZPL' },
    { key: 'media' as const, label: 'Media' },
    { key: 'print' as const, label: 'Print' },
    { key: 'permissions' as const, label: 'Permissions' },
    { key: 'json' as const, label: 'JSON' },
    { key: 'versions' as const, label: 'Version Control' },
  ]

  return (
    <DialogOverlay label="Configure Page" onClose={onClose} placement="bottom">
      <DialogPanel className="relative w-full md:w-[1240px] max-h-[92vh] bg-white rounded-t-2xl md:rounded-2xl shadow-xl grid grid-rows-[52px_1fr_48px]">
        <div className="h-[52px] border-b flex items-center px-4 gap-2">
          <Settings className="h-4 w-4 text-slate-600" />
          <div className="font-semibold text-slate-800">Configure Page: {working.page.alias}</div>
          <div className="ml-auto flex items-center gap-2">
            <button className="text-slate-500 hover:text-slate-700" onClick={onClose}>
              <X className="h-5 w-5" />
            </button>
          </div>
        </div>

        <div className="grid grid-cols-[200px_1fr] min-h-0">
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
                  updateConfig(config => {
                    config.ui = config.ui || {}
                    config.ui.modal_min_width = v || undefined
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

            {activeTab === 'datasets' && (
              <ReportDatasetsTab
                datasets={labelConfig.datasets || {}}
                parameters={(working.config as any)?.parameters || {}}
                previewParams={previewParams}
                onChangePreviewParam={(name, value) => setPreviewParams(prev => ({ ...prev, [name]: value }))}
                onChangeDataset={handleChangeDataset}
                onAddDataset={handleAddDataset}
                onDeleteDataset={handleDeleteDataset}
                onPreviewDataset={handlePreviewDataset}
              />
            )}

            {activeTab === 'design' && (
              <LabelDesignTab
                layout={labelConfig.layout}
                media={labelConfig.media || {}}
                datasets={labelConfig.datasets || {}}
                parameters={(working.config as any)?.parameters || {}}
                previewParams={previewParams}
                pageName={working.page.name}
                pageAlias={working.page.alias}
                onChangeLayout={value =>
                  updateConfig(config => {
                    config.label = config.label || {}
                    config.label.media = config.label.media || {
                      width_mm: 100,
                      height_mm: 150,
                      dpmm: 8,
                      orientation: 'portrait',
                    }
                    config.label.layout = value
                    config.label.template_zpl = compileLabelLayoutToZpl(value, config.label.media)
                  })
                }
              />
            )}

            {activeTab === 'template' && (
              <LabelTemplateTab
                templateZpl={labelConfig.template_zpl || ''}
                layout={labelConfig.layout}
                datasets={labelConfig.datasets || {}}
                parameters={(working.config as any)?.parameters || {}}
                media={labelConfig.media || {}}
                onChangeTemplateZpl={value =>
                  updateConfig(config => {
                    config.label = config.label || {}
                    config.label.template_zpl = value
                  })
                }
              />
            )}

            {activeTab === 'media' && (
              <LabelMediaTab
                media={labelConfig.media || {}}
                onChangeMedia={value =>
                  updateConfig(config => {
                    config.label = config.label || {}
                    config.label.media = value
                    if (config.label.layout) {
                      config.label.template_zpl = compileLabelLayoutToZpl(config.label.layout, value)
                    }
                  })
                }
              />
            )}

            {activeTab === 'print' && (
              <LabelPrintTab
                printing={labelConfig.printing || {}}
                onChangePrinting={value =>
                  updateConfig(config => {
                    config.label = config.label || {}
                    config.label.printing = value
                  })
                }
              />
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
                onChangeText={value => {
                  setJsonText(value)
                  setJsonError(null)
                }}
                onReset={() => {
                  setJsonText(JSON.stringify(working.config, null, 2))
                  setJsonError(null)
                }}
                onApply={handleJsonApply}
                onCopy={async () => {
                  try {
                    await navigator.clipboard.writeText(JSON.stringify(working.config, null, 2))
                  } catch {
                    // Ignore clipboard errors.
                  }
                }}
              />
            )}

            {activeTab === 'versions' && (
              <VersionsTab
                diffEntries={diffEntries}
                onCopyChangeLog={async () => {
                  const log = diffEntries
                    .map(entry => {
                      const { type, path, before, after } = entry
                      if (type === 'added') return `ADDED ${path} = ${JSON.stringify(after)}`
                      if (type === 'removed') return `REMOVED ${path} was ${JSON.stringify(before)}`
                      return `CHANGED ${path} from ${JSON.stringify(before)} to ${JSON.stringify(after)}`
                    })
                    .join('\n')
                  try {
                    await navigator.clipboard.writeText(log)
                  } catch {
                    // Ignore clipboard errors.
                  }
                }}
                onDeployRemotely={handleDeploy}
                pageId={working.page.id}
                pageName={working.page.alias || working.page.name}
              />
            )}
          </section>
        </div>

        <div className="h-[48px] border-t bg-slate-50 rounded-b-2xl flex items-center justify-end gap-2 px-3">
          <button
            className="text-white bg-indigo-600 hover:bg-indigo-700 text-sm rounded px-3 py-1.5"
            onClick={handleDeploy}
          >
            Deploy to Server
          </button>
        </div>
      </DialogPanel>
    </DialogOverlay>
  )
}
