import { useEffect, useRef, useState } from 'react'
import { Activity, AlertTriangle, CheckCircle2 } from 'lucide-react'
import { AdminPageShell, AdminRefreshButton, AdminSecondaryButton as Button } from '../components/admin/AdminLayout'
import { http } from '../lib/http'
import { confirmDialog } from '../lib/dialogs'
import { listSchedulerJobs, runSchedulerJob, type SchedulerJob } from '../lib/api'

const base = '/gui/admin/operations'
const panel = 'rounded-lg border border-slate-200 bg-white p-4 space-y-3'
const link = 'text-indigo-700 hover:underline'
const input = 'rounded border border-slate-300 px-3 py-2 text-sm'
const date = (stamp: string) => new Date(stamp).toLocaleString()
type Print = { id: string; printer: number; copies: number; status: string }
type Overview = {
  metrics: Record<string, number>
  alerts: { title: string; page?: string; ids: string[]; more: boolean }[]
  checked: string
  prints: Print[]
  more_prints: boolean
  worker_age?: number | null
}
type Check = { rule: string; count: number; examples: { id: string; actual: string; expected: string }[] }
type Volume = { name: string; code?: number; count: number; last: string }
type IntegrationActivity = {
  commands: Volume[]
  events: Volume[]
  failures: { route: string; code: number; at: string }[]
}
type Trace = {
  shipments: Record<string, string>[]
  more_shipments: boolean
  more: boolean
  rows: Record<string, string>[]
}

