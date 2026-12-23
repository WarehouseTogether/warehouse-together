import { alertDialog, confirmDialog } from '../lib/dialogs'
import { roleDisplayName } from '../lib/roles'
import React, { Suspense, useEffect, useMemo, useState } from 'react'
import {
  Pencil,
  Trash2,
  Settings,
  Plus,
  RefreshCw,
  Shield,
  FolderOpen,
  Info,
  Play,
  Download,
  Workflow,
} from 'lucide-react'
import { Modal } from '../components/core/Modal'

// The diagram pulls in the graph library, so it loads only when opened.
const HandsetProcessFlow = React.lazy(() => import('./HandsetProcessFlow'))
import {
  AdminErrorBanner,
  AdminHeader,
  AdminIconButton,
  AdminPageShell,
  AdminPrimaryButton,
  AdminRefreshButton,
  AdminSearchInput,
  AdminSecondaryButton,
  AdminSelect,
  AdminStatusPill,
  AdminTable,
  AdminTableActions,
  AdminTableCell,
  AdminTableHeadCell,
  AdminTableStateRow,
  cls,
} from '../components/admin/AdminLayout'
import {
  listHandsetProcessInstalls,
  addHandsetProcessInstall,
  updateHandsetProcessInstall,
  deleteHandsetProcessInstall,
  refreshHandsetProcessInstallSettings,
  resetHandsetProcessInstallSettingsToDefaults,
  getHandsetProcessInstallRoles,
  setHandsetProcessInstallRoles,
  listHandsetProcesses,
  listHandsetProcessCategories,
  discoverHandsetScripts,
  addHandsetProcess,
  listRoles,
  type HandsetProcessInstall,
  type HandsetProcess,
  type RoleSummary,
  type HandsetProcessCategory,
  type DiscoveredScript,
} from '../lib/api'

type HandsetProcessManagerProps = {
  onStartProcessInVirtualHandset?: (installId: number) => void
}

type HandsetSetting = {
  type?: string
  description?: string
  default?: any
  value?: any
  options?: any[]
  category?: string | null
  sort_order?: number | null
}

type HandsetSettingGroup = {
  id: string
  title: string | null
  items: Array<{
    key: string
    setting: HandsetSetting
  }>
}

function normalizeSettingCategory(value: unknown): string | null {
  const text = String(value ?? '').trim()
  return text || null
}

function normalizeSettingSortOrder(value: unknown): number | null {
  if (value === null || value === undefined || value === '') return null
  const numeric = Number(value)
  return Number.isFinite(numeric) ? numeric : null
}

