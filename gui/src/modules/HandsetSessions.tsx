import React, { useEffect, useRef, useState } from 'react'
import { ArrowLeft, ArrowRight, Bug, Radio, RefreshCw, Smartphone } from 'lucide-react'
import { AdminPageShell, AdminHeader, AdminSearchInput, AdminErrorBanner } from '../components/admin/AdminLayout'
import MarkdownText from './HandsetMarkdown'
import type { HandsetInputRequest } from '../hooks/useHandsetSocket'
import {
  listHandsetSessions,
  getHandsetSession,
  controlHandsetSession,
  type HandsetSession,
  type SessionAction,
  type SessionDetail,
  type SessionEvent,
} from '../lib/handsetSessions'

const button =
  'rounded border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-40'
const time = (value: number) => new Date(value * 1000).toLocaleString()
const label = (value: string) => value.replace(/_/g, ' ')
const active = (session: HandsetSession) => ['active', 'disconnected', 'recovery_required'].includes(session.status)

function eventText(event: SessionEvent) {
  const d = event.data
  return String(
    d.message ||
      d.input ||
      d.request?.title ||
      d.title ||
      d.error ||
      (d.method ? `${d.method} ${d.url}${d.status ? ` · ${d.status}` : ''}` : '') ||
      d.name ||
      d.action ||
      d.reason ||
      label(event.kind)
  )
}

// This renderer has no socket, keyboard handlers or workflow callbacks.
export function RecordedHandsetScreen({
  title,
  request,
  response,
}: {
  title: string
  request: HandsetInputRequest | null
  response?: string
}) {
  return (
    <div
      className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm"
      aria-label="Read-only handset screen"
    >
      <div className="flex items-center gap-2 border-b bg-slate-800 px-4 py-3 font-medium text-white">
        <Smartphone size={18} />
        {title}
      </div>
      <div className="space-y-4 p-5">
        {request ? (
          <>
            <MarkdownText>{request.title}</MarkdownText>
            {request.type === 'input' && (
              <div>
                <label className="mb-1 block text-sm text-slate-500">
                  {request.input_label || request.inputLabel || 'Input'}
                </label>
                <input
                  aria-label="Recorded input"
                  className="w-full rounded border bg-slate-50 px-3 py-2"
                  value={response ?? ''}
                  readOnly
                  tabIndex={-1}
                />
              </div>
            )}
            {!!request.options?.length && (
              <div className="flex flex-wrap gap-2">
                {request.options.map((option, i) => (
                  <span
                    key={`${i}-${option}`}
                    className={`rounded border px-3 py-2 text-sm ${option === response ? 'border-indigo-500 bg-indigo-50 text-indigo-800' : 'bg-slate-50'}`}
                  >
                    {option}
                  </span>
                ))}
              </div>
            )}
            {request.details && (
              <details>
                <summary className="cursor-pointer text-sm">Error details</summary>
                <pre className="mt-2 whitespace-pre-wrap break-words text-xs">{request.details}</pre>
              </details>
            )}
          </>
        ) : (
          <p className="text-sm text-slate-500">
            No outstanding prompt. The process may be working or the session has ended.
          </p>
        )}
      </div>
    </div>
  )
}

