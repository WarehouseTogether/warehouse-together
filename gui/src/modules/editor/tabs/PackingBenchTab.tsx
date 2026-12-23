import React, { useState } from 'react'
import { Info } from 'lucide-react'

type PackingBenchTabProps = {
  config: any
  onUpdateConfig: (updater: (config: any) => void) => void
}

type SubTabKey = 'setup' | 'carton_packing' | 'mixed_tote_packing' | 'printing'

export default function PackingBenchTab({ config, onUpdateConfig }: PackingBenchTabProps) {
  const [activeSubTab, setActiveSubTab] = useState<SubTabKey>('setup')
  const packingConfig = config?.packing_config || {}

  const handleUpdate = (path: string[], value: any) => {
    onUpdateConfig(cfg => {
      // Initialize with required defaults if not exists
      if (!cfg.packing_config) {
        cfg.packing_config = {
          version: 1,
          context: { printer: { mode: 'none' } },
          source: {
            scan_target: 'container',
            prompt: 'Scan tote to pack',
            allowed_container_type_ids: [],
            allow_null_container_type: true,
            require_not_empty: true,
          },
          requirements: { derive_from: 'inventory_allocations', group_lines_by: 'product' },
          cartons: {
            enabled: true,
            multi_carton: true,
            carton_id: { mode: 'sequence_or_scan', allow_manual_entry: false },
            carton_type: {
              required: false,
              selection_mode: 'fixed',
              allowed_type_ids: ['carton'],
              default_type_id: 'carton',
            },
            weight: { mode: 'none' },
          },
          confirmation: { mode: 'auto_full', qty: { mode: 'auto', allow_partial: true, allow_overpack: false } },
          movement: {
            pack_to_location_id: '',
            api: { move_loose: '/api/move/move-loose', move_container: '/api/containers/movements' },
          },
          post_carton_close: {
            destination: { mode: 'confirm_only', allowed_location_ids: [], default_location_id: null },
            printing: {
              label: { enabled: false, page_name: 'carton_label', copies: 1 },
              packing_slip: { enabled: false, page_name: 'packing_slip', copies: 1 },
              allow_reprint: true,
            },
          },
          mixed_tote_packing: {
            enabled: false,
            quantity_mode: 'prompt',
            auto_complete_single_line_orders: true,
            fallback_to_standard_dialog_for_multi_line_orders: true,
          },
        }
      }

      let current: any = cfg.packing_config
      for (let i = 0; i < path.length - 1; i++) {
        current[path[i]] = current[path[i]] || {}
        current = current[path[i]]
      }
      current[path[path.length - 1]] = value
    })
  }

  const getValue = (path: string[], defaultValue: any = '') => {
    let current = packingConfig
    for (const key of path) {
      if (!current || typeof current !== 'object') return defaultValue
      current = current[key]
    }
    return current === undefined ? defaultValue : current
  }

  const subTabs = [
    { key: 'setup' as const, label: 'Setup' },
    { key: 'carton_packing' as const, label: 'Carton & Packing' },
    { key: 'mixed_tote_packing' as const, label: 'Mixed Tote Packing' },
    { key: 'printing' as const, label: 'Printing' },
  ]

  return (
    <div className="space-y-4">
      <div>
        <h3 className="text-lg font-semibold text-slate-800 mb-2">Packing Bench Configuration</h3>
        <p className="text-sm text-slate-600">
          Configure the packing workflow, source container rules, carton settings, and print options.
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
      <div className="py-2 space-y-6">
        {/* Setup: Pack to Location + Sequence + Printer + Source Container */}
        {activeSubTab === 'setup' && (
          <div className="space-y-4">
            <div>
              <label className="block text-sm font-medium text-slate-700 mb-2">
                Pack to Location ID <span className="text-red-600">*</span>
              </label>
              <input
                type="text"
                required
                value={getValue(['movement', 'pack_to_location_id'], '')}
                onChange={e => handleUpdate(['movement', 'pack_to_location_id'], e.target.value)}
                className="w-full border-2 rounded px-3 py-2 border-red-300 focus:border-red-500"
                placeholder="PACK-01 (Required)"
              />
              <p className="text-xs text-red-600 mt-1 font-medium">
                Required - The page will not load without this field. Enter the location ID where items are moved during
                packing.
              </p>
            </div>

            {getValue(['cartons', 'carton_id', 'mode'], 'sequence_or_scan') === 'sequence_or_scan' && (
              <div>
                <label className="block text-sm font-medium text-slate-700 mb-2">Sequence Code</label>
                <input
                  type="text"
                  value={getValue(['cartons', 'carton_id', 'sequence_code'], '')}
                  onChange={e => handleUpdate(['cartons', 'carton_id', 'sequence_code'], e.target.value)}
                  className="w-full border rounded px-3 py-2"
                  placeholder="CARTON"
                />
                <p className="text-xs text-slate-500 mt-1">Sequence to use for auto-generating carton IDs</p>
              </div>
            )}

            <div className="border-t pt-4">
              <h4 className="font-medium text-slate-800 mb-3">Printer</h4>

              <div>
                <label className="block text-sm font-medium text-slate-700 mb-2">Printer Mode</label>
                <select
                  value={getValue(['context', 'printer', 'mode'], 'scan_label_printer')}
                  onChange={e => handleUpdate(['context', 'printer', 'mode'], e.target.value)}
                  className="w-full border rounded px-3 py-2"
                >
                  <option value="scan_label_printer">Scan Label Printer</option>
                  <option value="none">No Printer Setup</option>
                </select>
                <p className="text-xs text-slate-500 mt-1">Whether to require printer selection at start of workflow</p>
              </div>

              {getValue(['context', 'printer', 'mode']) === 'scan_label_printer' && (
                <>
                  <div className="mt-4">
                    <label className="block text-sm font-medium text-slate-700 mb-2">Label Printer Code</label>
                    <input
                      type="text"
                      value={getValue(['context', 'printer', 'defaults', 'label_printer_code'], '')}
                      onChange={e =>
                        handleUpdate(['context', 'printer', 'defaults', 'label_printer_code'], e.target.value || null)
                      }
                      className="w-full border rounded px-3 py-2"
                      placeholder="e.g., LABEL01"
                    />
                    <p className="text-xs text-slate-500 mt-1">Printer code to use for carton labels</p>
                  </div>

                  <div className="mt-4">
                    <label className="block text-sm font-medium text-slate-700 mb-2">
                      Document Printer Code (Optional)
                    </label>
                    <input
                      type="text"
                      value={getValue(['context', 'printer', 'defaults', 'document_printer_code'], '')}
                      onChange={e =>
                        handleUpdate(
                          ['context', 'printer', 'defaults', 'document_printer_code'],
                          e.target.value || null
                        )
                      }
                      className="w-full border rounded px-3 py-2"
                      placeholder="e.g., DOC01"
                    />
                    <p className="text-xs text-slate-500 mt-1">Printer code for packing slips (if enabled)</p>
                  </div>

                  <div className="mt-4">
                    <label className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={getValue(['context', 'printer', 'require_document_printer_if_slip_enabled'], false)}
                        onChange={e =>
                          handleUpdate(
                            ['context', 'printer', 'require_document_printer_if_slip_enabled'],
                            e.target.checked
                          )
                        }
                        className="rounded"
                      />
                      <span className="text-sm text-slate-700">Require document printer if packing slip enabled</span>
                    </label>
                  </div>

                  <div className="mt-4">
                    <label className="block text-sm font-medium text-slate-700 mb-2">Remember Printer Settings</label>
                    <select
                      value={getValue(['context', 'printer', 'remember'], 'local_storage')}
                      onChange={e => handleUpdate(['context', 'printer', 'remember'], e.target.value)}
                      className="w-full border rounded px-3 py-2"
                    >
                      <option value="local_storage">Local Storage (Persistent)</option>
                      <option value="session">Session Only</option>
                    </select>
                  </div>
                </>
              )}
            </div>

            <div className="border-t pt-4">
              <h4 className="font-medium text-slate-800 mb-3">Source Container</h4>

              <div>
                <label className="block text-sm font-medium text-slate-700 mb-2">Scan Prompt</label>
                <input
                  type="text"
                  value={getValue(['source', 'prompt'], 'Scan tote to pack')}
                  onChange={e => handleUpdate(['source', 'prompt'], e.target.value)}
                  className="w-full border rounded px-3 py-2"
                  placeholder="Scan tote to pack"
                />
                <p className="text-xs text-slate-500 mt-1">Text shown to operator when scanning source container</p>
              </div>

              <div className="mt-4">
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={getValue(['source', 'require_not_empty'], true)}
                    onChange={e => handleUpdate(['source', 'require_not_empty'], e.target.checked)}
                    className="rounded"
                  />
                  <span className="text-sm text-slate-700">Require container not empty</span>
                </label>
                <p className="text-xs text-slate-500 mt-1 ml-6">Error if scanned container has no inventory</p>
              </div>

              <div className="mt-4">
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={getValue(['source', 'allow_null_container_type'], true)}
                    onChange={e => handleUpdate(['source', 'allow_null_container_type'], e.target.checked)}
                    className="rounded"
                  />
                  <span className="text-sm text-slate-700">Allow containers with no type</span>
                </label>
              </div>

              <div className="mt-4">
                <label className="block text-sm font-medium text-slate-700 mb-2">
                  Allowed Container Type IDs (comma-separated)
                </label>
                <input
                  type="text"
                  value={(getValue(['source', 'allowed_container_type_ids'], []) as string[]).join(', ')}
                  onChange={e =>
                    handleUpdate(
                      ['source', 'allowed_container_type_ids'],
                      e.target.value
                        .split(',')
                        .map(s => s.trim())
                        .filter(Boolean)
                    )
                  }
                  className="w-full border rounded px-3 py-2"
                  placeholder="tote, bin (leave empty for no restriction)"
                />
                <p className="text-xs text-slate-500 mt-1">
                  Only allow these container types (empty = all types allowed)
                </p>
              </div>

              <div className="mt-4">
                <label className="block text-sm font-medium text-slate-700 mb-2">Derive Requirements From</label>
                <select
                  value={getValue(['requirements', 'derive_from'], 'inventory_allocations')}
                  onChange={e => handleUpdate(['requirements', 'derive_from'], e.target.value)}
                  className="w-full border rounded px-3 py-2"
                >
                  <option value="inventory_allocations">Inventory Allocations</option>
                  <option value="tasks_by_container">Tasks by Container</option>
                </select>
                <p className="text-xs text-slate-500 mt-1">How to determine what items need to be packed</p>
              </div>

              <div className="mt-4">
                <label className="block text-sm font-medium text-slate-700 mb-2">Table Columns</label>
                <div className="space-y-1">
                  {[
                    { key: 'product_id', label: 'Product Code' },
                    { key: 'product_name', label: 'Product Name' },
                    { key: 'required', label: 'Required Qty' },
                    { key: 'packed', label: 'Packed Qty' },
                    { key: 'remaining', label: 'Remaining Qty' },
                  ].map(col => {
                    const currentCols = getValue(
                      ['requirements', 'table_columns'],
                      ['product_id', 'product_name', 'required', 'packed', 'remaining']
                    ) as string[]
                    const isChecked = currentCols.includes(col.key)
                    return (
                      <label key={col.key} className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={isChecked}
                          onChange={e => {
                            const updated = e.target.checked
                              ? [...currentCols, col.key]
                              : currentCols.filter(c => c !== col.key)
                            handleUpdate(['requirements', 'table_columns'], updated)
                          }}
                          className="rounded"
                        />
                        <span className="text-sm text-slate-700">{col.label}</span>
                      </label>
                    )
                  })}
                </div>
                <p className="text-xs text-slate-500 mt-1">
                  Choose which columns to show in the packing requirements table
                </p>
              </div>
            </div>
          </div>
        )}

        {/* Carton & Packing */}
        {activeSubTab === 'carton_packing' && (
          <div className="space-y-4">
            <div>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={getValue(['cartons', 'enabled'], true)}
                  onChange={e => handleUpdate(['cartons', 'enabled'], e.target.checked)}
                  className="rounded"
                />
                <span className="text-sm text-slate-700">Enable carton creation</span>
              </label>
            </div>

            <div>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={getValue(['cartons', 'multi_carton'], true)}
                  onChange={e => handleUpdate(['cartons', 'multi_carton'], e.target.checked)}
                  className="rounded"
                />
                <span className="text-sm text-slate-700">Allow multiple cartons per tote</span>
              </label>
            </div>

            <div className="border-t pt-4">
              <h4 className="font-medium text-slate-800 mb-3">Carton ID Generation</h4>

              <div>
                <label className="block text-sm font-medium text-slate-700 mb-2">Generation Mode</label>
                <select
                  value={getValue(['cartons', 'carton_id', 'mode'], 'sequence_or_scan')}
                  onChange={e => handleUpdate(['cartons', 'carton_id', 'mode'], e.target.value)}
                  className="w-full border rounded px-3 py-2"
                >
                  <option value="sequence_or_scan">Sequence or Scan</option>
                  <option value="scan_only">Scan Only</option>
                </select>
              </div>
            </div>

            <div className="border-t pt-4">
              <h4 className="font-medium text-slate-800 mb-3">Carton Type</h4>

              <div>
                <label className="block text-sm font-medium text-slate-700 mb-2">Default Carton Type ID</label>
                <input
                  type="text"
                  value={getValue(['cartons', 'carton_type', 'default_type_id'], 'carton')}
                  onChange={e => handleUpdate(['cartons', 'carton_type', 'default_type_id'], e.target.value || null)}
                  className="w-full border rounded px-3 py-2"
                  placeholder="carton"
                />
              </div>

              <div className="mt-4">
                <label className="block text-sm font-medium text-slate-700 mb-2">
                  Allowed Type IDs (comma-separated)
                </label>
                <input
                  type="text"
                  value={(getValue(['cartons', 'carton_type', 'allowed_type_ids'], ['carton']) as string[]).join(', ')}
                  onChange={e =>
                    handleUpdate(
                      ['cartons', 'carton_type', 'allowed_type_ids'],
                      e.target.value
                        .split(',')
                        .map(s => s.trim())
                        .filter(Boolean)
                    )
                  }
                  className="w-full border rounded px-3 py-2"
                  placeholder="carton, box"
                />
              </div>
            </div>

            <div className="border-t pt-4">
              <h4 className="font-medium text-slate-800 mb-3">Weight Capture</h4>

              <div>
                <label className="block text-sm font-medium text-slate-700 mb-2">Weight Mode</label>
                <select
                  value={getValue(['cartons', 'weight', 'mode'], 'none')}
                  onChange={e => handleUpdate(['cartons', 'weight', 'mode'], e.target.value)}
                  className="w-full border rounded px-3 py-2"
                >
                  <option value="none">No Weight</option>
                  <option value="optional_manual">Optional Manual</option>
                  <option value="required_manual">Required Manual</option>
                  <option value="calculated">Calculated from Products</option>
                </select>
              </div>

              {getValue(['cartons', 'weight', 'mode']) !== 'none' && (
                <>
                  <div className="mt-4">
                    <label className="block text-sm font-medium text-slate-700 mb-2">Unit of Measure</label>
                    <input
                      type="text"
                      value={getValue(['cartons', 'weight', 'uom'], 'kg')}
                      onChange={e => handleUpdate(['cartons', 'weight', 'uom'], e.target.value)}
                      className="w-full border rounded px-3 py-2"
                      placeholder="kg"
                    />
                  </div>

                  <div className="mt-4 grid grid-cols-2 gap-4">
                    <div>
                      <label className="block text-sm font-medium text-slate-700 mb-2">Min Weight</label>
                      <input
                        type="number"
                        step="0.1"
                        value={getValue(['cartons', 'weight', 'min'], 0.1)}
                        onChange={e => handleUpdate(['cartons', 'weight', 'min'], parseFloat(e.target.value))}
                        className="w-full border rounded px-3 py-2"
                      />
                    </div>
                    <div>
                      <label className="block text-sm font-medium text-slate-700 mb-2">Max Weight</label>
                      <input
                        type="number"
                        step="0.1"
                        value={getValue(['cartons', 'weight', 'max'], 30)}
                        onChange={e => handleUpdate(['cartons', 'weight', 'max'], parseFloat(e.target.value))}
                        className="w-full border rounded px-3 py-2"
                      />
                    </div>
                  </div>
                </>
              )}
            </div>

            <div className="border-t pt-4">
              <h4 className="font-medium text-slate-800 mb-3">Quantity Confirmation</h4>

              <div>
                <label className="block text-sm font-medium text-slate-700 mb-2">Confirmation Mode</label>
                <select
                  value={getValue(['confirmation', 'mode'], 'auto_full')}
                  onChange={e => handleUpdate(['confirmation', 'mode'], e.target.value)}
                  className="w-full border rounded px-3 py-2"
                >
                  <option value="auto_full">Auto Full Quantity</option>
                  <option value="force_scan">Force Quantity Scan</option>
                </select>
                <p className="text-xs text-slate-500 mt-1">Whether to prompt for quantity or auto-pack full amount</p>
              </div>

              <div className="mt-4">
                <label className="block text-sm font-medium text-slate-700 mb-2">Quantity Input Mode</label>
                <select
                  value={getValue(['confirmation', 'qty', 'mode'], 'auto')}
                  onChange={e => handleUpdate(['confirmation', 'qty', 'mode'], e.target.value)}
                  className="w-full border rounded px-3 py-2"
                >
                  <option value="auto">Auto</option>
                  <option value="prompt">Always Prompt</option>
                </select>
              </div>

              <div className="mt-4">
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={getValue(['confirmation', 'qty', 'allow_partial'], true)}
                    onChange={e => handleUpdate(['confirmation', 'qty', 'allow_partial'], e.target.checked)}
                    className="rounded"
                  />
                  <span className="text-sm text-slate-700">Allow partial quantities</span>
                </label>
              </div>

              <div className="mt-2">
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={getValue(['confirmation', 'qty', 'allow_overpack'], false)}
                    onChange={e => handleUpdate(['confirmation', 'qty', 'allow_overpack'], e.target.checked)}
                    className="rounded"
                  />
                  <span className="text-sm text-slate-700">Allow overpacking (pack more than required)</span>
                </label>
              </div>
            </div>

            <div className="border-t pt-4">
              <h4 className="font-medium text-slate-800 mb-3">Carton Destination</h4>

              <div>
                <label className="block text-sm font-medium text-slate-700 mb-2">Destination Mode</label>
                <select
                  value={getValue(['post_carton_close', 'destination', 'mode'], 'confirm_only')}
                  onChange={e => handleUpdate(['post_carton_close', 'destination', 'mode'], e.target.value)}
                  className="w-full border rounded px-3 py-2"
                >
                  <option value="confirm_only">Confirm Only (Use Default)</option>
                  <option value="scan_location">Scan Location Required</option>
                  <option value="scan_location_or_confirm">Scan Location or Confirm</option>
                </select>
              </div>

              <div className="mt-4">
                <label className="block text-sm font-medium text-slate-700 mb-2">Default Destination Location ID</label>
                <input
                  type="text"
                  value={getValue(['post_carton_close', 'destination', 'default_location_id'], '')}
                  onChange={e =>
                    handleUpdate(['post_carton_close', 'destination', 'default_location_id'], e.target.value || null)
                  }
                  className="w-full border rounded px-3 py-2"
                  placeholder="PACK-01"
                />
                <p className="text-xs text-slate-500 mt-1">
                  Default location if not scanning (often same as Pack to Location ID)
                </p>
              </div>

              {getValue(['post_carton_close', 'destination', 'mode']) !== 'confirm_only' && (
                <div className="mt-4">
                  <label className="block text-sm font-medium text-slate-700 mb-2">Scan Prompt</label>
                  <input
                    type="text"
                    value={getValue(['post_carton_close', 'destination', 'scan_prompt'], 'Scan destination location')}
                    onChange={e => handleUpdate(['post_carton_close', 'destination', 'scan_prompt'], e.target.value)}
                    className="w-full border rounded px-3 py-2"
                  />
                </div>
              )}
            </div>
          </div>
        )}

        {/* Mixed Tote Packing */}
        {activeSubTab === 'mixed_tote_packing' && (
          <div className="space-y-4">
            <div className="bg-blue-50 border border-blue-200 rounded-lg p-4 flex gap-3">
              <Info className="w-5 h-5 text-blue-600 flex-shrink-0 mt-0.5" />
              <div className="text-sm text-blue-900">
                <div className="font-medium mb-1">Mixed Tote Packing</div>
                <div>
                  When a scanned tote contains allocations for more than one order, the bench can switch to a SKU-first
                  flow. The operator scans a SKU, selects the matching order if needed, confirms quantity, then
                  single-line orders can complete immediately.
                </div>
              </div>
            </div>

            <div>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={getValue(['mixed_tote_packing', 'enabled'], false)}
                  onChange={e => handleUpdate(['mixed_tote_packing', 'enabled'], e.target.checked)}
                  className="rounded"
                />
                <span className="text-sm text-slate-700">Enable mixed tote packing flow</span>
              </label>
              <p className="text-xs text-slate-500 mt-1 ml-6">
                Triggers only when the scanned tote contains allocations for more than one order.
              </p>
            </div>

            <div className="border-t pt-4">
              <label className="block text-sm font-medium text-slate-700 mb-2">Quantity Mode</label>
              <select
                value={getValue(['mixed_tote_packing', 'quantity_mode'], 'prompt')}
                onChange={e => handleUpdate(['mixed_tote_packing', 'quantity_mode'], e.target.value)}
                className="w-full border rounded px-3 py-2"
              >
                <option value="prompt">Prompt for quantity</option>
                <option value="auto_full_for_order_line">Auto pack full order-line quantity</option>
              </select>
              <p className="text-xs text-slate-500 mt-1">
                Prompt is safest for mixed work; auto full is useful when each order line is normally one scannable
                unit.
              </p>
            </div>

            <div className="border-t pt-4">
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={getValue(['mixed_tote_packing', 'auto_complete_single_line_orders'], true)}
                  onChange={e =>
                    handleUpdate(['mixed_tote_packing', 'auto_complete_single_line_orders'], e.target.checked)
                  }
                  className="rounded"
                />
                <span className="text-sm text-slate-700">Auto-complete single-line orders</span>
              </label>
              <p className="text-xs text-slate-500 mt-1 ml-6">
                After the scanned SKU quantity satisfies the only line on that order, the bench closes the carton and
                queues configured prints.
              </p>
            </div>

            <div>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={getValue(['mixed_tote_packing', 'fallback_to_standard_dialog_for_multi_line_orders'], true)}
                  onChange={e =>
                    handleUpdate(
                      ['mixed_tote_packing', 'fallback_to_standard_dialog_for_multi_line_orders'],
                      e.target.checked
                    )
                  }
                  className="rounded"
                />
                <span className="text-sm text-slate-700">Use standard packing dialogue for multi-line orders</span>
              </label>
              <p className="text-xs text-slate-500 mt-1 ml-6">
                Multi-line orders stay in the normal packing screen after the first SKU so the remaining parts can be
                found and scanned.
              </p>
            </div>
          </div>
        )}

        {/* Printing */}
        {activeSubTab === 'printing' && (
          <div className="space-y-4">
            <div className="bg-blue-50 border border-blue-200 rounded-lg p-4 flex gap-3">
              <Info className="w-5 h-5 text-blue-600 flex-shrink-0 mt-0.5" />
              <div className="text-sm text-blue-900">
                <div className="font-medium mb-1">Print Configuration</div>
                <div>
                  Print jobs are queued after carton completion. Page names must match existing label or report pages in
                  the system.
                </div>
              </div>
            </div>

            <div className="border-t pt-4">
              <h4 className="font-medium text-slate-800 mb-3">Carton Label</h4>

              <div>
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={getValue(['post_carton_close', 'printing', 'label', 'enabled'], true)}
                    onChange={e =>
                      handleUpdate(['post_carton_close', 'printing', 'label', 'enabled'], e.target.checked)
                    }
                    className="rounded"
                  />
                  <span className="text-sm text-slate-700">Enable carton label printing</span>
                </label>
              </div>

              {getValue(['post_carton_close', 'printing', 'label', 'enabled']) && (
                <>
                  <div className="mt-4">
                    <label className="block text-sm font-medium text-slate-700 mb-2">Label Page Name</label>
                    <input
                      type="text"
                      value={getValue(
                        ['post_carton_close', 'printing', 'label', 'page_name'],
                        getValue(['post_carton_close', 'printing', 'label', 'template_code'], 'carton_label')
                      )}
                      onChange={e =>
                        handleUpdate(['post_carton_close', 'printing', 'label', 'page_name'], e.target.value)
                      }
                      className="w-full border rounded px-3 py-2"
                      placeholder="carton_label"
                    />
                    <p className="text-xs text-slate-500 mt-1">
                      Must match a label page name that can render the carton label from parameters like `carton_id`
                    </p>
                  </div>

                  <div className="mt-4">
                    <label className="block text-sm font-medium text-slate-700 mb-2">Number of Copies</label>
                    <input
                      type="number"
                      min="1"
                      max="10"
                      value={getValue(['post_carton_close', 'printing', 'label', 'copies'], 1)}
                      onChange={e =>
                        handleUpdate(['post_carton_close', 'printing', 'label', 'copies'], parseInt(e.target.value))
                      }
                      className="w-full border rounded px-3 py-2"
                    />
                  </div>
                </>
              )}
            </div>

            <div className="border-t pt-4">
              <h4 className="font-medium text-slate-800 mb-3">Packing Slip</h4>

              <div>
                <label className="flex items-center gap-2">
                  <input
                    type="checkbox"
                    checked={getValue(['post_carton_close', 'printing', 'packing_slip', 'enabled'], false)}
                    onChange={e =>
                      handleUpdate(['post_carton_close', 'printing', 'packing_slip', 'enabled'], e.target.checked)
                    }
                    className="rounded"
                  />
                  <span className="text-sm text-slate-700">Print a delivery note when a carton is closed</span>
                </label>
              </div>

              {getValue(['post_carton_close', 'printing', 'packing_slip', 'enabled']) && (
                <>
                  <div className="mt-4">
                    <label className="block text-sm font-medium text-slate-700 mb-2">
                      Packing Slip Report Page Name
                    </label>
                    <input
                      type="text"
                      value={getValue(
                        ['post_carton_close', 'printing', 'packing_slip', 'page_name'],
                        getValue(['post_carton_close', 'printing', 'packing_slip', 'template_code'], 'packing_slip')
                      )}
                      onChange={e =>
                        handleUpdate(['post_carton_close', 'printing', 'packing_slip', 'page_name'], e.target.value)
                      }
                      className="w-full border rounded px-3 py-2"
                      placeholder="packing_slip"
                    />
                    <p className="text-xs text-slate-500 mt-1">
                      The report page to print when a carton is closed. It opens this computer&apos;s print window.
                    </p>
                  </div>
                </>
              )}
            </div>

            <div className="border-t pt-4">
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={getValue(['post_carton_close', 'printing', 'allow_reprint'], true)}
                  onChange={e => handleUpdate(['post_carton_close', 'printing', 'allow_reprint'], e.target.checked)}
                  className="rounded"
                />
                <span className="text-sm text-slate-700">Allow manual reprint of labels</span>
              </label>
              <p className="text-xs text-slate-500 mt-1 ml-6">Future feature - will add reprint button in UI</p>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