export default function HandsetProcessManager({ onStartProcessInVirtualHandset }: HandsetProcessManagerProps) {
  const [installs, setInstalls] = useState<HandsetProcessInstall[]>([])
  const [processes, setProcesses] = useState<HandsetProcess[]>([])
  const [categories, setCategories] = useState<HandsetProcessCategory[]>([])
  const [roles, setRoles] = useState<RoleSummary[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [searchQuery, setSearchQuery] = useState('')
  const [categoryFilter, setCategoryFilter] = useState('All')

  // Modals state
  const [settingsInstall, setSettingsInstall] = useState<HandsetProcessInstall | null>(null)
  const [settingsRefreshing, setSettingsRefreshing] = useState(false)
  const [settingsResetting, setSettingsResetting] = useState(false)
  const [rolesInstall, setRolesInstall] = useState<HandsetProcessInstall | null>(null)
  const [assignedRoleIds, setAssignedRoleIds] = useState<number[]>([])
  const [rolesLoading, setRolesLoading] = useState(false)

  const [editInstall, setEditInstall] = useState<HandsetProcessInstall | null>(null)
  const [flowInstall, setFlowInstall] = useState<HandsetProcessInstall | null>(null)
  const [isCreating, setIsCreating] = useState(false)
  const [isDiscovering, setIsDiscovering] = useState(false)
  const [createProcessId, setCreateProcessId] = useState<number | ''>('')
  const [createDisplayName, setCreateDisplayName] = useState('')
  const [createMenuPath, setCreateMenuPath] = useState('')
  const [createCategory, setCreateCategory] = useState('')
  const [createActive, setCreateActive] = useState(true)
  const [discoveredScripts, setDiscoveredScripts] = useState<DiscoveredScript[]>([])
  const [discoveryLoading, setDiscoveryLoading] = useState(false)
  const [importingScriptLocation, setImportingScriptLocation] = useState<string | null>(null)

  const loadData = async (silent = false) => {
    if (!silent) setLoading(true)
    try {
      const [installData, rolesData, processData, categoryData] = await Promise.all([
        listHandsetProcessInstalls(),
        listRoles(),
        listHandsetProcesses(),
        listHandsetProcessCategories(),
      ])
      setInstalls(installData)
      setProcesses(processData)
      setCategories(categoryData)
      setRoles(rolesData.roles)
      setError(null)
    } catch (e: any) {
      setError(e?.message || 'Failed to load handset installs')
    } finally {
      if (!silent) setLoading(false)
    }
  }

  useEffect(() => {
    loadData()
  }, [])

  const onToggleActive = async (install: HandsetProcessInstall) => {
    try {
      await updateHandsetProcessInstall(install.id, { active: !install.active })
      await loadData(true)
    } catch (e: any) {
      void alertDialog(`Error updating install: ${e.message}`)
    }
  }

  const onDeleteInstall = async (install: HandsetProcessInstall) => {
    if (!(await confirmDialog(`Are you sure you want to delete app "${install.display_name}"?`))) return
    try {
      await deleteHandsetProcessInstall(install.id)
      await loadData(true)
    } catch (e: any) {
      void alertDialog(`Error deleting install: ${e.message}`)
    }
  }

  const openRoles = async (install: HandsetProcessInstall) => {
    setRolesInstall(install)
    setRolesLoading(true)
    try {
      const roleIds = await getHandsetProcessInstallRoles(install.id)
      setAssignedRoleIds(roleIds)
    } catch (e: any) {
      void alertDialog(`Error loading roles: ${e.message}`)
      setRolesInstall(null)
    } finally {
      setRolesLoading(false)
    }
  }

  const saveRoles = async () => {
    if (!rolesInstall) return
    try {
      await setHandsetProcessInstallRoles(rolesInstall.id, assignedRoleIds)
      setRolesInstall(null)
    } catch (e: any) {
      void alertDialog(`Error saving roles: ${e.message}`)
    }
  }

  const onSaveInstallDetails = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!editInstall) return
    try {
      await updateHandsetProcessInstall(editInstall.id, {
        display_name: editInstall.display_name,
        menu_path: editInstall.menu_path,
        category: editInstall.category,
        active: editInstall.active,
      })
      setEditInstall(null)
      await loadData(true)
    } catch (e: any) {
      void alertDialog(`Error saving install: ${e.message}`)
    }
  }

  const updateSettingValue = async (key: string, value: any) => {
    if (!settingsInstall) return
    const current = settingsInstall.settings?.[key]
    if (!current) return
    const patchSettings = { [key]: { ...current, value } }
    try {
      const updated = await updateHandsetProcessInstall(settingsInstall.id, { settings: patchSettings })
      setSettingsInstall(updated)
      setInstalls(prev => prev.map(i => (i.id === updated.id ? updated : i)))
    } catch (e: any) {
      void alertDialog(`Error saving setting: ${e.message}`)
    }
  }

  const refreshInstallSettings = async () => {
    if (!settingsInstall) return
    setSettingsRefreshing(true)
    try {
      const refreshed = await refreshHandsetProcessInstallSettings(settingsInstall.id)
      setSettingsInstall(refreshed)
      await loadData(true)
    } catch (e: any) {
      void alertDialog(`Error refreshing settings: ${e.message}`)
    } finally {
      setSettingsRefreshing(false)
    }
  }

  const resetInstallSettingsToDefaults = async () => {
    if (!settingsInstall) return
    if (!(await confirmDialog('Reset all settings on this app to script defaults?'))) return
    setSettingsResetting(true)
    try {
      const reset = await resetHandsetProcessInstallSettingsToDefaults(settingsInstall.id)
      setSettingsInstall(reset)
      setInstalls(prev => prev.map(i => (i.id === reset.id ? reset : i)))
    } catch (e: any) {
      void alertDialog(`Error resetting settings: ${e.message}`)
    } finally {
      setSettingsResetting(false)
    }
  }

  const onCreateInstall = async () => {
    if (!createProcessId) {
      void alertDialog('Select a process to install')
      return
    }

    try {
      await addHandsetProcessInstall({
        process_id: createProcessId as number,
        display_name: createDisplayName.trim() || undefined,
        menu_path: createMenuPath.trim() ? createMenuPath.trim() : null,
        category: createCategory.trim() ? createCategory.trim() : null,
        active: createActive,
      })
      setIsCreating(false)
      setCreateProcessId('')
      setCreateDisplayName('')
      setCreateMenuPath('')
      setCreateCategory('')
      setCreateActive(true)
      await loadData(true)
    } catch (e: any) {
      void alertDialog(e?.message || 'Failed to create install')
    }
  }

  useEffect(() => {
    if (!createProcessId) return
    const selected = processes.find(p => p.id === createProcessId)
    if (!selected) return
    if (!createDisplayName) setCreateDisplayName(selected.name || '')
    if (!createMenuPath) {
      const suggested = selected.default_menu_path || selected.handset_path || selected.name || ''
      setCreateMenuPath(suggested)
    }
    if (!createCategory) setCreateCategory(selected.category || '')
  }, [createProcessId, processes, createDisplayName, createMenuPath, createCategory])

  const categoryOptions = useMemo(() => {
    const names = new Set<string>()
    categories.forEach(category => {
      if (category.name) names.add(category.name)
    })
    installs.forEach(install => {
      if (install.category) names.add(install.category)
      if (install.process?.category) names.add(install.process.category)
    })
    return ['All', ...Array.from(names).sort((a, b) => a.localeCompare(b))]
  }, [categories, installs])

  const knownScriptLocations = useMemo(() => {
    return new Set(processes.map(process => (process.script_location || '').trim()).filter(Boolean))
  }, [processes])

  const availableScripts = useMemo(() => {
    return discoveredScripts.filter(script => !knownScriptLocations.has((script.script_location || '').trim()))
  }, [discoveredScripts, knownScriptLocations])

  const visibleInstalls = useMemo(() => {
    return installs
      .filter(install => {
        const q = searchQuery.trim().toLowerCase()
        const installCategory = install.category || install.process?.category || ''
        const matchesSearch =
          !q ||
          [install.display_name || '', install.process?.name || '', install.menu_path || '', installCategory].some(
            value => value.toLowerCase().includes(q)
          )
        const matchesCategory = categoryFilter === 'All' || installCategory === categoryFilter
        return matchesSearch && matchesCategory
      })
      .sort((a, b) => {
        const leftCategory = a.category || a.process?.category || ''
        const rightCategory = b.category || b.process?.category || ''
        const categoryComparison = leftCategory.localeCompare(rightCategory, undefined, { numeric: true })
        if (categoryComparison !== 0) return categoryComparison
        return (a.menu_path || a.display_name || '').localeCompare(b.menu_path || b.display_name || '', undefined, {
          numeric: true,
        })
      })
  }, [installs, searchQuery, categoryFilter])

  const groupedSettings = useMemo<HandsetSettingGroup[]>(() => {
    const rawSettings = settingsInstall?.settings || {}
    const entries = Object.entries(rawSettings).map(([key, setting], index) => ({
      key,
      setting: (setting && typeof setting === 'object' ? setting : {}) as HandsetSetting,
      index,
      category: normalizeSettingCategory((setting as HandsetSetting | undefined)?.category),
      sortOrder: normalizeSettingSortOrder((setting as HandsetSetting | undefined)?.sort_order),
    }))

    if (entries.length === 0) return []

    const hasExplicitCategories = entries.some(entry => entry.category)
    const groups = new Map<
      string,
      {
        id: string
        title: string | null
        items: typeof entries
        firstIndex: number
        firstSortOrder: number | null
      }
    >()

    for (const entry of entries) {
      const title = entry.category || (hasExplicitCategories ? 'General' : null)
      const id = title || '__default__'
      const existingGroup = groups.get(id)
      if (existingGroup) {
        existingGroup.items.push(entry)
        existingGroup.firstIndex = Math.min(existingGroup.firstIndex, entry.index)
        if (entry.sortOrder !== null) {
          existingGroup.firstSortOrder =
            existingGroup.firstSortOrder === null
              ? entry.sortOrder
              : Math.min(existingGroup.firstSortOrder, entry.sortOrder)
        }
        continue
      }

      groups.set(id, {
        id,
        title,
        items: [entry],
        firstIndex: entry.index,
        firstSortOrder: entry.sortOrder,
      })
    }

    return Array.from(groups.values())
      .sort((left, right) => {
        const leftOrder = left.firstSortOrder ?? Number.MAX_SAFE_INTEGER
        const rightOrder = right.firstSortOrder ?? Number.MAX_SAFE_INTEGER
        if (leftOrder !== rightOrder) return leftOrder - rightOrder
        if (left.firstIndex !== right.firstIndex) return left.firstIndex - right.firstIndex
        return (left.title || '').localeCompare(right.title || '', undefined, { numeric: true })
      })
      .map(group => ({
        id: group.id,
        title: group.title,
        items: group.items
          .slice()
          .sort((left, right) => {
            const leftOrder = left.sortOrder ?? Number.MAX_SAFE_INTEGER
            const rightOrder = right.sortOrder ?? Number.MAX_SAFE_INTEGER
            if (leftOrder !== rightOrder) return leftOrder - rightOrder
            if (left.index !== right.index) return left.index - right.index
            return left.key.localeCompare(right.key, undefined, { numeric: true })
          })
          .map(({ key, setting }) => ({ key, setting })),
      }))
  }, [settingsInstall])

  const loadDiscovery = async () => {
    setDiscoveryLoading(true)
    try {
      const scripts = await discoverHandsetScripts()
      setDiscoveredScripts(scripts)
    } catch (e: any) {
      void alertDialog(e?.message || 'Failed to discover handset processes')
    } finally {
      setDiscoveryLoading(false)
    }
  }

  const openDiscovery = async () => {
    setIsDiscovering(true)
    await loadDiscovery()
  }

  const importDiscoveredProcess = async (script: DiscoveredScript) => {
    try {
      setImportingScriptLocation(script.script_location)
      const created = await addHandsetProcess({
        name: script.name,
        category: script.category || null,
        default_menu_path: script.default_menu_path || script.handset_path || null,
        description: script.description || null,
        script_location: script.script_location,
        settings: script.settings_definition,
        active: false,
      })
      await loadData(true)
      await loadDiscovery()
      setIsDiscovering(false)
      setIsCreating(true)
      setCreateProcessId(created.id)
      setCreateDisplayName(created.name || '')
      setCreateMenuPath(created.default_menu_path || created.handset_path || '')
      setCreateCategory(created.category || '')
      setCreateActive(true)
    } catch (e: any) {
      void alertDialog(e?.message || 'Failed to import handset process')
    } finally {
      setImportingScriptLocation(null)
    }
  }

  return (
    <AdminPageShell embedded>
      <AdminHeader
        title="Handset Apps"
        actions={
          <>
            <AdminSearchInput value={searchQuery} onChange={setSearchQuery} placeholder="Search apps..." />
            <AdminSelect value={categoryFilter} onChange={setCategoryFilter}>
              {categoryOptions.map(category => (
                <option key={category} value={category}>
                  {category === 'All' ? 'All Categories' : category}
                </option>
              ))}
            </AdminSelect>
            <AdminRefreshButton onClick={() => loadData()} disabled={loading} />
            <AdminSecondaryButton onClick={openDiscovery}>
              <Download className="h-4 w-4" />
              Discover
            </AdminSecondaryButton>
            <AdminPrimaryButton onClick={() => setIsCreating(true)}>
              <Plus className="h-4 w-4" />
              New
            </AdminPrimaryButton>
          </>
        }
      />

      <AdminErrorBanner message={error} />

      <AdminTable>
        <thead>
          <tr>
            <AdminTableHeadCell>Category</AdminTableHeadCell>
            <AdminTableHeadCell>Install</AdminTableHeadCell>
            <AdminTableHeadCell>App</AdminTableHeadCell>
            <AdminTableHeadCell>Menu Path</AdminTableHeadCell>
            <AdminTableHeadCell>Status</AdminTableHeadCell>
            <AdminTableHeadCell align="right">Actions</AdminTableHeadCell>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-200">
          {loading ? (
            <AdminTableStateRow colSpan={6}>Loading handset apps...</AdminTableStateRow>
          ) : installs.length === 0 ? (
            <AdminTableStateRow colSpan={6}>No handset apps</AdminTableStateRow>
          ) : visibleInstalls.length === 0 ? (
            <AdminTableStateRow colSpan={6}>No matching apps</AdminTableStateRow>
          ) : (
            visibleInstalls.map(p => {
              const installCategory = p.category || p.process?.category || '-'
              return (
                <tr key={p.id} className="transition-colors hover:bg-slate-50">
                  <AdminTableCell>{installCategory}</AdminTableCell>
                  <AdminTableCell tone="strong">{p.display_name}</AdminTableCell>
                  <AdminTableCell>{p.process?.name || 'Process'}</AdminTableCell>
                  <AdminTableCell>{p.menu_path || '-'}</AdminTableCell>
                  <AdminTableCell>
                    <button
                      type="button"
                      onClick={() => onToggleActive(p)}
                      title={p.active ? 'Deactivate' : 'Activate'}
                    >
                      <AdminStatusPill active={p.active} />
                    </button>
                  </AdminTableCell>
                  <AdminTableCell align="right">
                    <AdminTableActions>
                      {onStartProcessInVirtualHandset && (
                        <AdminIconButton
                          variant="success"
                          onClick={() => onStartProcessInVirtualHandset(p.id)}
                          title="Test in Virtual Handset"
                        >
                          <Play className="h-4 w-4" />
                        </AdminIconButton>
                      )}
                      <AdminIconButton onClick={() => setFlowInstall(p)} title="Screens and flow">
                        <Workflow className="h-4 w-4" />
                      </AdminIconButton>
                      <AdminIconButton onClick={() => setSettingsInstall(p)} title="Settings">
                        <Settings className="h-4 w-4" />
                      </AdminIconButton>
                      <AdminIconButton onClick={() => openRoles(p)} title="Roles">
                        <Shield className="h-4 w-4" />
                      </AdminIconButton>
                      <AdminIconButton onClick={() => setEditInstall({ ...p })} title="Edit">
                        <Pencil className="h-4 w-4" />
                      </AdminIconButton>
                      <AdminIconButton variant="danger" onClick={() => onDeleteInstall(p)} title="Delete">
                        <Trash2 className="h-4 w-4" />
                      </AdminIconButton>
                    </AdminTableActions>
                  </AdminTableCell>
                </tr>
              )
            })
          )}
        </tbody>
      </AdminTable>

      <Modal
        isOpen={!!flowInstall}
        onClose={() => setFlowInstall(null)}
        title={flowInstall ? `Screens and flow: ${flowInstall.display_name}` : ''}
        subtitle="Read from the process script. Text edits are saved to the script and apply from the next launch."
        maxWidth="max-w-7xl"
        maxHeight="max-h-[95vh]"
      >
        {flowInstall && (
          <Suspense fallback={<div className="p-8 text-center text-sm text-slate-500">Loading…</div>}>
            <HandsetProcessFlow
              processId={flowInstall.process_id}
              installId={flowInstall.id}
              appsOnProcess={installs.filter(install => install.process_id === flowInstall.process_id).length}
              onForked={forked => {
                setFlowInstall(forked)
                void loadData(true)
              }}
            />
          </Suspense>
        )}
      </Modal>

      {/* Install process modal */}
      <Modal
        isOpen={isCreating}
        onClose={() => setIsCreating(false)}
        title="Install App"
        subtitle="Add a process to the handset menu"
        footer={
          <>
            <button
              onClick={() => setIsCreating(false)}
              className="px-4 py-2 text-slate-600 font-medium hover:text-slate-800 transition-colors"
            >
              Cancel
            </button>
            <button
              onClick={onCreateInstall}
              className="px-8 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl font-bold shadow-md"
            >
              Install
            </button>
          </>
        }
      >
        <div className="space-y-4">
          <div className="space-y-1.5">
            <label className="text-xs font-bold text-slate-500 uppercase px-1">Process</label>
            <select
              className="w-full px-4 py-2 border border-slate-200 rounded-xl outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 transition-all"
              value={createProcessId}
              onChange={e => setCreateProcessId(e.target.value ? parseInt(e.target.value, 10) : '')}
            >
              <option value="">Select a process…</option>
              {processes.map(p => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </div>
          <div className="space-y-1.5">
            <label className="text-xs font-bold text-slate-500 uppercase px-1">Button Name</label>
            <input
              type="text"
              className="w-full px-4 py-2 border border-slate-200 rounded-xl outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 font-mono text-xs transition-all"
              value={createDisplayName}
              onChange={e => setCreateDisplayName(e.target.value)}
              placeholder="e.g. Receive Purchase Order"
            />
          </div>
          <div className="space-y-1.5">
            <label className="text-xs font-bold text-slate-500 uppercase px-1">Category</label>
            <select
              className="w-full px-4 py-2 border border-slate-200 rounded-xl outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 transition-all bg-white"
              value={createCategory}
              onChange={e => setCreateCategory(e.target.value)}
            >
              <option value="">-- None --</option>
              {categories.map(category => (
                <option key={category.id} value={category.name}>
                  {category.name}
                </option>
              ))}
              {createCategory && !categories.some(category => category.name === createCategory) ? (
                <option value={createCategory}>{createCategory}</option>
              ) : null}
            </select>
          </div>
          <div className="space-y-1.5">
            <label className="text-xs font-bold text-slate-500 uppercase px-1">Menu Path (optional)</label>
            <input
              type="text"
              className="w-full px-4 py-2 border border-slate-200 rounded-xl outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 resize-none transition-all"
              value={createMenuPath}
              onChange={e => setCreateMenuPath(e.target.value)}
              placeholder="e.g. Inbound/1. Receiving/Receive"
            />
          </div>
          <div className="flex items-center gap-2">
            <input
              id="install-active"
              type="checkbox"
              checked={createActive}
              onChange={e => setCreateActive(e.target.checked)}
            />
            <label htmlFor="install-active" className="text-sm text-slate-600">
              Active immediately
            </label>
          </div>
        </div>
      </Modal>

      {/* Settings Modal */}
      <Modal
        isOpen={!!settingsInstall}
        onClose={() => setSettingsInstall(null)}
        title="App Settings"
        subtitle={settingsInstall?.display_name}
        footer={
          <>
            <button
              onClick={refreshInstallSettings}
              disabled={settingsRefreshing}
              className={cls(
                'px-4 py-2 border rounded-xl text-slate-600 font-medium transition-colors',
                settingsRefreshing
                  ? 'bg-slate-100 border-slate-200 cursor-not-allowed'
                  : 'bg-white border-slate-200 hover:text-slate-800 hover:border-slate-300'
              )}
            >
              <span className="inline-flex items-center gap-2">
                <RefreshCw className={cls('h-4 w-4', settingsRefreshing && 'animate-spin')} />
                Refresh From Script
              </span>
            </button>
            <button
              onClick={resetInstallSettingsToDefaults}
              disabled={settingsResetting}
              className={cls(
                'px-4 py-2 border rounded-xl text-slate-600 font-medium transition-colors',
                settingsResetting
                  ? 'bg-slate-100 border-slate-200 cursor-not-allowed'
                  : 'bg-white border-slate-200 hover:text-slate-800 hover:border-slate-300'
              )}
            >
              <span className="inline-flex items-center gap-2">
                {settingsResetting ? 'Resetting…' : 'Reset Defaults'}
              </span>
            </button>
            <button
              onClick={() => setSettingsInstall(null)}
              className="px-4 py-2 text-slate-600 font-medium hover:text-slate-800 transition-colors"
            >
              Cancel
            </button>
            <button
              onClick={() => setSettingsInstall(null)}
              className="px-6 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl font-bold shadow-md transition-all"
            >
              Close
            </button>
          </>
        }
      >
        {!settingsInstall?.settings || Object.keys(settingsInstall.settings).length === 0 ? (
          <div className="text-center py-12 text-slate-400">
            <div className="bg-slate-100 h-16 w-16 rounded-full flex items-center justify-center mx-auto mb-4">
              <Info className="h-8 w-8 text-slate-400" />
            </div>
            <h4 className="font-semibold text-slate-800">No settings available</h4>
          </div>
        ) : (
          <div className="space-y-6">
            {groupedSettings.map(group => (
              <div key={group.id} className="space-y-4">
                {group.title ? (
                  <div className="flex items-center gap-3">
                    <h4 className="text-xs font-bold uppercase tracking-[0.18em] text-slate-500">{group.title}</h4>
                    <div className="h-px flex-1 bg-slate-200" />
                  </div>
                ) : null}
                <div className="space-y-4">
                  {group.items.map(({ key, setting }) => {
                    const rawOptions = Array.isArray(setting.options)
                      ? setting.options.map((opt: any) => String(opt))
                      : []
                    const hasDropdownOptions = setting.type === 'String' && rawOptions.length > 0
                    const selectedValue = String(setting.value ?? setting.default ?? '')
                    const dropdownOptions = rawOptions.includes(selectedValue)
                      ? rawOptions
                      : selectedValue
                        ? [selectedValue, ...rawOptions]
                        : rawOptions

                    return (
                      <div key={key} className="space-y-2 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
                        <div className="flex items-center justify-between gap-3">
                          <label className="text-sm font-semibold text-slate-700">{key}</label>
                          <span className="text-[10px] uppercase font-bold text-slate-400 px-1.5 py-0.5 border rounded">
                            {setting.type}
                          </span>
                        </div>
                        {hasDropdownOptions ? (
                          <select
                            value={selectedValue}
                            onChange={e => updateSettingValue(key, e.target.value)}
                            className="w-full px-4 py-2 border border-slate-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 transition-all bg-white"
                          >
                            {dropdownOptions.map((opt: string) => (
                              <option key={opt} value={opt}>
                                {opt}
                              </option>
                            ))}
                          </select>
                        ) : setting.type === 'Boolean' ? (
                          <div className="flex gap-4">
                            {[true, false].map(val => (
                              <button
                                key={String(val)}
                                onClick={() => updateSettingValue(key, val)}
                                className={cls(
                                  'flex-1 py-2 px-4 rounded-xl border text-sm font-medium transition-all',
                                  setting.value === val
                                    ? 'bg-indigo-50 border-indigo-200 text-indigo-700 shadow-sm'
                                    : 'bg-white border-slate-200 text-slate-600 hover:bg-slate-50'
                                )}
                              >
                                {val ? 'Yes' : 'No'}
                              </button>
                            ))}
                          </div>
                        ) : setting.type === 'Integer' ? (
                          <input
                            type="number"
                            value={setting.value ?? setting.default}
                            onChange={e => updateSettingValue(key, parseInt(e.target.value) || 0)}
                            className="w-full px-4 py-2 border border-slate-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 transition-all"
                          />
                        ) : (
                          <input
                            type="text"
                            value={setting.value ?? setting.default}
                            onChange={e => updateSettingValue(key, e.target.value)}
                            className="w-full px-4 py-2 border border-slate-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 transition-all"
                          />
                        )}
                        {setting.description ? (
                          <p className="text-xs text-slate-500 italic leading-relaxed">{setting.description}</p>
                        ) : null}
                      </div>
                    )
                  })}
                </div>
              </div>
            ))}
          </div>
        )}
      </Modal>

      {/* Roles Modal */}
      <Modal
        isOpen={!!rolesInstall}
        onClose={() => setRolesInstall(null)}
        title="Permissions"
        footer={
          <>
            <button
              onClick={() => setRolesInstall(null)}
              className="px-4 py-2 text-slate-600 font-medium hover:text-slate-800 transition-colors"
            >
              Cancel
            </button>
            <button
              onClick={saveRoles}
              className="px-6 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl font-bold shadow-md"
            >
              Save Changes
            </button>
          </>
        }
      >
        {rolesLoading ? (
          <div className="py-12 text-center text-slate-400 animate-pulse font-medium">Loading roles…</div>
        ) : (
          <div className="space-y-2">
            {roles.map(role => {
              const active = assignedRoleIds.includes(role.id)
              return (
                <label
                  key={role.id}
                  className={cls(
                    'flex items-center justify-between p-4 rounded-xl border transition-all cursor-pointer',
                    active
                      ? 'bg-white border-indigo-200 shadow-sm ring-1 ring-indigo-50'
                      : 'bg-white border-slate-100 hover:border-slate-300'
                  )}
                >
                  <div className="flex items-center gap-3">
                    <div
                      className={cls(
                        'h-8 w-8 rounded-lg flex items-center justify-center',
                        active ? 'bg-indigo-50 text-indigo-600' : 'bg-slate-50 text-slate-400'
                      )}
                    >
                      <Shield className="h-4 w-4" />
                    </div>
                    <span className="font-semibold text-slate-700 text-sm">{roleDisplayName(role.name)}</span>
                  </div>
                  <input
                    type="checkbox"
                    className="w-5 h-5 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500 transition-all"
                    checked={active}
                    onChange={e => {
                      const newIds = e.target.checked
                        ? [...assignedRoleIds, role.id]
                        : assignedRoleIds.filter(id => id !== role.id)
                      setAssignedRoleIds(newIds)
                    }}
                  />
                </label>
              )
            })}
          </div>
        )}
      </Modal>

      {/* Info Edit Modal */}
      <Modal
        isOpen={!!editInstall}
        onClose={() => setEditInstall(null)}
        title="App Details"
        footer={
          <>
            <button
              type="button"
              onClick={() => setEditInstall(null)}
              className="px-4 py-2 text-slate-600 font-medium hover:text-slate-800 transition-colors"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={e => onSaveInstallDetails(e as any)}
              className="px-8 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl font-bold shadow-md"
            >
              Update
            </button>
          </>
        }
      >
        {editInstall && (
          <form onSubmit={onSaveInstallDetails} className="space-y-4">
            <div className="space-y-1.5">
              <label className="text-xs font-bold text-slate-500 uppercase px-1">Button Name</label>
              <input
                type="text"
                required
                className="w-full px-4 py-2 border border-slate-200 rounded-xl outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 transition-all"
                value={editInstall.display_name}
                onChange={e => setEditInstall({ ...editInstall, display_name: e.target.value })}
              />
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-bold text-slate-500 uppercase px-1">Menu Path</label>
              <input
                type="text"
                className="w-full px-4 py-2 border border-slate-200 rounded-xl outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 font-mono text-xs transition-all"
                placeholder="e.g. Inbound/1. Receive/Receive"
                value={editInstall.menu_path || ''}
                onChange={e => setEditInstall({ ...editInstall, menu_path: e.target.value })}
              />
              <p className="text-[10px] text-slate-400 px-1 italic">Menu path controls folder placement.</p>
            </div>
            <div className="space-y-1.5">
              <label className="text-xs font-bold text-slate-500 uppercase px-1">Category</label>
              <select
                className="w-full px-4 py-2 border border-slate-200 rounded-xl outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 transition-all bg-white"
                value={editInstall.category || ''}
                onChange={e => setEditInstall({ ...editInstall, category: e.target.value || null })}
              >
                <option value="">-- None --</option>
                {categories.map(category => (
                  <option key={category.id} value={category.name}>
                    {category.name}
                  </option>
                ))}
                {editInstall.category && !categories.some(category => category.name === editInstall.category) ? (
                  <option value={editInstall.category}>{editInstall.category}</option>
                ) : null}
              </select>
            </div>
          </form>
        )}
      </Modal>

      <Modal
        isOpen={isDiscovering}
        onClose={() => setIsDiscovering(false)}
        title="Discover Processes"
        subtitle="Find handset scripts on disk that have not been imported yet"
        footer={
          <>
            <button
              onClick={loadDiscovery}
              disabled={discoveryLoading}
              className={cls(
                'px-4 py-2 border rounded-xl text-slate-600 font-medium transition-colors',
                discoveryLoading
                  ? 'bg-slate-100 border-slate-200 cursor-not-allowed'
                  : 'bg-white border-slate-200 hover:text-slate-800 hover:border-slate-300'
              )}
            >
              <span className="inline-flex items-center gap-2">
                <RefreshCw className={cls('h-4 w-4', discoveryLoading && 'animate-spin')} />
                Refresh
              </span>
            </button>
            <button
              onClick={() => setIsDiscovering(false)}
              className="px-4 py-2 text-slate-600 font-medium hover:text-slate-800 transition-colors"
            >
              Close
            </button>
          </>
        }
      >
        {discoveryLoading ? (
          <div className="py-12 text-center text-slate-400 animate-pulse font-medium">Scanning handset scripts…</div>
        ) : availableScripts.length === 0 ? (
          <div className="text-center py-12 text-slate-400">
            <div className="bg-slate-100 h-16 w-16 rounded-full flex items-center justify-center mx-auto mb-4">
              <FolderOpen className="h-8 w-8 text-slate-400" />
            </div>
            <h4 className="font-semibold text-slate-800">No new processes found</h4>
            <p className="text-sm text-slate-500 mt-1">Everything discovered on disk is already imported.</p>
          </div>
        ) : (
          <div className="space-y-3 max-h-[60vh] overflow-auto pr-1">
            {availableScripts
              .sort(
                (a, b) =>
                  (a.category || '').localeCompare(b.category || '', undefined, { numeric: true }) ||
                  a.name.localeCompare(b.name, undefined, { numeric: true })
              )
              .map(script => (
                <div key={script.script_location} className="border border-slate-200 rounded-2xl p-4 bg-white">
                  <div className="flex items-start justify-between gap-4">
                    <div className="space-y-1">
                      <div className="flex items-center gap-2 flex-wrap">
                        <h4 className="font-semibold text-slate-900">{script.name}</h4>
                        <span className="text-xs px-2 py-0.5 rounded-full bg-slate-100 text-slate-600">
                          {script.category || 'Uncategorised'}
                        </span>
                      </div>
                      {script.description ? <p className="text-sm text-slate-600">{script.description}</p> : null}
                      <p className="text-xs text-slate-500 font-mono">
                        {script.default_menu_path || script.handset_path || '-'}
                      </p>
                      <p className="text-[11px] text-slate-400 font-mono">{script.script_location}</p>
                    </div>
                    <button
                      onClick={() => importDiscoveredProcess(script)}
                      disabled={importingScriptLocation === script.script_location}
                      className={cls(
                        'px-4 py-2 rounded-xl text-sm font-medium transition-colors',
                        importingScriptLocation === script.script_location
                          ? 'bg-slate-100 text-slate-400 cursor-not-allowed'
                          : 'bg-indigo-600 hover:bg-indigo-700 text-white'
                      )}
                    >
                      {importingScriptLocation === script.script_location ? 'Importing…' : 'Import and Install'}
                    </button>
                  </div>
                </div>
              ))}
          </div>
        )}
      </Modal>
    </AdminPageShell>
  )
}
