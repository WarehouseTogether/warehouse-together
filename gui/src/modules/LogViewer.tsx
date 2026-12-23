import React, { useEffect, useState } from 'react'
import { getLogServices, getLogEntries, type LogService, type LogEntry } from '../lib/api'

const formatDate = (value?: string) => {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString()
}

const getLevelColor = (level: string) => {
  const colors: Record<string, string> = {
    DEBUG: 'bg-slate-100 text-slate-700',
    INFO: 'bg-blue-100 text-blue-700',
    WARNING: 'bg-amber-100 text-amber-700',
    ERROR: 'bg-red-100 text-red-700',
    CRITICAL: 'bg-red-200 text-red-900',
  }
  return colors[level] || 'bg-slate-100 text-slate-700'
}

function ServiceLogViewer({ serviceId }: { serviceId: string }) {
  const [entries, setEntries] = useState<LogEntry[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<LogEntry | null>(null)
  const [levelFilter, setLevelFilter] = useState<string>('')
  const [searchTerm, setSearchTerm] = useState('')
  const [limit, setLimit] = useState(100)

  const loadLogs = async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await getLogEntries(serviceId, {
        level: levelFilter || undefined,
        limit,
        search: searchTerm.trim() || undefined,
      })
      setEntries(res.entries || [])
    } catch (e: any) {
      setError(e?.message || 'Failed to load logs')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadLogs()
  }, [serviceId])

  return (
    <div className="h-full grid grid-cols-[320px_1fr] gap-3">
      <aside className="border-r pr-3 flex flex-col">
        <div className="space-y-2">
          <div className="flex items-center gap-2">
            <button className="px-2 py-1 border rounded text-sm" onClick={loadLogs} disabled={loading}>
              {loading ? 'Refreshing…' : 'Refresh'}
            </button>
            <select
              className="border rounded px-2 py-1 text-sm"
              value={levelFilter}
              onChange={e => setLevelFilter(e.target.value)}
            >
              <option value="">All Levels</option>
              <option value="DEBUG">Debug</option>
              <option value="INFO">Info</option>
              <option value="WARNING">Warning</option>
              <option value="ERROR">Error</option>
              <option value="CRITICAL">Critical</option>
            </select>
          </div>
          <input
            className="border rounded px-2 py-1 text-sm w-full"
            placeholder="Search message or logger"
            value={searchTerm}
            onChange={e => setSearchTerm(e.target.value)}
          />
          <div className="flex items-center gap-2">
            <select
              className="border rounded px-2 py-1 text-sm flex-1"
              value={limit}
              onChange={e => setLimit(Number(e.target.value))}
            >
              <option value={50}>50 entries</option>
              <option value={100}>100 entries</option>
              <option value={200}>200 entries</option>
              <option value={500}>500 entries</option>
            </select>
            <button className="px-2 py-1 border rounded text-sm" onClick={loadLogs} disabled={loading}>
              Apply
            </button>
          </div>
        </div>

        {error && <div className="mt-2 text-xs text-red-600">{error}</div>}

        <div className="mt-3 flex-1 overflow-auto space-y-1">
          {entries.length === 0 && !loading ? (
            <div className="text-xs text-slate-500">No logs found</div>
          ) : (
            entries.map((entry, idx) => (
              <button
                key={`${entry.timestamp}-${idx}`}
                className={`w-full text-left px-2 py-1 rounded border text-xs ${selected === entry ? 'bg-indigo-50 border-indigo-200 text-indigo-700' : 'bg-white hover:bg-slate-50'}`}
                onClick={() => setSelected(entry)}
              >
                <div className="flex items-center gap-1 mb-0.5">
                  <span className={`px-1 py-0.5 rounded text-[10px] font-medium ${getLevelColor(entry.level)}`}>
                    {entry.level}
                  </span>
                  <span className="text-[10px] text-slate-400 truncate">{formatDate(entry.timestamp)}</span>
                </div>
                <div className="font-medium truncate">{entry.message}</div>
                <div className="text-[11px] text-slate-500 truncate">{entry.logger}</div>
              </button>
            ))
          )}
        </div>
      </aside>

      <section className="flex flex-col gap-3 min-w-0">
        {!selected ? (
          <div className="text-slate-600 p-4">Select a log entry to view details.</div>
        ) : (
          <div className="space-y-3">
            <div className="rounded border bg-white p-3">
              <div className="text-sm font-semibold text-slate-700 mb-2">Log Entry Details</div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2 text-xs">
                <div>
                  <span className="text-slate-500">Level:</span>{' '}
                  <span className={`px-1.5 py-0.5 rounded text-[11px] font-medium ${getLevelColor(selected.level)}`}>
                    {selected.level}
                  </span>
                </div>
                <div>
                  <span className="text-slate-500">Timestamp:</span> {formatDate(selected.timestamp)}
                </div>
                <div>
                  <span className="text-slate-500">Service:</span> {selected.service}
                </div>
                <div>
                  <span className="text-slate-500">Logger:</span> {selected.logger}
                </div>
                <div>
                  <span className="text-slate-500">Module:</span> {selected.module}
                </div>
                <div>
                  <span className="text-slate-500">Function:</span> {selected.function}
                </div>
                <div>
                  <span className="text-slate-500">Line:</span> {selected.line}
                </div>
              </div>
            </div>

            <div className="rounded border bg-white p-3">
              <div className="text-sm font-semibold text-slate-700 mb-2">Message</div>
              <div className="text-sm bg-slate-50 border rounded p-3 whitespace-pre-wrap break-words">
                {selected.message}
              </div>
            </div>

            {selected.exception && (
              <div className="rounded border bg-white p-3">
                <div className="text-sm font-semibold text-slate-700 mb-2">Exception</div>
                <pre className="text-[11px] whitespace-pre-wrap break-words bg-red-50 border border-red-200 rounded p-3 max-h-[40vh] overflow-auto">
                  {selected.exception}
                </pre>
              </div>
            )}

            {Object.keys(selected).some(
              k =>
                ![
                  'timestamp',
                  'level',
                  'service',
                  'logger',
                  'message',
                  'module',
                  'function',
                  'line',
                  'exception',
                ].includes(k)
            ) && (
              <div className="rounded border bg-white p-3">
                <div className="text-sm font-semibold text-slate-700 mb-2">Additional Data</div>
                <pre className="text-[11px] whitespace-pre-wrap break-words bg-slate-50 border rounded p-3 max-h-[40vh] overflow-auto">
                  {JSON.stringify(
                    Object.fromEntries(
                      Object.entries(selected).filter(
                        ([k]) =>
                          ![
                            'timestamp',
                            'level',
                            'service',
                            'logger',
                            'message',
                            'module',
                            'function',
                            'line',
                            'exception',
                          ].includes(k)
                      )
                    ),
                    null,
                    2
                  )}
                </pre>
              </div>
            )}
          </div>
        )}
      </section>
    </div>
  )
}

