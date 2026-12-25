import { alertDialog, confirmDialog } from '../lib/dialogs'
import React, { useEffect, useState, useMemo } from 'react'
import { Play, Pause, PlayCircle, Pencil, Trash2, Settings, Plus, RefreshCw, Info } from 'lucide-react'
import { Modal } from '../components/core/Modal'
import {
  AdminErrorBanner,
  AdminHeader,
  AdminIconButton,
  AdminPageShell,
  AdminPrimaryButton,
  AdminRefreshButton,
  AdminSearchInput,
  AdminSecondaryButton,
  AdminStatusPill,
  AdminTable,
  AdminTableActions,
  AdminTableCell,
  AdminTableHeadCell,
  AdminTableStateRow,
  cls,
} from '../components/admin/AdminLayout'
import {
  listSchedulerJobs,
  runSchedulerJob,
  pauseSchedulerJob,
  resumeSchedulerJob,
  deleteSchedulerJob,
  getSchedulerJobSettings,
  updateSchedulerJobSettings,
  discoverSchedulerTaskRegistry,
  syncSchedulerLibrary,
  addSchedulerJob,
  updateSchedulerJob,
  getSchedulerTaskRegistry,
  type SchedulerJob,
  type SchedulerSettings,
  type SchedulerTaskMetadata,
} from '../lib/api'

