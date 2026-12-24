import React, { useEffect, useState } from 'react'
import { http } from '../lib/http'
import { buildPageHash } from '../lib/linkBuilder'

export const USAGE_REPORTS = '/gui/admin/usage-reports'

export type UsageReportStatus = {
  blocked_by: string | null
  on: boolean
  show_notice: boolean
  installation_id: string | null
  sent_at: string | null
  sent: Record<string, unknown> | null
  next_report: Record<string, unknown> | null
}

/**
 * Tells administrators that usage reports are on before the first one is sent.
 * The server sends nothing until a day after this has been on screen.
 */
export default function UsageReportNotice() {
  const [shown, setShown] = useState(false)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let current = true
    http
      .get<UsageReportStatus>(USAGE_REPORTS)
      .then(status => current && setShown(Boolean(status?.show_notice)))
      .catch(() => {}) // everything else works without it
    return () => {
      current = false
    }
  }, [])
  useEffect(() => {
    if (shown) http.post(`${USAGE_REPORTS}/notice-shown`, {}).catch(() => {})
  }, [shown])

  const choose = async (action: 'off' | 'dismiss-notice') => {
    try {
      await http.post(`${USAGE_REPORTS}/${action}`, {})
      setShown(false)
    } catch {
      setFailed(true)
    }
  }

  if (!shown) return null
  const button = 'rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-medium text-slate-700 hover:bg-slate-50'
  return (
    <section
      aria-label="Usage reports"
      className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-indigo-100 bg-indigo-50 px-4 py-3 text-sm text-slate-700"
    >
      <p className="min-w-[16rem] flex-1">
        This system sends the Warehouse Together team a small weekly report: its version, rough size and which features
        are used. It never includes names, products, order details or stock.{' '}
        <a
          href={buildPageHash('admin_usage_reports', new URLSearchParams())}
          className="font-medium text-indigo-700 underline"
        >
          See exactly what is sent
        </a>
        {failed && (
          <span role="alert" className="ml-2 text-red-700">
            Your choice was not saved. Try again.
          </span>
        )}
      </p>
      <button type="button" className={button} onClick={() => void choose('off')}>
        Turn off
      </button>
      <button type="button" className={button} onClick={() => void choose('dismiss-notice')}>
        Keep on
      </button>
    </section>
  )
}