function TraceSearch() {
  const [kind, setKind] = useState('inventory')
  const [value, setValue] = useState('')
  const [data, setData] = useState<Trace>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function search(field: string, ref: string) {
    setKind(field)
    setValue(ref)
    setBusy(true)
    setData(undefined)
    setError('')
    try {
      setData(await http.get<Trace>(base + '/trace?' + new URLSearchParams({ kind: field, value: ref })))
    } catch {
      setError('Unable to trace that reference. Check the ID and try again.')
    } finally {
      setBusy(false)
    }
  }
  return (
    <section className={panel}>
      <div className="flex justify-between">
        <h2 className="font-semibold">Stock trace</h2>
        <a className={link} href="#/pages/itl">
          Inventory transaction log ↗
        </a>
      </div>
      <form
        className="flex flex-wrap gap-2"
        onSubmit={e => {
          e.preventDefault()
          void search(kind, value)
        }}
      >
        <select
          aria-label="Reference type"
          className={input}
          disabled={busy}
          value={kind}
          onChange={e => {
            setKind(e.target.value)
            setData(undefined)
          }}
        >
          {[
            'inventory',
            'serial',
            'lot',
            'receipt',
            'container',
            'product',
            'transaction',
            'request',
            'order',
            'shipment',
          ].map(k => (
            <option key={k} value={k}>
              {k[0].toUpperCase() + k.slice(1)}
            </option>
          ))}
        </select>
        <input
          aria-label="Exact reference"
          placeholder="Exact reference"
          className={input}
          disabled={busy}
          value={value}
          maxLength={255}
          onChange={e => {
            setValue(e.target.value)
            setData(undefined)
          }}
        />
        <Button type="submit" disabled={busy || !value.trim()}>
          {busy ? 'Searching…' : 'Find movements'}
        </Button>
      </form>
      <p className="text-slate-500">
        Search across owners. Select a transaction to see related stock changes, including splits and merges.
      </p>
      {error && <p role="alert">{error}</p>}
      {data && data.shipments.length > 0 && (
        <div className="space-y-2">
          <h3 className="font-semibold">Shipment lines {data.more_shipments && '· latest 100'}</h3>
          {data.shipments.map((s, i) => (
            <div className="border-t pt-2" key={i}>
              Shipment {s.outbound_shipment_id} · {s.status} · Order {s.order_id_snapshot} · {s.owner_id_snapshot} ·{' '}
              {s.quantity} × {s.product_id_snapshot} {s.lot_code_snapshot && ' · Lot ' + s.lot_code_snapshot}{' '}
              {s.serial_number_snapshot && ' · Serial ' + s.serial_number_snapshot}
            </div>
          ))}
        </div>
      )}
      {data && (kind === 'order' || kind === 'shipment') && (
        <p>Movements include the full history of source inventory IDs, which can include other orders.</p>
      )}
      {data &&
        (data.rows.length === 0 ? (
          <p>No matching movements.</p>
        ) : (
          <div className="overflow-auto">
            {data.more && <p>Showing the latest 100 movements.</p>}
            <table className="w-full text-left whitespace-nowrap">
              <thead>
                <tr>
                  {[
                    'When',
                    'Transaction',
                    'Inventory',
                    'Product / serial',
                    'Location',
                    'Container',
                    'Receipt',
                    'Units',
                    'Operator',
                  ].map(h => (
                    <th key={h} className="p-2">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.rows.map((r, i) => (
                  <tr key={i} className="border-t [&>td]:p-2">
                    <td>
                      {date(r.changed_at)}
                      <br />
                      {r.change_type || r.event_type}
                    </td>
                    <td>
                      <button disabled={busy} className={link} onClick={() => search('transaction', r.transaction_id)}>
                        {r.transaction_id}
                      </button>
                    </td>
                    <td>
                      <button disabled={busy} className={link} onClick={() => search('inventory', r.inventory_id)}>
                        {r.inventory_id}
                      </button>
                    </td>
                    <td>
                      {r.to_product_id || r.from_product_id}
                      <br />
                      {r.serial_number}
                    </td>
                    {['location_id', 'container_id', 'receipt_id', 'quantity'].map(k => (
                      <td key={k}>
                        {r['from_' + k] ?? '—'} → {r['to_' + k] ?? '—'}
                      </td>
                    ))}
                    <td>{r.changed_by_username || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
    </section>
  )
}

export default function Operations() {
  const [view, setView] = useState('Overview')
  const [overview, setOverview] = useState<Overview>()
  const [jobs, setJobs] = useState<SchedulerJob[]>()
  const [handset, setHandset] = useState<boolean>()
  const [checks, setChecks] = useState<Check[]>()
  const [integration, setIntegration] = useState<IntegrationActivity>()
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [loading, setLoading] = useState(false)
  const refreshing = useRef(false)
  async function refresh() {
    if (refreshing.current) return
    refreshing.current = true
    setLoading(true)
    try {
      await Promise.all([
        http
          .get<Overview>(base + '/overview')
          .then(setOverview)
          .catch(() => setOverview(undefined)),
        listSchedulerJobs()
          .then(setJobs)
          .catch(() => setJobs(undefined)),
        http
          .get<{ available: boolean }>(base + '/handset')
          .then(d => setHandset(d.available))
          .catch(() => setHandset(false)),
      ])
    } finally {
      refreshing.current = false
      setLoading(false)
    }
  }
  useEffect(() => {
    void refresh()
    const timer = setInterval(() => {
      if (!document.hidden) void refresh()
    }, 60000)
    return () => clearInterval(timer)
  }, [])
  async function perform(work: () => Promise<string>) {
    setBusy(true)
    setNotice('')
    try {
      setNotice(await work())
    } catch (e) {
      setNotice(e instanceof Error ? e.message : 'Request failed. Check the current state before retrying.')
    } finally {
      setBusy(false)
    }
  }
  async function resolve(job: Print, action: string) {
    const message =
      action === 'replace'
        ? 'Confirm the worker has stopped and no output was printed. This will queue all ' +
          job.copies +
          ' copies again.'
        : 'Confirm you have checked all physical copies and the worker is finished.'
    if (!(await confirmDialog(message))) return
    await perform(async () => {
      const result = await http.post<{ replacement?: string }>(base + '/prints/' + job.id, {
        action,
        status: job.status,
        checked: true,
      })
      await refresh()
      return result.replacement ? 'Queued replacement #' + result.replacement : 'Physical output confirmed.'
    })
  }
  const warnings =
    jobs?.filter(
      j => j.overdue || j.consecutive_failures || (j.running_seconds ?? 0) > 600 || j.history?.[0]?.summary?.issues
    ) ?? []
  const tabs = ['Overview', 'Integrity', 'Scheduler', 'Integrations', 'Stock trace']
  function volumes(title: string, rows: Volume[]) {
    return (
      <section className={panel}>
        <h2 className="font-semibold">{title}</h2>
        {!rows.length && <p>No records in this window.</p>}
        {rows.map(r => (
          <div key={r.name + r.code} className="flex flex-wrap justify-between gap-3 border-t pt-2">
            <span>
              {r.name} {r.code && ' · HTTP ' + r.code}
            </span>
            <span>
              {r.count} · Last {date(r.last)}
            </span>
          </div>
        ))}
      </section>
    )
  }
  return (
    <AdminPageShell>
      <div className="space-y-4 text-sm text-slate-800">
        <div className="flex items-center justify-between">
          <h1 className="text-xl font-semibold">Warehouse operations</h1>
          <div className="flex items-center gap-3 text-slate-500">
            {loading ? 'Checking…' : overview ? 'Updated ' + date(overview.checked) : 'Overview unavailable'}
            <AdminRefreshButton onClick={refresh} disabled={loading || busy} />
          </div>
        </div>
        <nav className="flex flex-wrap gap-4 border-b">
          {tabs.map(t => (
            <button
              key={t}
              aria-pressed={view === t}
              className={
                'border-b-2 pb-2 font-medium ' +
                (view === t ? 'border-indigo-600 text-indigo-700' : 'border-transparent text-slate-600')
              }
              onClick={() => {
                setView(t)
                setNotice('')
              }}
            >
              {t}
            </button>
          ))}
        </nav>
        {!loading && (!overview || !jobs || !handset || jobs.some(j => j.history_available === false)) && (
          <p role="alert" className="rounded bg-red-50 p-3 text-red-800">
            Unavailable ·{' '}
            {[
              !overview && 'Warehouse data',
              !jobs && 'Scheduler',
              !handset && 'Handset',
              jobs?.some(j => j.history_available === false) && 'History storage',
            ]
              .filter(Boolean)
              .join(', ')}
          </p>
        )}
        {warnings.length > 0 && (
          <button
            className="flex items-center gap-2 rounded bg-amber-50 p-3 text-amber-900"
            onClick={() => setView('Scheduler')}
          >
            <AlertTriangle size={16} />
            Check scheduled work · {warnings.map(j => j.id).join(', ')}
          </button>
        )}
        {notice && (
          <p role="status" className="rounded bg-indigo-50 p-3">
            {notice}
          </p>
        )}
        {view === 'Overview' && overview && (
          <>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
              {Object.entries(overview.metrics).map(([k, v]) => (
                <div className={panel} key={k}>
                  <div className="text-slate-500">{k}</div>
                  <div className="text-2xl font-semibold tabular-nums">{v.toLocaleString()}</div>
                </div>
              ))}
            </div>
            <section className={panel}>
              <h2 className="font-semibold">Exceptions</h2>
              {!overview.alerts.length && <p>No current warehouse alerts.</p>}
              {overview.alerts.map(a => (
                <div className="flex flex-wrap justify-between gap-2 border-t pt-3" key={a.title}>
                  <strong className="text-amber-800">{a.title}</strong>
                  <span>
                    {a.ids.join(', ')}
                    {a.more ? ' and more' : ''}
                  </span>
                  {a.page && (
                    <a className={link} href={'#/pages/' + a.page}>
                      Review ↗
                    </a>
                  )}
                </div>
              ))}
              <div className="flex flex-wrap gap-4">
                <a className={link} href="#/pages/problem_orders">
                  Problem orders ↗
                </a>
                <a className={link} href="#/admin/settings/lifecycle">
                  Diagnose and recalculate statuses ↗
                </a>
                <a className={link} href="#/admin/handset-sessions">
                  Handset recovery ↗
                </a>
              </div>
            </section>
            <section className={panel}>
              <h2 className="font-semibold">Print delivery</h2>
              {overview.worker_age == null ? (
                <p>No worker poll recorded.</p>
              ) : (
                <p className={overview.worker_age > 180 ? 'text-amber-800 font-medium' : ''}>
                  {overview.worker_age > 180 ? 'Check print worker · ' : ''}Last poll {overview.worker_age} seconds ago
                </p>
              )}
              <p>
                Failed jobs and work waiting over 10 minutes. Check physical output before taking action. Replacements
                use a new job ID.
              </p>
              {!overview.prints.length && <p>No outstanding print alerts.</p>}
              {overview.prints.map(j => (
                <div key={j.id} className="flex flex-wrap items-center gap-3 border-t pt-2">
                  <span className="mr-auto">
                    #{j.id} · Printer {j.printer} · {j.copies} copies · {j.status}
                  </span>
                  {j.status === 'queued' ? (
                    <a className={link} href="#/admin/printing/printers">
                      Check printer ↗
                    </a>
                  ) : (
                    <>
                      <Button disabled={busy || loading} onClick={() => resolve(j, 'printed')}>
                        Confirm printed
                      </Button>
                      <Button disabled={busy || loading} onClick={() => resolve(j, 'replace')}>
                        Authorise reprint
                      </Button>
                    </>
                  )}
                </div>
              ))}
              {overview.more_prints && <p>Showing the oldest 50 jobs.</p>}
            </section>
            <div className="flex flex-wrap gap-4 text-slate-600">
              <Activity size={17} />
              Web and database available {jobs && ' · Scheduler available'} {handset && ' · Handset available'}
              <a className={link} href="#/admin/logs">
                View logs ↗
              </a>
            </div>
          </>
        )}
        {view === 'Integrity' && (
          <section className={panel}>
            <div className="flex flex-wrap justify-between items-center gap-2">
              <h2 className="font-semibold">Inventory integrity</h2>
              <Button
                disabled={busy}
                onClick={() =>
                  perform(async () => {
                    setChecks(undefined)
                    setChecks(await http.get<Check[]>(base + '/integrity'))
                    return 'Checked ' + new Date().toLocaleString()
                  })
                }
              >
                {busy ? 'Checking…' : 'Run checks'}
              </Button>
            </div>
            <p>Read-only scan. Each rule shows up to 25 affected IDs. Review before making any adjustments.</p>
            {checks?.map(c => (
              <details key={c.rule} className="border-t pt-3">
                <summary className="cursor-pointer">
                  {c.rule} ·{' '}
                  <strong className={c.count ? 'text-amber-800' : 'text-emerald-700'}>{c.count} flagged</strong>
                </summary>
                {c.examples.map(e => (
                  <p className="p-2" key={e.id}>
                    {e.id} · Actual {e.actual} · Expected limit {e.expected}
                  </p>
                ))}
              </details>
            ))}
          </section>
        )}
        {view === 'Scheduler' && (
          <section className={panel}>
            <div className="flex justify-between">
              <h2 className="font-semibold">Recent executions</h2>
              <a className={link} href="#/admin/scheduler">
                Manage jobs ↗
              </a>
            </div>
            <p>Latest 20 runs per job. Review the scheduler log for failure details.</p>
            {jobs?.length === 0 && <p>No scheduled jobs configured.</p>}
            {jobs?.map(j => (
              <details key={j.id} className="border-t py-2">
                <summary className="cursor-pointer">
                  <strong>{j.id}</strong> ·{' '}
                  {j.running
                    ? 'Running ' + j.running_seconds + 's'
                    : j.paused
                      ? 'Paused'
                      : j.overdue
                        ? 'Overdue'
                        : 'Scheduled'}{' '}
                  · {j.consecutive_failures || 0} consecutive failures · Last success{' '}
                  {j.last_success ? date(j.last_success) : 'unknown'}
                </summary>
                <div className="my-3 space-y-2">
                  {j.history?.map(h => (
                    <div key={h.started} className="flex gap-2">
                      {h.error ? (
                        <AlertTriangle className="text-red-600" size={16} />
                      ) : (
                        <CheckCircle2 className="text-emerald-600" size={16} />
                      )}
                      {date(h.started)} · {h.manual ? 'Manual' : 'Scheduled'} ·{' '}
                      {h.duration_ms == null ? 'Duration unknown' : h.duration_ms + ' ms'} · {h.error || 'Success'}{' '}
                      {Object.entries(h.summary ?? {})
                        .map(([k, v]) => k.replace(/_/g, ' ') + ' ' + v)
                        .join(' · ')}
                    </div>
                  ))}
                </div>
                <Button
                  disabled={busy || j.running}
                  onClick={async () => {
                    if (await confirmDialog('Run ' + j.id + ' now? This can change warehouse data.'))
                      await perform(async () => {
                        try {
                          await runSchedulerJob(j.id)
                          return 'Run completed.'
                        } catch {
                          return 'Run could not be confirmed. Check execution history and logs before retrying.'
                        } finally {
                          await refresh()
                        }
                      })
                  }}
                >
                  Run now
                </Button>
              </details>
            ))}
          </section>
        )}
        {view === 'Integrations' && (
          <>
            <section className={panel}>
              <p>
                Past 24 hours · Up to 100 groups per list. Counts cover recorded commands and warehouse events.
                Rolled-back calls and external delivery acknowledgements are excluded.
              </p>
              <Button
                disabled={busy}
                onClick={() =>
                  perform(async () => {
                    setIntegration(undefined)
                    setIntegration(await http.get<IntegrationActivity>(base + '/integrations'))
                    return 'Updated ' + new Date().toLocaleString()
                  })
                }
              >
                Load activity
              </Button>
            </section>
            {integration && (
              <>
                <section className={panel}>
                  <h2 className="font-semibold">API key failures</h2>
                  <p>Latest 25 in the current web log, including rejected keys. Log rotation limits this history.</p>
                  {!integration.failures.length && <p>No matching failures recorded.</p>}
                  {integration.failures.map((failure, index) => (
                    <div key={index} className="flex flex-wrap gap-3 border-t pt-2">
                      <strong className="text-amber-800">HTTP {failure.code}</strong>
                      <span>{failure.route}</span>
                      <span className="ml-auto">{date(failure.at)}</span>
                    </div>
                  ))}
                </section>
                {volumes('Recorded commands', integration.commands)}
                {volumes('Warehouse events', integration.events)}
              </>
            )}
          </>
        )}
        {view === 'Stock trace' && <TraceSearch />}
      </div>
    </AdminPageShell>
  )
}