// Main Log Viewer with Service Selection
export default function LogViewer() {
  const [services, setServices] = useState<LogService[]>([])
  const [selectedService, setSelectedService] = useState<string>('web')
  const [loadingServices, setLoadingServices] = useState(true)
  const [servicesError, setServicesError] = useState<string | null>(null)

  useEffect(() => {
    const loadServices = async () => {
      setLoadingServices(true)
      setServicesError(null)
      try {
        const res = await getLogServices()
        setServices(res.services || [])
        // Select the first service with logs.
        const available = res.services?.find(s => s.exists)
        if (available) {
          setSelectedService(available.id)
        }
      } catch (e: any) {
        setServicesError(e?.message || 'Failed to load services')
      } finally {
        setLoadingServices(false)
      }
    }
    loadServices()
  }, [])

  if (loadingServices) {
    return <div className="p-4 text-slate-600">Loading log services…</div>
  }

  if (servicesError) {
    return <div className="p-4 text-red-600">Error: {servicesError}</div>
  }

  return (
    <div className="flex flex-col h-full gap-3">
      <div className="flex items-center gap-3 pb-2 border-b">
        <label className="text-sm font-medium text-slate-700">Service:</label>
        <select
          className="border rounded px-3 py-1.5 text-sm"
          value={selectedService}
          onChange={e => setSelectedService(e.target.value)}
        >
          {services.map(service => (
            <option key={service.id} value={service.id} disabled={!service.exists}>
              {service.name} {!service.exists && '(no logs)'}
              {service.exists && ` (${service.entry_count} entries)`}
            </option>
          ))}
        </select>
      </div>

      <div className="flex-1 min-h-0">
        <ServiceLogViewer serviceId={selectedService} />
      </div>
    </div>
  )
}