export default function SchedulerManager() {
  const [jobs, setJobs] = useState<SchedulerJob[]>([])
  const [taskRegistry, setTaskRegistry] = useState<Record<string, SchedulerTaskMetadata>>({})
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [refreshing, setRefreshing] = useState(false)
  const [searchQuery, setSearchQuery] = useState('')

  // Modals state
  const [settingsJob, setSettingsJob] = useState<SchedulerJob | null>(null)
  const [settingsData, setSettingsData] = useState<SchedulerSettings | null>(null)
  const [settingsLoading, setSettingsLoading] = useState(false)
  const [settingsSaving, setSettingsLoadingSaving] = useState(false)

  const [editJob, setEditJob] = useState<SchedulerJob | null>(null)
  const [isNewJob, setIsNewJob] = useState(false)

  const loadJobs = async (silent = false) => {
    if (!silent) setLoading(true)
    try {
      const [jobsData, registryData] = await Promise.all([listSchedulerJobs(), getSchedulerTaskRegistry()])
      setJobs(jobsData)
      setTaskRegistry(registryData)
      setError(null)
    } catch (e: any) {
      setError(e?.message || 'Failed to load data')
    } finally {
      if (!silent) setLoading(false)
    }
  }

  useEffect(() => {
    loadJobs()
  }, [])

  const onRunJob = async (jobId: string) => {
    try {
      await runSchedulerJob(jobId)
    } catch (e: any) {
      void alertDialog(`Error running job: ${e.message}`)
    }
  }

  const onTogglePause = async (job: SchedulerJob) => {
    try {
      if (job.paused) {
        await resumeSchedulerJob(job.id)
      } else {
        await pauseSchedulerJob(job.id)
      }
      await loadJobs(true)
    } catch (e: any) {
      void alertDialog(`Error updating job: ${e.message}`)
    }
  }

  const onDeleteJob = async (jobId: string) => {
    if (!(await confirmDialog(`Are you sure you want to delete job "${jobId}"?`))) return
    try {
      await deleteSchedulerJob(jobId)
      await loadJobs(true)
    } catch (e: any) {
      void alertDialog(`Error deleting job: ${e.message}`)
    }
  }

  const onSyncLibrary = async () => {
    setRefreshing(true)
    try {
      const result = await syncSchedulerLibrary()
      await loadJobs(true)
      void alertDialog(result.message || 'Library sync complete!')
    } catch (e: any) {
      void alertDialog(`Error syncing library: ${e.message}`)
    } finally {
      setRefreshing(false)
    }
  }

  const openNewJobModal = async () => {
    setRefreshing(true)
    try {
      await discoverSchedulerTaskRegistry()
      await loadJobs(true)
    } catch (e: any) {
      void alertDialog(`Error refreshing task library: ${e.message}`)
    } finally {
      setRefreshing(false)
    }

    setIsNewJob(true)
    setEditJob({ id: '', func_ref: '', trigger: 'interval', seconds: 60, paused: false })
  }

  const openSettings = async (job: SchedulerJob) => {
    setSettingsJob(job)
    setSettingsLoading(true)
    try {
      const data = await getSchedulerJobSettings(job.id)
      setSettingsData(data)
    } catch (e: any) {
      void alertDialog(`Error loading settings: ${e.message}`)
      setSettingsJob(null)
    } finally {
      setSettingsLoading(false)
    }
  }

  const saveSettings = async () => {
    if (!settingsJob || !settingsData) return
    setSettingsLoadingSaving(true)
    try {
      await updateSchedulerJobSettings(settingsJob.id, settingsData)
      setSettingsJob(null)
      setSettingsData(null)
    } catch (e: any) {
      void alertDialog(`Error saving settings: ${e.message}`)
    } finally {
      setSettingsLoadingSaving(false)
    }
  }

  const updateSettingValue = (key: string, value: any) => {
    if (!settingsData) return
    setSettingsData({
      ...settingsData,
      [key]: { ...settingsData[key], value },
    })
  }

  const visibleJobs = useMemo(() => {
    const q = searchQuery.trim().toLowerCase()
    return jobs.filter(job => {
      if (!q) return true
      const taskMetadata = Object.values(taskRegistry).find(m => m.func_ref === job.func_ref)
      return (
        job.id.toLowerCase().includes(q) ||
        job.func_ref.toLowerCase().includes(q) ||
        (taskMetadata?.description || '').toLowerCase().includes(q)
      )
    })
  }, [jobs, searchQuery, taskRegistry])

  return (
    <AdminPageShell embedded>
      <AdminHeader
        title="Scheduler"
        actions={
          <>
            <AdminSearchInput value={searchQuery} onChange={setSearchQuery} placeholder="Search jobs..." />
            <AdminRefreshButton onClick={() => loadJobs()} disabled={refreshing || loading} />
            <AdminSecondaryButton onClick={onSyncLibrary} disabled={refreshing}>
              <RefreshCw className={cls('h-4 w-4', refreshing && 'animate-spin')} />
              Sync Library
            </AdminSecondaryButton>
            <AdminPrimaryButton onClick={openNewJobModal} disabled={refreshing}>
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
            <AdminTableHeadCell>Job ID</AdminTableHeadCell>
            <AdminTableHeadCell>Description</AdminTableHeadCell>
            <AdminTableHeadCell>Trigger</AdminTableHeadCell>
            <AdminTableHeadCell>Status</AdminTableHeadCell>
            <AdminTableHeadCell align="right">Actions</AdminTableHeadCell>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-200">
          {loading ? (
            <AdminTableStateRow colSpan={5}>Loading scheduler jobs...</AdminTableStateRow>
          ) : error ? (
            <AdminTableStateRow colSpan={5}>Scheduler data unavailable. Refresh to try again.</AdminTableStateRow>
          ) : jobs.length === 0 ? (
            <AdminTableStateRow colSpan={5}>No scheduled jobs</AdminTableStateRow>
          ) : visibleJobs.length === 0 ? (
            <AdminTableStateRow colSpan={5}>No matching jobs</AdminTableStateRow>
          ) : (
            visibleJobs.map(job => {
              const taskMetadata = Object.values(taskRegistry).find(m => m.func_ref === job.func_ref)
              return (
                <tr key={job.id} className="hover:bg-slate-50 transition-colors">
                  <AdminTableCell tone="strong">{job.id}</AdminTableCell>
                  <AdminTableCell>{taskMetadata?.description || 'No description available'}</AdminTableCell>
                  <AdminTableCell nowrap>
                    {job.trigger === 'interval' ? `Every ${job.seconds}s` : job.trigger}
                  </AdminTableCell>
                  <AdminTableCell>
                    <AdminStatusPill active={!job.paused} inactiveLabel="Paused" />
                  </AdminTableCell>
                  <AdminTableCell align="right">
                    <AdminTableActions>
                      <AdminIconButton onClick={() => onRunJob(job.id)} title="Run now">
                        <PlayCircle className="h-4 w-4" />
                      </AdminIconButton>
                      <AdminIconButton onClick={() => openSettings(job)} title="Configuration settings">
                        <Settings className="h-4 w-4" />
                      </AdminIconButton>
                      <AdminIconButton
                        onClick={() => {
                          setIsNewJob(false)
                          setEditJob({ ...job })
                        }}
                        title="Edit timing"
                      >
                        <Pencil className="h-4 w-4" />
                      </AdminIconButton>
                      <AdminIconButton
                        variant={job.paused ? 'success' : 'default'}
                        onClick={() => onTogglePause(job)}
                        title={job.paused ? 'Resume' : 'Pause'}
                      >
                        {job.paused ? <Play className="h-4 w-4" /> : <Pause className="h-4 w-4" />}
                      </AdminIconButton>
                      <AdminIconButton variant="danger" onClick={() => onDeleteJob(job.id)} title="Delete job">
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

      {/* Settings Modal */}
      <Modal
        isOpen={!!settingsJob}
        onClose={() => setSettingsJob(null)}
        title="Job Settings"
        subtitle={settingsJob?.id}
        footer={
          <>
            <button
              onClick={() => setSettingsJob(null)}
              className="px-4 py-2 text-slate-600 font-medium hover:text-slate-800 transition-colors"
            >
              Cancel
            </button>
            <button
              onClick={saveSettings}
              disabled={settingsSaving || !settingsData || Object.keys(settingsData).length === 0}
              className="px-6 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl font-medium transition-colors shadow-sm disabled:opacity-50 flex items-center gap-2"
            >
              {settingsSaving && <RefreshCw className="h-4 w-4 animate-spin" />}
              Save Changes
            </button>
          </>
        }
      >
        {settingsLoading ? (
          <div className="py-12 text-center text-slate-500 flex flex-col items-center gap-3">
            <RefreshCw className="h-8 w-8 animate-spin text-indigo-600" />
            Loading configuration…
          </div>
        ) : !settingsData || Object.keys(settingsData).length === 0 ? (
          <div className="py-12 text-center">
            <div className="bg-slate-50 h-16 w-16 rounded-full flex items-center justify-center mx-auto mb-4">
              <Info className="h-8 w-8 text-slate-400" />
            </div>
            <h4 className="font-semibold text-slate-800">No configurable settings found</h4>
            <p className="text-slate-500 text-sm mt-2 max-w-sm mx-auto">
              Settings are automatically created when the job runs and uses the <code>config.get()</code> method.
            </p>
          </div>
        ) : (
          <div className="space-y-6">
            {Object.entries(settingsData).map(([key, setting]) => (
              <div key={key} className="space-y-2">
                <div className="flex items-center justify-between">
                  <label className="text-sm font-semibold text-slate-700">{key}</label>
                  <span className="text-[10px] uppercase font-bold text-slate-400 px-1.5 py-0.5 border rounded">
                    {setting.type}
                  </span>
                </div>
                {Array.isArray(setting.options) && setting.options.length > 0 ? (
                  <select
                    value={setting.value ?? ''}
                    onChange={e => updateSettingValue(key, e.target.value)}
                    className="w-full px-4 py-2 border border-slate-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 transition-all bg-white"
                  >
                    {setting.options.map(option => (
                      <option key={option} value={option}>
                        {option}
                      </option>
                    ))}
                  </select>
                ) : setting.type === 'Boolean' ? (
                  <div className="flex items-center gap-4">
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
                    value={setting.value}
                    onChange={e => updateSettingValue(key, parseInt(e.target.value) || 0)}
                    className="w-full px-4 py-2 border border-slate-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 transition-all"
                  />
                ) : (
                  <input
                    type="text"
                    value={setting.value}
                    onChange={e => updateSettingValue(key, e.target.value)}
                    className="w-full px-4 py-2 border border-slate-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 transition-all"
                  />
                )}
                {setting.description && <p className="text-xs text-slate-500 italic">{setting.description}</p>}
              </div>
            ))}
          </div>
        )}
      </Modal>

      {/* Edit/New Job Modal */}
      <Modal
        isOpen={!!editJob}
        onClose={() => setEditJob(null)}
        title={isNewJob ? 'Schedule New Job' : 'Edit Job Timing'}
        footer={
          <>
            <button
              onClick={() => setEditJob(null)}
              className="px-4 py-2 text-slate-600 font-medium hover:text-slate-800 transition-colors"
            >
              Cancel
            </button>
            <button
              onClick={async () => {
                if (!editJob) return
                try {
                  if (isNewJob) {
                    await addSchedulerJob({
                      id: editJob.id,
                      func: editJob.func_ref,
                      trigger: editJob.trigger,
                      seconds: editJob.seconds,
                    })
                  } else {
                    await updateSchedulerJob(editJob.id, {
                      seconds: editJob.seconds,
                      trigger: editJob.trigger,
                    })
                  }
                  setEditJob(null)
                  await loadJobs(true)
                } catch (e: any) {
                  void alertDialog(`Error saving job: ${e.message}`)
                }
              }}
              disabled={!editJob?.id || (isNewJob && !editJob?.func_ref)}
              className="px-6 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl font-medium transition-colors shadow-sm disabled:opacity-50"
            >
              {isNewJob ? 'Create Job' : 'Save Changes'}
            </button>
          </>
        }
      >
        {editJob && (
          <div className="space-y-4">
            <div className="space-y-1.5">
              <label className="text-xs font-bold text-slate-500 uppercase">Job Name (ID)</label>
              <input
                type="text"
                disabled={!isNewJob}
                value={editJob.id}
                onChange={e => setEditJob({ ...editJob, id: e.target.value })}
                placeholder="e.g. Daily Cleanup"
                className="w-full px-4 py-2 border border-slate-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 transition-all disabled:bg-slate-50 disabled:text-slate-500"
              />
            </div>
            {isNewJob && (
              <div className="space-y-1.5">
                <label className="text-xs font-bold text-slate-500 uppercase">Function Reference</label>
                <select
                  value={editJob.func_ref}
                  onChange={e => {
                    const funcRef = e.target.value
                    const uiName = Object.keys(taskRegistry).find(key => taskRegistry[key].func_ref === funcRef)
                    setEditJob({ ...editJob, func_ref: funcRef, id: editJob.id || uiName || '' })
                  }}
                  className="w-full px-4 py-2 border border-slate-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 transition-all bg-white"
                >
                  <option value="">Select a task...</option>
                  {Object.entries(taskRegistry).map(([uiName, meta]) => (
                    <option key={meta.func_ref} value={meta.func_ref}>
                      {uiName}
                    </option>
                  ))}
                </select>
                {editJob.func_ref &&
                  taskRegistry[Object.keys(taskRegistry).find(k => taskRegistry[k].func_ref === editJob.func_ref) || '']
                    ?.description && (
                    <p className="text-[10px] text-slate-500 mt-1 bg-slate-50 p-2 rounded-lg border border-slate-100 italic">
                      {
                        taskRegistry[
                          Object.keys(taskRegistry).find(k => taskRegistry[k].func_ref === editJob.func_ref) || ''
                        ]?.description
                      }
                    </p>
                  )}
              </div>
            )}
            <div className="grid grid-cols-2 gap-4">
              <div className="space-y-1.5">
                <label className="text-xs font-bold text-slate-500 uppercase">Trigger Type</label>
                <select
                  value={editJob.trigger}
                  onChange={e => setEditJob({ ...editJob, trigger: e.target.value })}
                  className="w-full px-4 py-2 border border-slate-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 transition-all bg-white"
                >
                  <option value="interval">Interval</option>
                  {editJob.trigger !== 'interval' && (
                    <option value={editJob.trigger} disabled>
                      {editJob.trigger}
                    </option>
                  )}
                </select>
              </div>
              <div className="space-y-1.5">
                <label className="text-xs font-bold text-slate-500 uppercase">Interval (Seconds)</label>
                <input
                  type="number"
                  value={editJob.seconds || ''}
                  onChange={e => setEditJob({ ...editJob, seconds: parseInt(e.target.value) || 0 })}
                  placeholder="60"
                  className="w-full px-4 py-2 border border-slate-200 rounded-xl focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 transition-all"
                />
              </div>
            </div>
          </div>
        )}
      </Modal>
    </AdminPageShell>
  )
}