export default function HandsetSessions() {
  const [sessions, setSessions] = useState<HandsetSession[]>([])
  const [search, setSearch] = useState('')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [detail, setDetail] = useState<SessionDetail | null>(null)
  const [selectedSeq, setSelectedSeq] = useState<number | null>(null)
  const [filter, setFilter] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [recordingWarning, setRecordingWarning] = useState(false)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [confirmation, setConfirmation] = useState<'reset' | 'end' | null>(null)
  const [outcomeReview, setOutcomeReview] = useState('')
  const [refresh, setRefresh] = useState(0)
  const selection = useRef(selectedId)
  selection.current = selectedId

  useEffect(() => {
    let cancelled = false
    let timer: ReturnType<typeof setTimeout>
    const load = async () => {
      try {
        const [list, current] = await Promise.all([
          listHandsetSessions(search),
          selectedId ? getHandsetSession(selectedId) : Promise.resolve(null),
        ])
        if (cancelled) return
        if (!Array.isArray(list.sessions) || (selectedId && (!current?.session || !Array.isArray(current.events)))) {
          throw new Error('The session service returned incomplete information. Please refresh and try again.')
        }
        setSessions(list.sessions)
        setRecordingWarning(!!list.recording_error || list.recording_dropped > 0)
        setDetail(previous =>
          current && previous?.session.id === current.session.id
            ? {
                ...current,
                has_older: previous.events.length > current.events.length ? previous.has_older : current.has_older,
                events: [...new Map([...previous.events, ...current.events].map(e => [e.seq, e])).values()]
                  .sort((a, b) => a.seq - b.seq)
                  .slice(-2500),
              }
            : current
        )
        setError(null)
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : 'Session information is unavailable')
      } finally {
        if (!cancelled) {
          setLoading(false)
          timer = setTimeout(load, 3000)
        }
      }
    }
    setLoading(true)
    void load()
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [search, selectedId, refresh])

  const select = (id: string) => {
    setSelectedId(id)
    setDetail(null)
    setSelectedSeq(null)
    setConfirmation(null)
    setFilter('')
    setOutcomeReview('')
  }
  const run = async (action: SessionAction) => {
    if (!selectedId) return
    const id = selectedId
    setBusy(true)
    try {
      await controlHandsetSession(id, action, crypto.randomUUID(), outcomeReview.trim() || undefined)
      if (selection.current === id) {
        setConfirmation(null)
        setSelectedSeq(null)
        setRefresh(n => n + 1)
      }
    } catch (e) {
      if (selection.current === id) setError(e instanceof Error ? e.message : 'Session action failed')
    } finally {
      setBusy(false)
    }
  }
  const older = async () => {
    if (!detail) return
    const id = detail.session.id
    setBusy(true)
    try {
      const history = await getHandsetSession(id, detail.events[0]?.seq)
      if (selection.current === id)
        setDetail(current =>
          current
            ? {
                ...current,
                has_older: history.has_older,
                events: [...new Map([...history.events, ...current.events].map(e => [e.seq, e])).values()].sort(
                  (a, b) => a.seq - b.seq
                ),
              }
            : current
        )
    } catch (e) {
      setError(e instanceof Error ? e.message : 'History is unavailable')
    } finally {
      setBusy(false)
    }
  }
  const current = detail?.session
  const events = (detail?.events || []).filter(e => e.kind !== 'screen_rendered')
  const selected = events.find(e => e.seq === selectedSeq)
  const earlier = selected ? events.filter(e => e.seq <= selected.seq) : []
  const frame = [...earlier].reverse().find(e => e.kind === 'prompt')
  const response =
    frame &&
    [...earlier]
      .reverse()
      .find(e => e.kind === 'response_accepted' && e.data.request_id === frame.data.request?.request_id)
  const filtered = events.filter(e =>
    `${e.kind} ${eventText(e)} ${e.level}`.toLowerCase().includes(filter.toLowerCase())
  )
  const enabled = !!current && active(current) && !busy && !loading && !error
  const debug = !!current && current.debug_until > Date.now() / 1000

  return (
    <AdminPageShell maxWidth="max-w-[1600px]">
      <AdminHeader
        title="Handheld Sessions"
        description="Inspect an operator’s session, review its history, and recover a stuck process."
        actions={
          <button className={button} title="Refresh" disabled={loading || busy} onClick={() => setRefresh(n => n + 1)}>
            <RefreshCw size={16} />
          </button>
        }
      />
      <AdminErrorBanner message={error} />
      {error && (
        <p className="text-sm text-slate-500">
          Session data may be out of date. Controls are disabled until connection is restored.
        </p>
      )}
      {recordingWarning && (
        <div className="rounded border border-amber-300 bg-amber-50 p-3 text-sm">
          Some diagnostic events could not be saved. This history may contain gaps.
        </div>
      )}
      <div className="grid gap-4 xl:grid-cols-[300px_minmax(0,1fr)]">
        <aside className="space-y-3">
          <AdminSearchInput
            value={search}
            onChange={setSearch}
            placeholder="Search operators or processes…"
            inputClassName="w-full"
          />
          {!sessions.length && (
            <p className="p-3 text-sm text-slate-500">
              {loading ? 'Loading sessions…' : error ? 'Session list unavailable' : 'No recorded sessions found.'}
            </p>
          )}
          <div className="max-h-[75vh] space-y-2 overflow-auto">
            {sessions.map(session => (
              <button
                key={session.id}
                onClick={() => select(session.id)}
                className={`w-full rounded-lg border p-3 text-left ${selectedId === session.id ? 'border-indigo-500 bg-indigo-50' : 'border-slate-200 bg-white'}`}
              >
                <div className="font-medium text-slate-800">{session.username || `User ${session.user_id}`}</div>
                <div className="mt-1 text-sm text-slate-600">{session.process?.name || session.title}</div>
                <div className="mt-2 flex justify-between gap-2 text-xs text-slate-500">
                  <span className="capitalize">{label(session.status)}</span>
                  <span>{new Date(session.updated_at * 1000).toLocaleTimeString()}</span>
                </div>
              </button>
            ))}
          </div>
        </aside>
        {!current ? (
          <div className="rounded-lg border border-dashed p-12 text-center text-slate-500">
            {selectedId && loading ? 'Loading session…' : 'Select an operator to inspect their session.'}
          </div>
        ) : (
          <main className="min-w-0 space-y-4">
            <div className="rounded-lg border bg-white p-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h2 className="font-semibold text-slate-800">{current.username}</h2>
                  <p className="text-sm text-slate-500">
                    Started {time(current.created_at)} · {label(current.status)}
                  </p>
                </div>
                <div className="flex flex-wrap gap-2">
                  <button
                    className={button}
                    disabled={!enabled}
                    onClick={() => void run(debug ? 'debug_off' : 'debug_on')}
                  >
                    <Bug size={14} className="mr-1 inline" />
                    {debug ? 'Stop detailed logging' : 'Detailed logging · 15 min'}
                  </button>
                  <button className={button} disabled={!enabled} onClick={() => setConfirmation('reset')}>
                    Reset to menu
                  </button>
                  <button
                    className={`${button} text-red-700`}
                    disabled={!enabled}
                    onClick={() => setConfirmation('end')}
                  >
                    End session
                  </button>
                </div>
              </div>
              {debug && (
                <p className="mt-2 text-xs text-indigo-700">
                  Detailed logging expires {time(current.debug_until)}. Credentials are masked.
                </p>
              )}
              {current.status === 'resetting' && (
                <p role="status" className="mt-3 text-sm text-amber-800">
                  Waiting for the current operation to stop safely. New input is blocked.
                </p>
              )}
              {current.recovery_error && (
                <p role="alert" className="mt-3 text-sm text-red-700">
                  {current.recovery_error}
                </p>
              )}
              {current.work && (
                <div className="mt-3 text-sm text-slate-600">
                  <p>Equipment: {current.work.equipment_ids.join(', ') || 'None assigned'}</p>
                  {!!current.work.tasks.length && (
                    <p>
                      Work:{' '}
                      {current.work.tasks
                        .map(
                          task =>
                            `${task.reference || `Task ${task.id}`}${task.container_id ? ` (${task.container_id})` : ''}`
                        )
                        .join(', ')}
                    </p>
                  )}
                  {current.work.possibly_truncated && (
                    <p>Showing the first 100 assignments. Recovery rechecks all affected records.</p>
                  )}
                </div>
              )}
              {confirmation && (
                <div
                  role="dialog"
                  aria-label="Confirm session recovery"
                  className="mt-4 rounded border border-amber-300 bg-amber-50 p-4"
                >
                  <p className="text-sm">
                    {confirmation === 'end'
                      ? 'End this handset session and require a new sign-in?'
                      : 'Reset this process and return the operator to the menu?'}{' '}
                    Unsubmitted input will be lost. Committed warehouse work and equipment/container links will remain;
                    operator assignments will be released.
                  </p>
                  {!!current.unknown_operations.length && (
                    <div className="mt-3 space-y-2 text-sm">
                      <p>
                        These requests have uncertain outcomes. Check warehouse transactions and resolve them before
                        continuing.
                      </p>
                      <pre className="max-h-40 overflow-auto whitespace-pre-wrap break-all text-xs">
                        {JSON.stringify(current.unknown_operations, null, 2)}
                      </pre>
                      <label className="block">
                        Record what you checked and the confirmed outcome
                        <textarea
                          aria-label="Outcome review"
                          className="mt-1 w-full rounded border p-2"
                          maxLength={2000}
                          value={outcomeReview}
                          onChange={e => setOutcomeReview(e.target.value)}
                        />
                      </label>
                    </div>
                  )}
                  <div className="mt-3 flex gap-2">
                    <button
                      className={button}
                      disabled={!enabled || (!!current.unknown_operations.length && outcomeReview.trim().length < 10)}
                      onClick={() => void run(confirmation)}
                    >
                      Confirm {confirmation === 'end' ? 'end session' : 'reset'}
                    </button>
                    <button className={button} disabled={busy} onClick={() => setConfirmation(null)}>
                      Cancel
                    </button>
                  </div>
                </div>
              )}
            </div>
            <div className="grid items-start gap-4 lg:grid-cols-[minmax(250px,0.8fr)_minmax(0,1.2fr)]">
              <section className="space-y-3">
                <div className="flex items-center justify-between text-sm">
                  <span className="font-medium">{selected ? `Recorded step ${selected.seq}` : 'Current screen'}</span>
                  <button className={button} onClick={() => setSelectedSeq(null)}>
                    <Radio size={14} className="mr-1 inline" />
                    Live
                  </button>
                </div>
                <RecordedHandsetScreen
                  title={selected ? frame?.data.header || 'Recorded screen' : current.title}
                  request={selected ? frame?.data.request || null : current.current_request}
                  response={response?.data.input}
                />
                <p className="text-xs text-slate-500">Read-only reconstruction. Unsubmitted typing is not recorded.</p>
                {selected && (
                  <div className="flex gap-2">
                    <button
                      aria-label="Previous event"
                      className={button}
                      disabled={events.indexOf(selected) <= 0}
                      onClick={() => setSelectedSeq(events[events.indexOf(selected) - 1].seq)}
                    >
                      <ArrowLeft size={16} />
                    </button>
                    <button
                      aria-label="Next event"
                      className={button}
                      disabled={events.indexOf(selected) >= events.length - 1}
                      onClick={() => setSelectedSeq(events[events.indexOf(selected) + 1].seq)}
                    >
                      <ArrowRight size={16} />
                    </button>
                  </div>
                )}
                <details className="rounded border bg-white p-3" key={`${current.id}-${selectedSeq ?? 'live'}`}>
                  <summary className="cursor-pointer text-sm font-medium">Technical details</summary>
                  <pre className="mt-3 max-h-[420px] overflow-auto whitespace-pre-wrap break-all text-xs text-slate-700">
                    {JSON.stringify(
                      selected || {
                        session_id: current.id,
                        process: current.process,
                        unknown_operations: current.unknown_operations,
                      },
                      null,
                      2
                    )}
                  </pre>
                </details>
              </section>
              <section className="min-w-0 rounded-lg border bg-white">
                <div className="flex flex-wrap items-center gap-2 border-b p-3">
                  <h3 className="mr-auto text-sm font-semibold">Activity timeline</h3>
                  <input
                    aria-label="Filter events"
                    className="rounded border px-2 py-1 text-sm"
                    placeholder="Filter events…"
                    value={filter}
                    onChange={e => setFilter(e.target.value)}
                  />
                </div>
                {events.some((event, index) => index > 0 && event.seq !== events[index - 1].seq + 1) && (
                  <p className="border-b bg-amber-50 p-3 text-xs text-amber-800">
                    There are gaps in this recording. Some events were not saved or have expired.
                  </p>
                )}
                {!detail?.has_older && events[0]?.seq > 1 && (
                  <p className="border-b p-3 text-xs text-slate-500">
                    The beginning of this session is no longer available under the history retention limit.
                  </p>
                )}
                {detail?.has_older && events.length < 2500 && (
                  <button
                    className="w-full border-b p-2 text-sm text-indigo-700"
                    disabled={busy}
                    onClick={() => void older()}
                  >
                    Load earlier events
                  </button>
                )}
                <div className="max-h-[620px] overflow-auto">
                  {filtered.length ? (
                    filtered.map(event => (
                      <button
                        key={event.seq}
                        onClick={() => setSelectedSeq(event.seq)}
                        className={`block w-full border-b px-3 py-3 text-left last:border-0 ${selectedSeq === event.seq ? 'bg-indigo-50' : 'hover:bg-slate-50'}`}
                      >
                        <div className="flex justify-between gap-3 text-xs">
                          <span
                            className={`font-medium capitalize ${event.level === 'error' ? 'text-red-700' : 'text-slate-600'}`}
                          >
                            {label(event.kind)}
                          </span>
                          <span className="shrink-0 text-slate-400">
                            {new Date(event.at * 1000).toLocaleTimeString()} · {event.seq}
                          </span>
                        </div>
                        <p className="mt-1 truncate text-sm text-slate-800">{eventText(event)}</p>
                      </button>
                    ))
                  ) : (
                    <p className="p-4 text-sm text-slate-500">
                      {filter ? 'No matching events.' : 'Waiting for recorded activity…'}
                    </p>
                  )}
                </div>
              </section>
            </div>
          </main>
        )}
      </div>
    </AdminPageShell>
  )
}
