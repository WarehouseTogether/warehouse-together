import React, { useCallback, useEffect, useState } from 'react'
import { AdminPageShell, AdminSecondaryButton as Button } from '../components/admin/AdminLayout'
import { http } from '../lib/http'
import { USAGE_REPORTS, type UsageReportStatus } from '../components/UsageReportNotice'

const BLOCKED: Record<string, string> = {
  not_configured: 'This version does not send usage reports.',
  demo: 'The public demo never sends usage reports.',
  debug: 'A server in debug mode never sends usage reports.',
  environment: 'Blocked by WT_USAGE_REPORTS in the .env file on the server.',
}

const Report = ({ title, value }: { title: string; value: Record<string, unknown> }) => (
  <section>
    <h2 className="font-semibold text-slate-900">{title}</h2>
    <pre className="mt-2 overflow-auto rounded-lg border border-slate-200 bg-white p-4 text-xs text-slate-700">
      {JSON.stringify(value, null, 2)}
    </pre>
  </section>
)

/** What is sent to the Warehouse Together team each week, and the off switch. */
export default function UsageReports() {
  const [status, setStatus] = useState<UsageReportStatus>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    try {
      setStatus(await http.get<UsageReportStatus>(USAGE_REPORTS))
      setError('')
    } catch {
      setError('Usage reports could not be loaded. Try again.')
    }
  }, [])
  useEffect(() => void load(), [load])

  const change = async (action: 'on' | 'off') => {
    setBusy(true)
    try {
      await http.post(`${USAGE_REPORTS}/${action}`, {})
      await load()
    } catch {
      setError('Your choice was not saved. Try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <AdminPageShell>
      <div className="max-w-3xl space-y-6 text-sm text-slate-600">
        <p>
          Once a week this system tells the Warehouse Together team which version it runs, roughly how big it is and
          which features are used. Names, addresses, products, order details and stock are never included. Reports go to
          PostHog, an analytics service, and are stored in the EU.
        </p>
        {error && (
          <p role="alert" className="text-red-700">
            {error}
          </p>
        )}
        {status && (
          <>
            <div className="flex flex-wrap items-center gap-4">
              <p className="font-medium text-slate-900">
                {status.blocked_by ? BLOCKED[status.blocked_by] : `Usage reports are ${status.on ? 'on' : 'off'}.`}
              </p>
              {!status.blocked_by && (
                <Button disabled={busy} onClick={() => void change(status.on ? 'off' : 'on')}>
                  {status.on ? 'Turn off' : 'Turn on'}
                </Button>
              )}
            </div>
            {status.installation_id && (
              <p>
                This system’s random ID is <code>{status.installation_id}</code>. Give it to the team if you want its
                past reports deleted.
              </p>
            )}
            {status.next_report && (
              <Report
                title={status.on ? 'The next report, as it stands now' : 'What a report would contain'}
                value={status.next_report}
              />
            )}
            {status.sent && status.sent_at && (
              <Report title={`Last sent ${new Date(status.sent_at).toLocaleString()}`} value={status.sent} />
            )}
          </>
        )}
      </div>
    </AdminPageShell>
  )
}
