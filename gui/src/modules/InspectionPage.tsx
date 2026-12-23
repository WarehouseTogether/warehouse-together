import React, { useEffect, useRef, useState } from 'react'
import {
  inspectionGet,
  inspectionList,
  inspectionPost,
  type InspectionState,
  type InspectionConfig,
  type InspectionStep,
} from '../lib/inspection'

export function InspectionAnswer({
  step,
  value,
  onChange,
  disabled = false,
}: {
  step: InspectionStep
  value: any
  onChange: (v: any) => void
  disabled?: boolean
}) {
  const cfg = step.configuration
  const cls = 'w-full border border-slate-300 rounded-lg px-3 py-3 bg-white'
  if (cfg.answer_type === 'boolean')
    return (
      <div className="flex gap-3">
        {[true, false].map(v => (
          <button
            type="button"
            key={String(v)}
            disabled={disabled}
            aria-pressed={value === v}
            className={`px-6 py-3 rounded-lg border ${value === v ? 'bg-indigo-600 text-white' : 'bg-white'}`}
            onClick={() => onChange(v)}
          >
            {v ? 'Yes' : 'No'}
          </button>
        ))}
      </div>
    )
  if (cfg.answer_type === 'choice')
    return (
      <select
        aria-label={step.label}
        disabled={disabled}
        className={cls}
        value={value ?? ''}
        onChange={e => onChange(e.target.value)}
      >
        <option value="">Select an answer…</option>
        {(cfg.options || []).map((o: string) => (
          <option key={o}>{o}</option>
        ))}
      </select>
    )
  if (cfg.answer_type === 'number')
    return (
      <div className="flex items-center gap-3">
        <input
          aria-label={step.label}
          disabled={disabled}
          className={cls}
          type="number"
          step="any"
          value={value ?? ''}
          onChange={e => onChange(e.target.value)}
        />
        <span>{cfg.unit}</span>
      </div>
    )
  return (
    <textarea
      aria-label={step.label}
      disabled={disabled}
      className={cls}
      rows={4}
      value={value ?? ''}
      onChange={e => onChange(e.target.value)}
    />
  )
}

