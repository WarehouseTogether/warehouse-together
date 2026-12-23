import React from 'react'

type InboundScheduleTabProps = {
  config: any
  onUpdateConfig: (updater: (config: any) => void) => void
}

const COLOR_OPTIONS = ['slate', 'sky', 'indigo', 'amber', 'red', 'green', 'purple']
const DEFAULT_STATUSES = [
  { value: 'OPEN', label: 'Open', color: 'slate' },
  { value: 'DUE', label: 'Due', color: 'amber' },
  { value: 'ARRIVED', label: 'Arrived', color: 'sky' },
  { value: 'RECEIVING', label: 'Receiving', color: 'indigo' },
  { value: 'ON_HOLD', label: 'On hold', color: 'red' },
  { value: 'CLOSED', label: 'Closed', color: 'green' },
  { value: 'CANCELLED', label: 'Cancelled', color: 'slate' },
]

export default function InboundScheduleTab({ config, onUpdateConfig }: InboundScheduleTabProps) {
  const statuses = Array.isArray(config?.statuses) && config.statuses.length > 0 ? config.statuses : DEFAULT_STATUSES

  const updateSetting = (key: string, value: any) => {
    onUpdateConfig(cfg => {
      cfg[key] = value
    })
  }

  const updateStatus = (index: number, updates: any) => {
    onUpdateConfig(cfg => {
      const current = Array.isArray(cfg.statuses) && cfg.statuses.length > 0 ? cfg.statuses : DEFAULT_STATUSES
      cfg.statuses = current.map((status: any, statusIndex: number) =>
        statusIndex === index ? { ...status, ...updates } : status
      )
      if (!cfg.default_status && cfg.statuses[0]?.value) cfg.default_status = cfg.statuses[0].value
    })
  }

  const addStatus = () => {
    onUpdateConfig(cfg => {
      const current = Array.isArray(cfg.statuses) && cfg.statuses.length > 0 ? cfg.statuses : DEFAULT_STATUSES
      cfg.statuses = [...current, { value: 'NEW_STATUS', label: 'New status', color: 'slate' }]
      if (!cfg.default_status) cfg.default_status = cfg.statuses[0]?.value || 'OPEN'
    })
  }

  const removeStatus = (index: number) => {
    onUpdateConfig(cfg => {
      const current = Array.isArray(cfg.statuses) && cfg.statuses.length > 0 ? cfg.statuses : DEFAULT_STATUSES
      cfg.statuses = current.filter((_: any, statusIndex: number) => statusIndex !== index)
      if (cfg.statuses.length === 0) cfg.statuses = DEFAULT_STATUSES
      if (!cfg.statuses.some((status: any) => status.value === cfg.default_status)) {
        cfg.default_status = cfg.statuses[0]?.value || 'OPEN'
      }
    })
  }

  return (
    <div className="space-y-6">
      <div>
        <h3 className="text-lg font-semibold text-slate-800 mb-2">Inbound Schedule Configuration</h3>
        <p className="text-sm text-slate-600">
          Configure the diary layout, default duration, and allowed shipment statuses for this schedule page.
        </p>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <label className="block text-sm text-slate-700">
          Default view
          <select
            value={config?.default_view || 'horizontal'}
            onChange={event => updateSetting('default_view', event.target.value)}
            className="mt-1 w-full rounded border border-slate-200 px-3 py-1.5"
          >
            <option value="horizontal">Horizontal</option>
            <option value="diary">Diary</option>
          </select>
        </label>
        <label className="block text-sm text-slate-700">
          Default status
          <select
            value={config?.default_status || statuses[0]?.value || 'OPEN'}
            onChange={event => updateSetting('default_status', event.target.value)}
            className="mt-1 w-full rounded border border-slate-200 px-3 py-1.5"
          >
            {statuses.map((status: any) => (
              <option key={status.value} value={status.value}>
                {status.label || status.value}
              </option>
            ))}
          </select>
        </label>
        <label className="block text-sm text-slate-700">
          Day start
          <input
            type="time"
            value={config?.day_start || '06:00'}
            onChange={event => updateSetting('day_start', event.target.value)}
            className="mt-1 w-full rounded border border-slate-200 px-3 py-1.5"
          />
        </label>
        <label className="block text-sm text-slate-700">
          Day end
          <input
            type="time"
            value={config?.day_end || '18:00'}
            onChange={event => updateSetting('day_end', event.target.value)}
            className="mt-1 w-full rounded border border-slate-200 px-3 py-1.5"
          />
        </label>
        <label className="block text-sm text-slate-700">
          Default duration minutes
          <input
            type="number"
            min="15"
            step="15"
            value={config?.slot_click_actions?.default_duration_minutes || 60}
            onChange={event => {
              const value = Number(event.target.value)
              onUpdateConfig(cfg => {
                cfg.slot_click_actions = cfg.slot_click_actions || {}
                cfg.slot_click_actions.default_duration_minutes = value
              })
            }}
            className="mt-1 w-full rounded border border-slate-200 px-3 py-1.5"
          />
        </label>
        <label className="block text-sm text-slate-700">
          Quantity unit label
          <input
            type="text"
            value={config?.quantity_unit_label || 'plt'}
            onChange={event => updateSetting('quantity_unit_label', event.target.value)}
            className="mt-1 w-full rounded border border-slate-200 px-3 py-1.5"
          />
        </label>
      </div>

      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <h4 className="font-semibold text-slate-800">Allowed statuses and colours</h4>
          <button
            type="button"
            className="rounded bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-700"
            onClick={addStatus}
          >
            Add status
          </button>
        </div>
        <div className="space-y-2">
          {statuses.map((status: any, index: number) => (
            <div
              key={`${status.value}-${index}`}
              className="grid grid-cols-[1fr_1fr_140px_auto] gap-2 rounded border border-slate-200 p-2"
            >
              <input
                type="text"
                value={status.value || ''}
                placeholder="Value"
                onChange={event => updateStatus(index, { value: event.target.value })}
                className="rounded border border-slate-200 px-2 py-1.5 text-sm"
              />
              <input
                type="text"
                value={status.label || ''}
                placeholder="Label"
                onChange={event => updateStatus(index, { label: event.target.value })}
                className="rounded border border-slate-200 px-2 py-1.5 text-sm"
              />
              <select
                value={status.color || 'slate'}
                onChange={event => updateStatus(index, { color: event.target.value })}
                className="rounded border border-slate-200 px-2 py-1.5 text-sm"
              >
                {COLOR_OPTIONS.map(color => (
                  <option key={color} value={color}>
                    {color}
                  </option>
                ))}
              </select>
              <button
                type="button"
                className="rounded border border-slate-200 px-2 py-1.5 text-sm text-slate-600 hover:bg-slate-50"
                onClick={() => removeStatus(index)}
              >
                Remove
              </button>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
