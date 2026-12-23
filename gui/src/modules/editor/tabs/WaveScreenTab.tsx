import React, { useState } from 'react'

type WaveScreenTabProps = {
  config: any
  onUpdateConfig: (updater: (config: any) => void) => void
}

type SubTabKey = 'display' | 'columns' | 'behavior' | 'transitions'

export default function WaveScreenTab({ config, onUpdateConfig }: WaveScreenTabProps) {
  const [activeSubTab, setActiveSubTab] = useState<SubTabKey>('display')
  const waveConfig = config?.wave_config || {}
  const waveProcess = waveConfig.wave_process || {}

  const handleUpdateSetting = (key: string, value: any) => {
    onUpdateConfig(cfg => {
      cfg.wave_config = cfg.wave_config || {}
      cfg.wave_config[key] = value
    })
  }

  const handleUpdateProcessSetting = (key: string, value: any) => {
    onUpdateConfig(cfg => {
      cfg.wave_config = cfg.wave_config || {}
      cfg.wave_config.wave_process = cfg.wave_config.wave_process || {}
      cfg.wave_config.wave_process[key] = value
    })
  }

  const subTabs = [
    { key: 'display' as const, label: 'Display Options' },
    { key: 'columns' as const, label: 'Table Columns' },
    { key: 'behavior' as const, label: 'Behavior' },
    { key: 'transitions' as const, label: 'Wave Process' },
  ]

  return (
    <div className="space-y-4">
      <div>
        <h3 className="text-lg font-semibold text-slate-800 mb-2">Wave Screen Configuration</h3>
        <p className="text-sm text-slate-600">
          Configure the behavior and display options for the Wave Order Selection screen.
        </p>
      </div>

      {/* Sub-tabs */}
      <div className="border-b border-slate-200">
        <div className="flex gap-1">
          {subTabs.map(tab => (
            <button
              key={tab.key}
              className={`px-4 py-2 text-sm font-medium border-b-2 transition-colors ${
                activeSubTab === tab.key
                  ? 'border-indigo-600 text-indigo-600'
                  : 'border-transparent text-slate-600 hover:text-slate-800 hover:border-slate-300'
              }`}
              onClick={() => setActiveSubTab(tab.key)}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      {/* Sub-tab content */}
      <div className="py-2">
        {/* Display Options */}
        {activeSubTab === 'display' && (
          <div className="space-y-4">
            <div>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={waveConfig.show_profile_info !== false}
                  onChange={e => handleUpdateSetting('show_profile_info', e.target.checked)}
                  className="rounded"
                />
                <span className="text-sm text-slate-700">Show wave profile information</span>
              </label>
              <p className="text-xs text-slate-500 mt-1 ml-6">Display the wave profile name in the header</p>
            </div>

            <div>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={waveConfig.show_current_orders !== false}
                  onChange={e => handleUpdateSetting('show_current_orders', e.target.checked)}
                  className="rounded"
                />
                <span className="text-sm text-slate-700">Show current order count</span>
              </label>
              <p className="text-xs text-slate-500 mt-1 ml-6">Display the number of orders currently in the wave</p>
            </div>

            <div>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={waveConfig.enable_search !== false}
                  onChange={e => handleUpdateSetting('enable_search', e.target.checked)}
                  className="rounded"
                />
                <span className="text-sm text-slate-700">Enable order search</span>
              </label>
              <p className="text-xs text-slate-500 mt-1 ml-6">Allow users to search/filter available orders</p>
            </div>

            <div>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={waveConfig.enable_select_all !== false}
                  onChange={e => handleUpdateSetting('enable_select_all', e.target.checked)}
                  className="rounded"
                />
                <span className="text-sm text-slate-700">Enable select all checkbox</span>
              </label>
              <p className="text-xs text-slate-500 mt-1 ml-6">
                Show a "Select All" button to quickly select all visible orders
              </p>
            </div>
          </div>
        )}

        {/* Table Columns */}
        {activeSubTab === 'columns' && (
          <div className="space-y-4">
            <p className="text-sm text-slate-600">Select which columns to display in the available orders table.</p>
            <div className="space-y-2">
              {[
                { key: 'order_id', label: 'Order ID', default: true },
                { key: 'customer', label: 'Customer', default: true },
                { key: 'order_type', label: 'Order Type', default: true },
                { key: 'line_count', label: 'Line Count', default: true },
                { key: 'total_units', label: 'Total Units', default: true },
                { key: 'ship_by_date', label: 'Ship By Date', default: true },
                { key: 'creation_date', label: 'Creation Date', default: false },
                { key: 'picked_pct', label: 'Picked %', default: false },
              ].map(column => {
                const visibleColumns = waveConfig.visible_columns || []
                const isVisible = visibleColumns.length > 0 ? visibleColumns.includes(column.key) : column.default

                return (
                  <label key={column.key} className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={isVisible}
                      onChange={e => {
                        onUpdateConfig(cfg => {
                          cfg.wave_config = cfg.wave_config || {}
                          const current = cfg.wave_config.visible_columns || []
                          if (e.target.checked) {
                            if (!current.includes(column.key)) {
                              cfg.wave_config.visible_columns = [...current, column.key]
                            }
                          } else {
                            cfg.wave_config.visible_columns = current.filter((c: string) => c !== column.key)
                          }
                        })
                      }}
                      className="rounded"
                    />
                    <span className="text-sm text-slate-700">{column.label}</span>
                  </label>
                )
              })}
            </div>
          </div>
        )}

        {/* Behavior Settings */}
        {activeSubTab === 'behavior' && (
          <div className="space-y-4">
            <div>
              <label className="block text-sm text-slate-700 mb-1">Allowed wave statuses for adding orders</label>
              <input
                type="text"
                value={waveConfig.allowed_statuses || ''}
                onChange={e => handleUpdateSetting('allowed_statuses', e.target.value)}
                placeholder="e.g., Planning, Open, Ready"
                className="border rounded px-3 py-1.5 w-full"
              />
              <p className="text-xs text-slate-500 mt-1">
                Comma-separated list of wave statuses that allow adding orders. Leave empty to allow all statuses. Wave
                will be locked if status is not in this list.
              </p>
            </div>

            <div>
              <label className="block text-sm text-slate-700 mb-1">Allowed wave statuses for removing orders</label>
              <input
                type="text"
                value={waveConfig.allowed_remove_statuses || ''}
                onChange={e => handleUpdateSetting('allowed_remove_statuses', e.target.value)}
                placeholder="e.g., CREATED, ALLOCATING, READY"
                className="border rounded px-3 py-1.5 w-full"
              />
              <p className="text-xs text-slate-500 mt-1">
                Comma-separated list of wave statuses that allow removing orders. Leave empty to allow all statuses
                except released or cancelled waves (always blocked server-side).
              </p>
            </div>

            <div>
              <label className="block text-sm text-slate-700 mb-1">Deallocate stock when removing orders</label>
              <select
                value={waveConfig.deallocate_on_remove || 'ask'}
                onChange={e => handleUpdateSetting('deallocate_on_remove', e.target.value)}
                className="border rounded px-3 py-1.5 w-full max-w-xs"
              >
                <option value="ask">Ask the user each time</option>
                <option value="always">Always deallocate</option>
                <option value="never">Never deallocate (drop wave link only)</option>
              </select>
              <p className="text-xs text-slate-500 mt-1">
                When deallocating, active allocations are released and pending allocation queue rows are removed.
              </p>
            </div>

            <div>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={waveConfig.confirm_before_remove !== false}
                  onChange={e => handleUpdateSetting('confirm_before_remove', e.target.checked)}
                  className="rounded"
                />
                <span className="text-sm text-slate-700">Require confirmation before removing orders</span>
              </label>
            </div>

            <div>
              <label className="block text-sm text-slate-700 mb-1">Default selection mode</label>
              <select
                value={waveConfig.default_selection_mode || 'manual'}
                onChange={e => handleUpdateSetting('default_selection_mode', e.target.value)}
                className="border rounded px-3 py-1.5 w-full max-w-xs"
              >
                <option value="manual">Manual selection</option>
                <option value="auto_select_all">Auto-select all orders</option>
                <option value="auto_select_top">Auto-select top N orders</option>
              </select>
              <p className="text-xs text-slate-500 mt-1">
                Choose how orders should be selected by default when the page loads
              </p>
            </div>

            {waveConfig.default_selection_mode === 'auto_select_top' && (
              <div>
                <label className="block text-sm text-slate-700 mb-1">Number of orders to auto-select</label>
                <input
                  type="number"
                  min="1"
                  max="100"
                  value={waveConfig.auto_select_count || 10}
                  onChange={e => handleUpdateSetting('auto_select_count', parseInt(e.target.value) || 10)}
                  className="border rounded px-3 py-1.5 w-32"
                />
              </div>
            )}

            <div>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={waveConfig.confirm_before_add !== false}
                  onChange={e => handleUpdateSetting('confirm_before_add', e.target.checked)}
                  className="rounded"
                />
                <span className="text-sm text-slate-700">Require confirmation before adding orders</span>
              </label>
              <p className="text-xs text-slate-500 mt-1 ml-6">
                Show a confirmation dialog before adding orders to the wave
              </p>
            </div>

            <div>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={waveConfig.reload_after_add !== false}
                  onChange={e => handleUpdateSetting('reload_after_add', e.target.checked)}
                  className="rounded"
                />
                <span className="text-sm text-slate-700">Reload page after adding orders</span>
              </label>
              <p className="text-xs text-slate-500 mt-1 ml-6">
                Automatically refresh the page after orders are successfully added
              </p>
            </div>
          </div>
        )}

        {/* Wave Process */}
        {activeSubTab === 'transitions' && (
          <div className="space-y-4">
            <div className="grid gap-4 lg:grid-cols-3">
              <div className="border rounded-lg p-4 space-y-3 bg-slate-50">
                <div className="text-sm font-medium text-slate-700">Allocation Queue</div>
                <select
                  value={waveProcess.allocation_queue_mode || 'manual'}
                  onChange={e => handleUpdateProcessSetting('allocation_queue_mode', e.target.value)}
                  className="border rounded px-2 py-1.5 text-sm w-full"
                >
                  <option value="manual">Manual button</option>
                  <option value="after_orders_added">After orders are added</option>
                  <option value="disabled">Disabled</option>
                </select>
                <input
                  type="text"
                  value={waveProcess.allocation_statuses || 'CREATED'}
                  onChange={e => handleUpdateProcessSetting('allocation_statuses', e.target.value)}
                  placeholder="CREATED"
                  className="border rounded px-2 py-1.5 text-sm w-full"
                />
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={waveProcess.confirm_allocation !== false}
                    onChange={e => handleUpdateProcessSetting('confirm_allocation', e.target.checked)}
                    className="rounded"
                  />
                  <span className="text-xs text-slate-700">Confirm manual queueing</span>
                </label>
              </div>

              <div className="border rounded-lg p-4 space-y-3 bg-slate-50">
                <div className="text-sm font-medium text-slate-700">Clustering Request</div>
                <select
                  value={waveProcess.clustering_mode || 'manual'}
                  onChange={e => handleUpdateProcessSetting('clustering_mode', e.target.value)}
                  className="border rounded px-2 py-1.5 text-sm w-full"
                >
                  <option value="manual">Manual button</option>
                  <option value="auto_when_allocated">Auto when allocated</option>
                  <option value="disabled">Disabled</option>
                </select>
                <input
                  type="text"
                  value={waveProcess.clustering_statuses || 'ALLOCATED'}
                  onChange={e => handleUpdateProcessSetting('clustering_statuses', e.target.value)}
                  placeholder="ALLOCATED"
                  className="border rounded px-2 py-1.5 text-sm w-full"
                />
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={waveProcess.confirm_clustering !== false}
                    onChange={e => handleUpdateProcessSetting('confirm_clustering', e.target.checked)}
                    className="rounded"
                  />
                  <span className="text-xs text-slate-700">Confirm manual request</span>
                </label>
              </div>

              <div className="border rounded-lg p-4 space-y-3 bg-slate-50">
                <div className="text-sm font-medium text-slate-700">Release</div>
                <select
                  value={waveProcess.release_mode || 'manual'}
                  onChange={e => handleUpdateProcessSetting('release_mode', e.target.value)}
                  className="border rounded px-2 py-1.5 text-sm w-full"
                >
                  <option value="manual">Manual button</option>
                  <option value="auto_when_ready">Auto when ready</option>
                  <option value="disabled">Disabled</option>
                </select>
                <input
                  type="text"
                  value={waveProcess.release_statuses || 'READY'}
                  onChange={e => handleUpdateProcessSetting('release_statuses', e.target.value)}
                  placeholder="READY"
                  className="border rounded px-2 py-1.5 text-sm w-full"
                />
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={waveProcess.confirm_release !== false}
                    onChange={e => handleUpdateProcessSetting('confirm_release', e.target.checked)}
                    className="rounded"
                  />
                  <span className="text-xs text-slate-700">Confirm manual release</span>
                </label>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