export default function InspectionPage({
  pageName,
  urlParams,
  pageConfig,
}: {
  pageName: string
  urlParams: URLSearchParams
  pageConfig?: any
}) {
  pageConfig = pageConfig?.config || pageConfig
  const [state, setState] = useState<InspectionState | null>(null)
  const [types, setTypes] = useState<InspectionConfig['types']>([])
  const [kind, setKind] = useState(urlParams.get('inspection_type') || pageConfig?.inspection?.default_type || 'QC')
  const [answer, setAnswer] = useState<any>(null)
  const [location, setLocation] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [reason, setReason] = useState('')
  const pending = useRef<{ signature: string; key: string } | null>(null)
  const inspectionId = urlParams.get('inspection_id')
  const inventoryId = urlParams.get('inventory_id')
  const returnPage = pageConfig?.inspection?.return_page || 'qc_queue'
  useEffect(() => {
    let cancelled = false
    setState(null)
    setError('')
    setBusy(true)
    pending.current = null
    const load = inspectionId
      ? inspectionGet<InspectionState>(`/${inspectionId}`).then(x => {
          if (!cancelled) setState(x)
        })
      : inspectionList<InspectionConfig['types'][number]>('/types?filter[active]=true').then(x => {
          if (!cancelled) setTypes(x)
        })
    load
      .catch(e => {
        if (!cancelled) setError(e.message)
      })
      .finally(() => {
        if (!cancelled) setBusy(false)
      })
    return () => {
      cancelled = true
    }
  }, [inspectionId, inventoryId])
  const step = state?.current_step
  useEffect(() => {
    setAnswer(null)
    setLocation('')
    pending.current = null
  }, [state?.id, step?.step_code])
  const act = async (path: string, payload: Record<string, any>) => {
    setBusy(true)
    setError('')
    const signature = JSON.stringify({ path, ...payload })
    if (pending.current?.signature !== signature) pending.current = { signature, key: crypto.randomUUID() }
    try {
      const next = await inspectionPost<InspectionState>(path, { ...payload, request_key: pending.current.key })
      setState(next)
      pending.current = null
      if (!state && next.inspection_required)
        window.history.replaceState(null, '', `#/pages/${encodeURIComponent(pageName)}?inspection_id=${next.id}`)
    } catch (e: any) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  const reload = async () => {
    if (state?.id) {
      setBusy(true)
      try {
        setState(await inspectionGet<InspectionState>(`/${state.id}`))
        setError('')
      } catch (e: any) {
        setError(e.message)
      } finally {
        setBusy(false)
      }
    }
  }
  return (
    <div className="max-w-3xl mx-auto p-4 space-y-5">
      <div className="flex justify-between items-center">
        <h1 className="text-xl font-semibold text-slate-900">{pageConfig?.header?.title || 'Inspect stock'}</h1>
        <a className="text-indigo-700 text-sm" href={`#/pages/${encodeURIComponent(returnPage)}`}>
          Back to QC
        </a>
      </div>
      {error && (
        <div role="alert" className="p-3 rounded bg-red-50 text-red-800">
          {error}
          {state?.id && (
            <button className="underline ml-3" onClick={reload} disabled={busy}>
              Reload progress
            </button>
          )}
        </div>
      )}
      {!state ? (
        <div className="bg-white border rounded-xl p-5 space-y-4">
          <p>
            Start or resume inspection for stock row <strong>{inventoryId || '—'}</strong>.
          </p>
          <label className="block">
            Inspection type
            <select
              aria-label="Inspection type"
              className="block border rounded p-2 w-full mt-1"
              value={kind}
              onChange={e => setKind(e.target.value)}
            >
              {types.map(t => (
                <option key={t.id} value={t.id}>
                  {t.name}
                </option>
              ))}
            </select>
          </label>
          <button
            className="bg-indigo-600 text-white rounded-lg px-4 py-2 disabled:opacity-50"
            disabled={busy || !inventoryId || !kind}
            onClick={() => act('', { inventory_id: Number(inventoryId), inspection_type: kind })}
          >
            {busy ? 'Loading…' : 'Start / resume inspection'}
          </button>
        </div>
      ) : !state.inspection_required ? (
        <p className="p-5 bg-white rounded border">{state.message}</p>
      ) : (
        <>
          <div className="bg-slate-50 border rounded-xl p-4 grid grid-cols-2 gap-2 text-sm">
            <div>
              <strong>{state.subject.product_id}</strong>
              <div>Owner: {state.subject.owner_id}</div>
            </div>
            <div>
              Quantity: {state.subject.quantity} {state.subject.base_uom_code}
              <div>Container: {state.subject.container_id || 'Loose stock'}</div>
            </div>
            <div>Location: {state.subject.location_id}</div>
            <div>
              Inspection #{state.id} · {state.status}
            </div>
          </div>
          {step && (
            <section className="bg-white border rounded-xl p-6 space-y-5">
              <p className="text-xs uppercase tracking-wide text-slate-500">
                {state.profile.name} · Step {state.profile.steps.findIndex(s => s.step_code === step.step_code) + 1} of{' '}
                {state.profile.steps.length}
              </p>
              <h2 className="text-lg font-semibold">{step.label}</h2>
              {step.configuration.help && <p className="text-slate-600">{step.configuration.help}</p>}
              {step.step_type === 'QUESTION' && (
                <InspectionAnswer step={step} value={answer} onChange={setAnswer} disabled={busy} />
              )}
              {step.configuration.action === 'MOVE_STOCK' && (
                <div className="space-y-3">
                  <p>
                    Move only these {state.subject.quantity} units to <strong>{step.configuration.location_id}</strong>.
                    Remove the selected goods from their container and place them as loose stock at the destination.
                  </p>
                  <label className="block">
                    Confirm destination
                    <input
                      aria-label="Confirm destination"
                      className="block w-full border rounded p-3 mt-1"
                      value={location}
                      disabled={busy}
                      onChange={e => setLocation(e.target.value)}
                    />
                  </label>
                </div>
              )}
              {step.configuration.action === 'SET_CONDITION' && (
                <p>
                  Set these {state.subject.quantity} units to <strong>{step.configuration.condition_code}</strong>.
                </p>
              )}
              {step.configuration.action === 'SET_OUTCOME' && (
                <p>
                  Record outcome: <strong>{step.configuration.outcome}</strong>
                </p>
              )}
              <button
                disabled={busy}
                className="bg-indigo-600 text-white px-5 py-3 rounded-lg disabled:opacity-50"
                onClick={() =>
                  act(`/${state.id}/steps`, {
                    revision: state.revision,
                    step_code: step.step_code,
                    answer,
                    confirm_location: location,
                  })
                }
              >
                {busy ? 'Saving…' : step.configuration.action === 'MOVE_STOCK' ? 'Confirm move' : 'Save and continue'}
              </button>
            </section>
          )}
          {state.can_finish && (
            <button
              className="bg-indigo-600 text-white px-5 py-3 rounded-lg"
              disabled={busy}
              onClick={() => act(`/${state.id}/steps`, { revision: state.revision, step_code: '__finish__' })}
            >
              Finish inspection · {state.outcome}
            </button>
          )}
          {!step && !state.can_finish && state.status !== 'COMPLETED' && state.status !== 'CANCELLED' && (
            <p role="alert">
              This branch has no outcome. Cancel this attempt and ask a configurator to correct the profile.
            </p>
          )}
          {state.status === 'COMPLETED' && (
            <p className="p-4 bg-green-50 rounded text-green-900">Inspection completed · {state.outcome}</p>
          )}
          {pageConfig?.inspection?.show_completed_steps !== false && (
            <details className="border rounded-lg p-4">
              <summary className="cursor-pointer font-medium">Saved progress and results</summary>
              <div className="mt-3 space-y-3">
                {state.results.map(r => (
                  <div key={r.step_code} className="border-t pt-2 text-sm">
                    <strong>{state.profile.steps.find(s => s.step_code === r.step_code)?.label}</strong> · {r.status}
                    <div>
                      {r.result.answer !== undefined
                        ? String(r.result.answer)
                        : r.result.outcome || r.result.location_id || ''}
                    </div>
                    {r.completed_at && (
                      <div className="text-slate-500">
                        {new Date(r.completed_at).toLocaleString()} · {r.channel} · User {r.completed_by ?? 'system'}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </details>
          )}
          {['PENDING', 'IN_PROGRESS'].includes(state.status) && (
            <details className="border rounded-lg p-4">
              <summary>Cancel this inspection</summary>
              <p className="text-sm my-2">Completed stock movements are retained. Cancellation does not undo them.</p>
              <input
                aria-label="Cancellation reason"
                placeholder="Reason"
                className="border rounded p-2 w-full"
                value={reason}
                onChange={e => setReason(e.target.value)}
              />
              <button
                disabled={busy || !reason.trim()}
                className="mt-3 text-red-700 underline"
                onClick={() => act(`/${state.id}/cancel`, { revision: state.revision, reason })}
              >
                Cancel inspection
              </button>
            </details>
          )}
        </>
      )}
    </div>
  )
}
