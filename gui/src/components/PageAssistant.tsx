/// <reference types="vite/client" />
import React, { useEffect, useRef, useState } from 'react'
import { WandSparkles } from 'lucide-react'
import type { PageConfig } from '../lib/api'
import { http, HttpError } from '../lib/http'
import { usePageSystem } from '../providers/PageSystemContext'

type Proposal = {
  config: PageConfig['config']
  model: string
  references?: string[]
  resources?: string[]
  summary: string
  changes: { op?: string; path: string; before: unknown; after: unknown }[]
  /** Server-side checks on the proposed config: empty fields, request buttons that do not match their API. */
  checks?: string[]
  run?: RunUsage
}
/** Tokens counted by the server for everything one Generate starts. */
type RunUsage = { used: number; limit: number }

// crypto.randomUUID is unavailable on plain HTTP, which many warehouse networks use.
function newRunId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join('')
}

/** Current page URL parameters, so the assistant previews the same record the user is looking at. */
function currentPageParams(): Record<string, string> {
  const params = new URLSearchParams(window.location.hash.split('?')[1] || '')
  ;['view', 'show_views', '_preview_draft'].forEach(key => params.delete(key))
  return Object.fromEntries(params)
}
type Draft = Proposal & { draftId: number; rows?: Record<string, unknown>[]; columns?: string[]; stale?: boolean }
type Props = {
  draftId?: number
  setVersion?: (id?: number) => void
  onPreview: (page: PageConfig | null) => void
  page: PageConfig
  onClose: () => void
  onPublished: () => void
}
const primary =
  'inline-flex items-center justify-center gap-2 rounded-lg bg-slate-800 px-3 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-50'
const secondary = 'rounded-lg border bg-white px-3 py-2 text-sm font-medium hover:bg-slate-50 disabled:opacity-50'
const examples: Record<string, string> = {
  dashboard: 'Make the first two cards half width and move the last card to the top.',
  table: 'Put Status first and rename it to Order status.',
  widget: 'Change the chart colour to teal and refresh every minute.',
  form: 'Place the labels above the inputs and use a compact two-column layout.',
}

// Only measure boxes. Never collect field values, row text, screenshots or HTML.
export function layoutSnapshot(root: Element | null) {
  if (!root) return []
  const origin = root.getBoundingClientRect()
  return Array.from(
    root.querySelectorAll('[data-widget-tile],[data-layout-column],[data-layout-span-md],[data-design-item]')
  )
    .slice(0, 120)
    .map(el => {
      const r = el.getBoundingClientRect()
      return [r.left - origin.left, r.top - origin.top, r.width, r.height, Number(el.scrollWidth > el.clientWidth)].map(
        Math.round
      )
    })
}

