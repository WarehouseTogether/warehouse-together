import React, { useEffect, useState } from 'react'
import { Smartphone } from 'lucide-react'
import { Modal } from '../components/core/Modal'
import { http } from '../lib/http'
import type { HandsetProcessInstall } from '../lib/api'

export type HandsetHandoffStep = {
  label: string
  description?: string
  processKey?: string
  scriptLocation?: string
}

// The handset substitutes an installation's display name for the last path
// segment while retaining its numbered shortcut. Show that same label here.
export function handsetMenuLabel(install: HandsetProcessInstall) {
  const parts = (install.menu_path || '').split('/').filter(Boolean)
  const final = parts.pop() || ''
  const prefix = final.match(/^(\d+\.)\s*/)?.[1]
  const name = install.display_name.trim() || final || 'Process'
  parts.push(prefix && !/^\d+\.\s*/.test(name) ? `${prefix} ${name}` : name)
  return parts.join(' / ')
}

export default function HandsetProcessHandoff({
  step,
  handsetToken,
  onClose,
  onOpenHandset,
}: {
  step: HandsetHandoffStep
  handsetToken?: string | null
  onClose: () => void
  onOpenHandset: (installId?: number) => void
}) {
  const [installs, setInstalls] = useState<HandsetProcessInstall[]>([])
  const hasTarget = Boolean(step.processKey || step.scriptLocation)
  const [loading, setLoading] = useState(Boolean(hasTarget && handsetToken))
  const [error, setError] = useState<string | null>(null)
  const [retry, setRetry] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    setInstalls([])
    setError(null)
    if (!hasTarget || !handsetToken) {
      setLoading(false)
      return () => controller.abort()
    }
    setLoading(true)
    // Use the same role-filtered list as the handset menu. Never resolve a
    // deployment-specific install ID from the administrative process list.
    http
      .get<HandsetProcessInstall[]>('/handset/user/self/process-installs', {
        headers: { 'X-Handset-Token': handsetToken },
        signal: controller.signal,
      })
      .then(rows => {
        if (controller.signal.aborted) return
        setInstalls(
          rows.filter(
            row =>
              row.active &&
              row.process?.active &&
              ((step.processKey && row.process.process_key === step.processKey) ||
                ((!step.processKey || !row.process.process_key) &&
                  step.scriptLocation &&
                  row.process.script_location === step.scriptLocation))
          )
        )
      })
      .catch(() => {
        if (!controller.signal.aborted)
          setError('Could not load the handset processes available to you. Try again or open the handset menu.')
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })
    return () => controller.abort()
  }, [step.processKey, step.scriptLocation, hasTarget, handsetToken, retry])

  return (
    <Modal
      isOpen
      onClose={onClose}
      title={step.label}
      maxWidth="max-w-xl"
      footer={
        <button
          type="button"
          onClick={() => onOpenHandset()}
          className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-sm text-slate-700 hover:bg-slate-50"
        >
          Open handset menu
        </button>
      }
    >
      <div className="space-y-4" role="dialog" aria-label={`${step.label} handset options`}>
        {step.description && <p className="text-sm text-slate-600">{step.description}</p>}
        {loading && (
          <p role="status" className="text-sm text-slate-600">
            Loading your handset processes…
          </p>
        )}
        {error && (
          <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">
            <p>{error}</p>
            <button type="button" onClick={() => setRetry(value => value + 1)} className="mt-2 font-medium underline">
              Try again
            </button>
          </div>
        )}
        {!loading && !error && hasTarget && !installs.length && (
          <p className="text-sm text-slate-600">
            No matching handset process is available for your account. Ask an administrator to check your access and the
            installed processes.
          </p>
        )}
        {installs.length > 0 && (
          <>
            <p className="text-sm text-slate-600">
              Choose the handset process below. Its current menu location is shown so you can also find it on a physical
              handset.
            </p>
            <div className="space-y-2">
              {installs.map(install => (
                <button
                  key={install.id}
                  type="button"
                  onClick={() => onOpenHandset(install.id)}
                  className="flex w-full items-start gap-3 rounded-xl border border-slate-200 p-3 text-left hover:border-indigo-300 hover:bg-indigo-50 focus:outline-none focus:ring-2 focus:ring-indigo-500"
                >
                  <Smartphone aria-hidden="true" className="mt-0.5 h-5 w-5 flex-shrink-0 text-indigo-600" />
                  <span className="min-w-0">
                    <span className="block font-medium text-slate-800">Open {install.display_name}</span>
                    <span className="block break-words text-xs text-slate-500">{handsetMenuLabel(install)}</span>
                  </span>
                </button>
              ))}
            </div>
          </>
        )}
        <p className="text-xs text-slate-500">
          Complete or cancel any process already running in the handset before starting another.
        </p>
      </div>
    </Modal>
  )
}