// Only read the dedicated error message. Never collect the expanded HTTP
// details, input values, page text, table rows or raw URL parameters.
export function renderCheck(root: Element | null) {
  const errors = Array.from(root?.querySelectorAll('[role="alert"]') || [])
    .slice(0, 3)
    .map(node => {
      const category = node.getAttribute('data-page-error')
      const message = category
        ? node.querySelector('[data-error-message]')?.textContent
        : Array.from(node.childNodes)
            .filter(n => n.nodeType === Node.TEXT_NODE)
            .map(n => n.textContent)
            .join(' ')
      const status = node.getAttribute('data-status')
      return (
        [category, status && 'HTTP ' + status, message?.split(/\n|\[SQL:|Traceback/i)[0].trim()]
          .filter(Boolean)
          .join(' · ')
          .slice(0, 400) || 'Page alert'
      )
    })
  return {
    hasAlert: errors.length > 0,
    errors,
    hasBadges: !!root?.querySelector('[data-status-severity]'),
    workbenchReady: !!root?.querySelector('[data-workbench]'),
  }
}

async function waitForPreview(root: Element | null, id: number, signal: AbortSignal) {
  if (!root) return
  for (let i = 0; i < 150; i++) {
    await new Promise(resolve => setTimeout(resolve, 100))
    signal.throwIfAborted()
    if (
      root.getAttribute('data-preview-draft') === String(id) &&
      !root.querySelector('[aria-busy="true"],[data-page-loading]')
    )
      return
  }
  throw new Error('Draft preview is still loading. Check the page and retry.')
}

async function rendererSource(kind: string) {
  if (kind === 'report') return (await import('../modules/ReportPage.tsx?raw')).default
  if (kind === 'label')
    return (
      (await import('../modules/LabelPage.tsx?raw')).default +
      '\n' +
      (await import('../modules/editor/labelLayout.ts?raw')).default
    )
  if (kind === 'wave_order_selection') return (await import('../modules/WaveOrderSelection.tsx?raw')).default
  if (kind === 'process_flow') return (await import('../modules/ProcessFlowViewer.tsx?raw')).default
  if (kind === 'packing_bench') return (await import('../modules/PackingBench.tsx?raw')).default
  if (kind === 'inbound_schedule') return (await import('../modules/InboundSchedulePage.tsx?raw')).default
  if (kind === 'agent') return (await import('../modules/AgentPage.tsx?raw')).default
  if (kind === 'record') return (await import('../modules/RecordPage.tsx?raw')).default
  if (kind === 'timeline') return (await import('../modules/TimelinePage.tsx?raw')).default
  if (kind === 'matrix')
    return (
      (await import('../modules/MatrixPage.tsx?raw')).default +
      '\n' +
      (await import('./PageParameterBar.tsx?raw')).default
    )
  if (kind === 'workbench')
    return (
      (await import('../modules/WorkbenchPage.tsx?raw')).default +
      '\n' +
      (await import('../lib/workbenchConfig.ts?raw')).default
    )
  if (kind === 'inspection') return (await import('../modules/InspectionPage.tsx?raw')).default
  if (kind === 'builtin') return (await import('../modules/BuiltInScreen.tsx?raw')).default
  if (kind === 'warehouse_3d') return (await import('../modules/Warehouse3DPage.tsx?raw')).default
  if (kind === 'table')
    return (
      (await import('./core/StatusBadge.tsx?raw')).default +
      '\n// DynamicTable.tsx\n' +
      (await import('../modules/DynamicTable.tsx?raw')).default
    )
  if (kind === 'dashboard' || kind === 'widget') return (await import('../modules/DashboardPage.tsx?raw')).default
  return (
    (await import('../lib/formLayout.ts?raw')).default +
    '\n// DynamicForm.tsx\n' +
    (await import('../modules/DynamicForm.tsx?raw')).default
  )
}

export default function PageAssistant({ page, onPreview, onPublished, onClose, draftId, setVersion }: Props) {
  const { showFlash } = usePageSystem()
  const [base] = useState(page)
  const [history, setHistory] = useState<Draft[]>([])
  const [model, setModel] = useState('gemini-3.1-flash-lite')
  const [prompt, setPrompt] = useState('')
  const [includeSql, setIncludeSql] = useState(true)
  const [includeLayout, setIncludeLayout] = useState(true)
  const [source, setSource] = useState(true)
  const [includeDatabase, setIncludeDatabase] = useState(true)
  const [includeApi, setIncludeApi] = useState(true)
  const [reference, setReference] = useState('')
  const [reader, setReader] = useState('')
  const [includeLibrary, setIncludeLibrary] = useState(true)
  const [fullJson, setFullJson] = useState(true)
  const [status, setStatus] = useState('')
  const [usage, setUsage] = useState<RunUsage>()
  const [looking, setLooking] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [editor, setEditor] = useState<'patch' | 'document' | null>(null)
  const [input, setInput] = useState('')
  const controller = useRef<AbortController>()
  const last = history[history.length - 1]
  const kind = base.page.type.toLowerCase()
  const query = kind === 'table' || kind === 'widget'
  const config = last?.config ?? base.config
  const url = '/gui/page/' + encodeURIComponent(base.page.name) + '/assistant'
  const version = base.version.id
  useEffect(() => () => controller.current?.abort(), [])
  useEffect(() => {
    if (!draftId || draftId === last?.draftId) return
    const request = new AbortController()
    setBusy(true)
    setStatus('Opening draft…')
    http
      .post<Draft>(url, { action: 'load_draft', version, config: base.config, draftId }, { signal: request.signal })
      .then(d => {
        if (request.signal.aborted) return
        setHistory([{ ...d, changes: [], model: 'Saved', summary: 'Reopened draft' }])
        setStatus(d.stale ? 'Live page has changed. Start a new draft.' : 'Draft loaded')
      })
      .catch(e => {
        if (!request.signal.aborted) setError(e.message)
      })
      .finally(() => {
        if (!request.signal.aborted) setBusy(false)
      })
    return () => request.abort()
  }, [draftId, last?.draftId, version, url, base])
  useEffect(() => {
    onPreview(last ? { ...base, previewDraftId: last.draftId, config: last.config, previewRows: last.rows } : null)
    const canvas = document.querySelector('[data-page-canvas]')
    if (last) canvas?.setAttribute('inert', '')
    return () => canvas?.removeAttribute('inert')
  }, [base, last, onPreview])

  async function run(action: 'suggest' | 'patch' | 'publish') {
    if (busy) return
    if (action === 'publish' && (!last || last.stale)) return
    const request = new AbortController()
    controller.current = request
    const post = <T,>(body: Record<string, unknown>) =>
      http.post<T>(url, { version, config, ...body }, { signal: request.signal })
    const runId = newRunId()
    if (action === 'suggest') setUsage(undefined)
    let lookupResults: unknown[] = []
    const repairHistory: string[] = []
    async function suggest(body: Record<string, unknown>): Promise<Proposal> {
      type Lookup = {
        lookupResults: unknown[]
        resources: string[]
        finishLookups: boolean
        compacted?: boolean
        run?: RunUsage
      }
      let compactLookups = lookupResults.length > 0
      const log: string[] = []
      const seen = new Set<string>()
      let finishLookups: boolean = false
      setLooking(true)
      try {
        while (true) {
          const response: Proposal | Lookup = await post<Proposal | Lookup>({
            ...body,
            runId,
            stepLookups: true,
            repairHistory: [...repairHistory],
            compactLookups,
            lookupResults,
            finishLookups,
          })
          request.signal.throwIfAborted()
          if (response.run) setUsage(response.run)
          if (!('lookupResults' in response)) return { ...response, resources: [...log, ...(response.resources || [])] }
          if (finishLookups) throw new Error('Repeated lookup. Try a more specific request.')
          compactLookups = false
          lookupResults = response.lookupResults
          const fresh: string[] = response.resources.filter(item => !seen.has(item.toLowerCase()))
          fresh.forEach(item => seen.add(item.toLowerCase()))
          log.push(...fresh)
          if (response.compacted) log.push('Earlier lookups compacted')
          finishLookups = response.finishLookups || !fresh.length
          setStatus(
            finishLookups
              ? 'Finishing with the references found…'
              : (response.compacted ? 'Context compacted · ' : '') + 'Lookup ' + seen.size + ' · ' + fresh.join(', ')
          )
        }
      } finally {
        setLooking(false)
      }
    }
    setError('')
    setBusy(true)
    try {
      if (action === 'publish') {
        const canvas = document.querySelector('[data-page-canvas]')
        await waitForPreview(canvas, last.draftId, request.signal)
        const check = renderCheck(canvas)
        if (check.hasAlert) throw new Error(check.errors.join(' | '))
        setStatus('Publishing…')
        await post({ action: 'publish_draft', draftId: last.draftId })
        showFlash('Page published')
        onPublished()
        return
      }
      let current = config
      let feedback = ''
      let reviewing = false
      let previous: Proposal | undefined
      const tried = new Set([JSON.stringify(config)])
      const rejected = new Set<string>()
      // Protocol slips (repeats, empty answers, rejected edits) go back to the model as warnings.
      // Stop only after several in a row without a new draft.
      const MAX_WARNINGS = 4
      let warnings = 0
      const warn = (message: string) => {
        warnings++
        if (warnings > MAX_WARNINGS)
          throw new Error('Stopped after ' + MAX_WARNINGS + ' warnings without progress. ' + message)
        feedback = 'Warning: ' + message
        repairHistory.push(('Warning · ' + message).slice(0, 400))
        setStatus('Warning ' + warnings + '/' + MAX_WARNINGS + ' sent to the model…')
      }
      for (let attempt = 0; ; attempt++) {
        request.signal.throwIfAborted()
        previous = undefined
        const root = document.querySelector('[data-page-canvas]')
        setStatus(reviewing ? 'Reviewing rendered changes…' : attempt ? 'Repairing draft…' : 'Preparing draft…')
        try {
          const proposal = await (action === 'suggest' ? suggest : post<Proposal>)(
            action === 'patch'
              ? {
                  action,
                  operations:
                    editor === 'document' ? [{ op: 'replace', path: '', value: JSON.parse(input) }] : JSON.parse(input),
                }
              : {
                  action,
                  config: current,
                  prompt,
                  feedback,
                  model,
                  includeSql: query && includeSql,
                  fullJson,
                  includeLibrary: fullJson && includeLibrary,
                  referencePage: fullJson && includeLibrary ? reference.trim() : undefined,
                  includeApi,
                  includeDatabase: includeDatabase && (fullJson || (query && includeSql)),
                  includeRenderer: source,
                  pageParams: currentPageParams(),
                  layout: includeLayout ? layoutSnapshot(root) : [],
                  renderCheck: includeLayout ? renderCheck(root) : undefined,
                }
          )
          if (action === 'suggest' && !proposal.changes.length && renderCheck(root).hasAlert) {
            reviewing = false
            warn('You returned no edits, but the page still shows errors: ' + renderCheck(root).errors.join(' | '))
            continue
          }
          if (action === 'suggest' && !proposal.changes.length && proposal.checks?.length) {
            reviewing = false
            warn('You returned no edits, but these checks still fail: ' + proposal.checks.join(' | '))
            continue
          }
          if (!proposal.changes.length && renderCheck(root).hasAlert)
            throw new Error([proposal.summary, ...renderCheck(root).errors].join(' · '))
          if (reviewing && !proposal.changes.length) {
            if (proposal.resources?.length)
              setHistory(items =>
                items.map((step, i) =>
                  i === items.length - 1
                    ? { ...step, resources: [...(step.resources || []), ...(proposal.resources || [])] }
                    : step
                )
              )
            setStatus('Draft saved · ' + proposal.summary)
            setPrompt('')
            return
          }
          reviewing = false
          if (!proposal.changes.length) throw new Error(proposal.summary || 'No changes suggested.')
          setStatus(query ? 'Checking SQL and saving…' : 'Validating and saving…')
          if (action === 'suggest') {
            const signature = JSON.stringify(proposal.config)
            if (tried.has(signature)) {
              warn(
                'Your edits recreate an earlier draft that did not work' +
                  (renderCheck(root).errors.length ? ' (' + renderCheck(root).errors.join(' | ') + ')' : '') +
                  '. Do not repeat it: take a different approach, or look up what you need first. Repeated edits: ' +
                  JSON.stringify(proposal.changes.map(({ path, after }) => ({ path, after }))).slice(0, 500)
              )
              continue
            }
            tried.add(signature)
          }
          previous = proposal
          const draft = await post<Draft>({ action: 'save_draft', config: proposal.config })
          if (request.signal.aborted) return
          const saved = { ...proposal, ...draft }
          warnings = 0
          setHistory(h => [...h, saved])
          setVersion?.(saved.draftId)
          current = saved.config
          setEditor(null)
          setStatus('Checking rendered page…')
          await waitForPreview(root, saved.draftId, request.signal)
          const check = renderCheck(root)
          if (action === 'suggest') {
            const paths = proposal.changes
              .map(c => c.path || '/')
              .join(', ')
              .slice(0, 170)
            const outcome = includeLayout ? check.errors.join(' | ') || 'No page alerts' : 'Saved'
            repairHistory.push(('Draft #' + saved.draftId + ' changed ' + paths + ' · ' + outcome).slice(0, 400))
          }
          if (check.hasAlert) {
            const reason = check.errors.join(' | ')
            if (action === 'suggest' && includeLayout) {
              feedback =
                'Saved draft rendered with errors. Diagnose these messages and repair the current configuration. If the record is ineligible, explain the blocker without bypassing validation. ' +
                reason
              continue
            }
            throw new Error(reason)
          }
          if (action === 'suggest' && saved.checks?.length) {
            feedback =
              'Saved draft renders without page alerts, but these checks fail. Fix them without breaking working behaviour: ' +
              saved.checks.join(' | ')
            continue
          }
          if (action === 'suggest') {
            reviewing = true
            feedback =
              'Review the current draft against the original request. The configuration passed validation' +
              (query ? ' and SQL checks' : '') +
              '. No page alert detected. Return empty edits and confirm in the summary if satisfied. Only patch remaining issues. Already applied: ' +
              proposal.changes.map(c => c.path).join(', ')
            continue
          }
          setStatus('Draft saved · ' + proposal.summary)
          return
        } catch (e) {
          if (action !== 'suggest' || !(e instanceof HttpError) || e.status !== 400) throw e
          reviewing = false
          const failure = JSON.stringify([e.message, previous?.changes])
          const repeated = rejected.has(failure)
          rejected.add(failure)
          if (repeated) warn('This exact edit was already rejected. Change approach. ' + e.message)
          else {
            feedback = e.message
            repairHistory.push(('Rejected edit · ' + feedback).slice(0, 400))
          }
          if (previous)
            feedback +=
              ' Failed edits: ' +
              JSON.stringify(previous.changes.map(({ path, after }) => ({ path, after }))).slice(0, 600)
        }
      }
    } catch (e) {
      if (!request.signal.aborted) {
        setError(e instanceof Error ? e.message : 'Unable to create draft')
        setStatus('')
      }
    } finally {
      setBusy(false)
    }
  }
  return (
    <section
      aria-label="AI page designer"
      className="fixed bottom-16 right-4 z-40 w-[26rem] max-w-[calc(100vw-2rem)] max-h-[70vh] overflow-auto rounded-2xl border bg-white p-3 shadow-xl text-sm text-slate-700 space-y-2"
    >
      <div className="flex items-center gap-2">
        <WandSparkles size={16} />
        {editor ? (
          <strong>{editor === 'patch' ? 'JSON Patch' : 'Page JSON'}</strong>
        ) : (
          <textarea
            autoFocus
            rows={2}
            aria-label="Describe a change"
            placeholder={last ? 'Refine this draft…' : examples[kind] || 'Describe a change to this page…'}
            disabled={busy}
            className="flex-1 min-w-0 resize-y rounded-lg border-0 p-1 text-sm"
            maxLength={2000}
            value={prompt}
            onChange={e => setPrompt(e.target.value)}
            onKeyDown={e => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing && prompt.trim()) {
                e.preventDefault()
                void run('suggest')
              }
            }}
          />
        )}
        {looking && (
          <button
            className={secondary}
            onClick={() => {
              controller.current?.abort()
              setStatus('Stopped')
            }}
          >
            Stop
          </button>
        )}
        <button className="ml-auto text-xl text-slate-500" aria-label="Close" disabled={busy} onClick={onClose}>
          ×
        </button>
      </div>
      {editor ? (
        <>
          <textarea className="w-full h-48 text-xs font-mono" value={input} onChange={e => setInput(e.target.value)} />
          <button disabled={busy} onClick={() => setEditor(null)}>
            Cancel
          </button>{' '}
          <button disabled={busy} className={primary} onClick={() => run('patch')}>
            Save draft
          </button>
        </>
      ) : (
        <>
          <div className="flex items-center gap-2">
            <details className="flex-1 text-xs">
              <summary className="cursor-pointer">Options</summary>
              <div className="flex flex-col gap-2 py-2">
                <select
                  aria-label="Model"
                  className="rounded-md border px-2 py-1"
                  value={model}
                  disabled={!!busy}
                  onChange={e => setModel(e.target.value)}
                >
                  <option value="gemini-3.1-flash-lite">Gemini 3.1 Flash-Lite</option>
                  <option value="gemini-3.5-flash-lite">Gemini 3.5 Flash-Lite</option>
                  <option value="gpt-6-luna">GPT-6 Luna</option>
                  <option value="openai">OpenAI · server default</option>
                </select>
                <label>
                  <input
                    type="checkbox"
                    checked={includeLayout}
                    disabled={!!busy}
                    onChange={e => setIncludeLayout(e.target.checked)}
                  />{' '}
                  Layout and visible error messages
                </label>
                {query && (
                  <label>
                    <input
                      type="checkbox"
                      checked={includeSql || fullJson}
                      disabled={!!busy || fullJson}
                      onChange={e => setIncludeSql(e.target.checked)}
                    />{' '}
                    Include SQL
                  </label>
                )}
                <label>
                  <input
                    type="checkbox"
                    checked={fullJson}
                    disabled={!!busy}
                    onChange={e => setFullJson(e.target.checked)}
                  />{' '}
                  Full JSON
                </label>
                <label title="Find WMS tables, columns and active lookup codes and check SELECT queries without returning records">
                  <input
                    type="checkbox"
                    checked={includeDatabase && (fullJson || (query && includeSql))}
                    disabled={busy || !(fullJson || (query && includeSql))}
                    onChange={e => setIncludeDatabase(e.target.checked)}
                  />{' '}
                  Database tools
                </label>
                <label title="Share published page names, parameters and relevant layouts for linking and design examples">
                  <input
                    type="checkbox"
                    checked={fullJson && includeLibrary}
                    disabled={busy || !fullJson}
                    onChange={e => setIncludeLibrary(e.target.checked)}
                  />{' '}
                  Page library
                </label>
                <label>
                  <input
                    type="checkbox"
                    checked={source}
                    disabled={!!busy}
                    onChange={e => setSource(e.target.checked)}
                  />{' '}
                  Renderer source
                </label>
                <div className="flex gap-3">
                  <label>
                    <input
                      type="checkbox"
                      checked={includeApi}
                      disabled={busy}
                      onChange={e => setIncludeApi(e.target.checked)}
                    />{' '}
                    API docs
                  </label>
                  <a className="underline" href="/api/swagger" target="_blank" rel="noreferrer">
                    Public API
                  </a>
                  <a className="underline" href="/api/swagger-engine" target="_blank" rel="noreferrer">
                    Engine API
                  </a>
                </div>
                {fullJson && includeLibrary && (
                  <input
                    aria-label="Published reference page name"
                    placeholder="Optional page name to include its full JSON"
                    className="rounded-md border px-2 py-1"
                    value={reference}
                    disabled={busy}
                    onChange={e => {
                      setReference(e.target.value)
                      setReader('')
                    }}
                  />
                )}
                <div className="flex gap-3">
                  <button
                    type="button"
                    className="underline"
                    disabled={busy}
                    onClick={() =>
                      rendererSource(kind)
                        .then(setReader)
                        .catch(() => setError('Unable to load source'))
                    }
                  >
                    View full renderer
                  </button>
                  {fullJson && includeLibrary && reference.trim() && (
                    <button
                      type="button"
                      className="underline"
                      disabled={busy}
                      onClick={async () => {
                        setError('')
                        setReader('')
                        try {
                          const data = await http.post<{ config: unknown }>(url, {
                            version,
                            config,
                            action: 'library_page',
                            referencePage: reference.trim(),
                          })
                          setReader(JSON.stringify(data.config, null, 2))
                        } catch (e) {
                          setError(e instanceof Error ? e.message : 'Unable to load page')
                        }
                      }}
                    >
                      View reference JSON
                    </button>
                  )}
                  {reader && (
                    <button className="ml-auto underline" onClick={() => setReader('')}>
                      Hide code
                    </button>
                  )}
                </div>
                {reader && (
                  <textarea
                    aria-label="Read-only code"
                    readOnly
                    value={reader}
                    wrap="off"
                    className="w-full h-64 rounded-lg bg-slate-50 font-mono text-xs p-2"
                  />
                )}
                <p className="text-slate-500">
                  The assistant can look up enabled references on demand. Review changes shows which tools it used.
                </p>
                <button
                  disabled={busy}
                  onClick={() => {
                    setEditor('patch')
                    setInput('[]')
                  }}
                >
                  Patch
                </button>
                <button
                  disabled={busy}
                  onClick={() => {
                    setEditor('document')
                    setInput(JSON.stringify(config, null, 2))
                  }}
                >
                  Edit JSON
                </button>
              </div>
            </details>
            <button className={primary} disabled={busy || !prompt.trim() || last?.stale} onClick={() => run('suggest')}>
              Generate draft
            </button>
          </div>
          <p className="text-xs text-slate-500">
            Sends{' '}
            {fullJson ? 'page JSON including SQL and actions' : includeSql && query ? 'settings and SQL' : 'settings'}
            {fullJson && includeLibrary ? ', page names, parameters and selected layouts' : ''}
            {fullJson && includeLibrary && reference.trim() ? ', reference JSON including SQL and actions' : ''}
            {includeLayout ? ', layout and error messages' : ''}
            {includeApi ? ', matching API docs' : ''}
            {includeDatabase && (fullJson || (query && includeSql)) ? ', database metadata and SQL diagnostics' : ''}
            {source ? ' and renderer source' : ''} to {model === 'openai' ? 'OpenAI' : 'Gemini'} until the draft passes
            review, progress stops, the token limit is reached or you stop it. Each model call may increase cost.
          </p>
        </>
      )}
      {status && (
        <p role="status" className="text-xs">
          {status}
        </p>
      )}
      {usage && !editor && (
        <p className="text-xs text-slate-500">
          {usage.used.toLocaleString()} of {usage.limit.toLocaleString()} tokens used in this run
        </p>
      )}
      {error && (
        <p role="alert" className="text-xs text-amber-800">
          {error}
        </p>
      )}
      {last && !editor && (
        <div className="flex items-center gap-2 text-xs">
          <span className="mr-auto">
            Draft #{last.draftId}
            {last.rows ? ' · ' + last.rows.length + ' sample rows' : ''}
          </span>
          <button
            className={secondary}
            disabled={busy}
            onClick={() => {
              setHistory(history.slice(0, -1))
              setVersion?.(history[history.length - 2]?.draftId)
              setError('')
              setStatus('')
            }}
          >
            Undo
          </button>
          <button disabled={busy || last.stale || !!error} className={primary} onClick={() => run('publish')}>
            Push to live
          </button>
        </div>
      )}
      {last && (
        <details className="text-xs">
          <summary className="cursor-pointer">
            Review changes · {history.length} {history.length === 1 ? 'step' : 'steps'}
          </summary>
          {history.map((step, i) => (
            <div key={i} className="my-2 space-y-1">
              <p>
                {step.model} · {step.summary}
                {step.resources?.length ? (
                  <span className="block text-slate-500">{step.resources.join(' · ')}</span>
                ) : null}
                {step.references?.length ? (
                  <span className="block text-slate-500">Reference layouts · {step.references.join(', ')}</span>
                ) : null}
              </p>
              {step.changes.map((edit, j) => (
                <div key={j} className="p-2 border rounded-lg break-all">
                  <code>
                    {edit.op} {edit.path || 'Entire page'}
                  </code>
                  <div className="whitespace-pre-wrap text-rose-700">− {JSON.stringify(edit.before)}</div>
                  <div className="whitespace-pre-wrap text-emerald-700">+ {JSON.stringify(edit.after)}</div>
                </div>
              ))}
            </div>
          ))}
        </details>
      )}
    </section>
  )
}
