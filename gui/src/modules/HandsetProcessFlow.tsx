import React, { useEffect, useMemo, useState } from 'react'
import ReactFlow, { Background, Controls, Handle, MarkerType, MiniMap, Position, type Edge, type Node } from 'reactflow'
import 'reactflow/dist/style.css'
import { Pencil } from 'lucide-react'
import {
  forkHandsetProcessInstall,
  getHandsetProcessFlow,
  getHandsetProcessFlowSource,
  type HandsetFlowSource,
  type HandsetProcessInstall,
  type HandsetFlowCondition,
  updateHandsetProcessFlowText,
  type HandsetFlowNode,
  type HandsetFlowScreen,
  type HandsetFlowText,
  type HandsetProcessFlow as Flow,
} from '../lib/api'
import HandsetScreenNode, { anchorFor, screenNodeSize } from './HandsetScreenNode'
import { FLOW_COLUMN_WIDTH, flowEdgeRole, layoutHandsetFlow, rankHandsetFlow } from '../lib/handsetFlowLayout'

// Room for the back / exit badges that the tidy view puts under a node.
const nodeSizeWithBadges = (node: HandsetFlowNode) => {
  const size = screenNodeSize(node)
  return { width: size.width, height: size.height + 24 }
}

const KIND_NAMES: Record<HandsetFlowNode['kind'], string> = {
  function: 'Function',
  stage: 'Stage',
  external: 'Shared flow',
  exit: 'End',
  unknown: 'Decided at runtime',
}

/** Screen text with each runtime value shown as a chip. */
function ScreenText({ text }: { text: HandsetFlowText }) {
  const parts: React.ReactNode[] = []
  let rest = text.text || ''
  ;(text.placeholders || []).forEach((placeholder, index) => {
    const marker = `{${placeholder}}`
    const at = rest.indexOf(marker)
    if (at < 0) return
    parts.push(rest.slice(0, at))
    parts.push(
      <code key={index} className="rounded bg-blue-100 px-1 text-[0.85em] text-blue-800">
        {placeholder}
      </code>
    )
    rest = rest.slice(at + marker.length)
  })
  parts.push(rest)
  return <span className="whitespace-pre-wrap break-words">{parts}</span>
}

/** Where a stage can go that the tidy view does not draw as an arrow. */
type HiddenRoutes = { back: string[]; loop: boolean; exit: boolean }

function HiddenRouteBadges({ routes }: { routes: HiddenRoutes }) {
  return (
    <div className="mt-1 flex flex-wrap gap-1 text-[10px]" data-testid="handset-flow-badges">
      {routes.back.map(label => (
        <span
          key={label}
          title={`Can go back to ${label}`}
          className="break-all rounded bg-slate-200 px-1 text-slate-700"
        >
          ← {label}
        </span>
      ))}
      {routes.loop && (
        <span title="Can repeat itself" className="rounded bg-slate-200 px-1 text-slate-700">
          ↻ repeats
        </span>
      )}
      {routes.exit && (
        <span title="Can end the process" className="rounded bg-slate-700 px-1 text-white">
          exit
        </span>
      )}
    </div>
  )
}

type FlowView = 'tidy' | 'full'
const VIEW_KEY = 'handsetFlowView'

function storedView(): FlowView {
  try {
    return sessionStorage.getItem(VIEW_KEY) === 'full' ? 'full' : 'tidy'
  } catch {
    return 'tidy'
  }
}

// Connection points are not drawn: a dot on every control and edge made passing lines look attached.
const HANDLE_STYLE: React.CSSProperties = {
  width: 1,
  height: 1,
  minWidth: 0,
  minHeight: 0,
  border: 'none',
  background: 'transparent',
}

/** A diagram node: arrows arrive on the left and leave from the right edge or from a control inside. */
function FlowNode({ data }: { data: { label: React.ReactNode } }) {
  return (
    <>
      <Handle type="target" position={Position.Left} isConnectable={false} style={HANDLE_STYLE} />
      {data.label}
      <Handle type="source" id="out" position={Position.Right} isConnectable={false} style={HANDLE_STYLE} />
    </>
  )
}
const NODE_TYPES = { flow: FlowNode }

/** A connection point on a control of the miniature: Back leaves downwards, the rest to the right. */
const controlAnchor = (key: string) => (
  <Handle
    type="source"
    id={key}
    position={key === 'back' ? Position.Bottom : Position.Right}
    isConnectable={false}
    style={HANDLE_STYLE}
  />
)

function triggerText(triggers: string[]): string {
  return triggers.map(trigger => (trigger.startsWith('not:') ? `not ${trigger.slice(4)}` : trigger)).join(', ')
}

function settingValue(value: unknown): string {
  return value === true ? 'on' : value === false ? 'off' : value === null || value === '' ? '(blank)' : String(value)
}

function conditionText(conditions: HandsetFlowCondition[]): string {
  return conditions
    .map(({ setting, op, value }) =>
      op === 'truthy'
        ? `${setting} is on`
        : op === 'falsy'
          ? `${setting} is off`
          : `${setting} is ${op === 'ne' ? 'not ' : ''}${settingValue(value)}`
    )
    .join(' and ')
}

type SaveText = (text: HandsetFlowText, value: string) => Promise<void>

const SHARED_TEXT_NOTES: Partial<Record<NonNullable<HandsetFlowText['via']>, (name: string) => string>> = {
  constant: name => `This text is the constant ${name}, so the change applies everywhere it is used.`,
  parameter: name => `This is the default for ${name}; a caller may pass its own text instead.`,
}

/** One piece of screen text with an inline editor that saves back to the script. */
function EditableText({ text, onSave }: { text: HandsetFlowText; onSave: SaveText }) {
  const [draft, setDraft] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  if (draft === null) {
    return (
      <div className="group flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <ScreenText text={text} />
        </div>
        {text.span && (
          <button
            type="button"
            title="Edit text"
            aria-label="Edit text"
            onClick={() => {
              setError(null)
              setDraft(text.text || '')
            }}
            className="flex-shrink-0 rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <Pencil className="h-3.5 w-3.5" />
          </button>
        )}
      </div>
    )
  }

  const note = text.file
    ? `This text is in the shared flow ${text.file}, so the change applies to every process that uses it.`
    : text.via && text.name
      ? SHARED_TEXT_NOTES[text.via]?.(text.name)
      : null
  const save = async () => {
    setSaving(true)
    setError(null)
    try {
      await onSave(text, draft)
      setDraft(null)
    } catch (e: any) {
      setError(e?.message || 'Could not save the text')
    } finally {
      setSaving(false)
    }
  }
  return (
    <div className="space-y-2">
      <textarea
        aria-label="Screen text"
        value={draft}
        onChange={event => setDraft(event.target.value)}
        rows={Math.min(8, Math.max(2, draft.split('\n').length + 1))}
        className="w-full rounded-md border border-slate-300 p-2 text-sm text-slate-900 focus:border-blue-500 focus:outline-none"
        autoFocus
      />
      {(text.placeholders || []).length > 0 && (
        <div className="text-[11px] text-slate-500">
          Keep each of these values, in any position:{' '}
          {(text.placeholders || []).map((placeholder, index) => (
            <code key={index} className="mr-1 rounded bg-blue-100 px-1 text-blue-800">{`{${placeholder}}`}</code>
          ))}
        </div>
      )}
      {note && <div className="text-[11px] text-amber-700">{note}</div>}
      {error && <div className="rounded border border-red-200 bg-red-50 p-2 text-xs text-red-700">{error}</div>}
      <div className="flex justify-end gap-2">
        <button
          type="button"
          onClick={() => setDraft(null)}
          disabled={saving}
          className="rounded-md px-2.5 py-1 text-xs text-slate-600 hover:bg-slate-100"
        >
          Cancel
        </button>
        <button
          type="button"
          onClick={save}
          disabled={saving || !draft.trim() || draft === text.text}
          className="rounded-md bg-blue-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-blue-700 disabled:opacity-50"
        >
          {saving ? 'Saving…' : 'Save to script'}
        </button>
      </div>
    </div>
  )
}

function ScreenCard({ screen, onSave }: { screen: HandsetFlowScreen; onSave: SaveText }) {
  const heading =
    screen.kind === 'input'
      ? `Prompt · ${screen.input_type || 'input'}`
      : screen.kind === 'alert'
        ? `Alert · ${screen.severity || 'error'}`
        : 'Title'
  const options = Array.isArray(screen.options) ? screen.options : null
  const dynamicOptions = screen.options && !Array.isArray(screen.options) ? screen.options.dynamic : null
  const tone =
    screen.kind === 'alert' && screen.severity !== 'info'
      ? 'border-red-200 bg-red-50'
      : screen.kind === 'title'
        ? 'border-slate-200 bg-slate-50'
        : 'border-slate-200 bg-white'
  return (
    <div className={`rounded-xl border p-3 ${tone}`} data-testid="handset-flow-screen">
      <div className="mb-1 flex items-center justify-between text-[11px] uppercase tracking-wide text-slate-500">
        <span>{heading}</span>
        <span>
          {screen.origin
            ? `from ${(screen.origin.file.split('/').pop() || '').replace(/\.py$/, '')} · line ${screen.origin.call_line}`
            : `line ${screen.line}`}
        </span>
      </div>
      <div className="text-sm text-slate-900">
        {screen.text.kind === 'dynamic' ? (
          <div className="space-y-1">
            <code className="block rounded bg-slate-100 px-2 py-1 text-xs text-slate-700 break-words">
              {screen.text.source}
            </code>
            {(screen.text.variants || (screen.text.fallback ? [screen.text.fallback] : [])).map((variant, index) => (
              <div key={index} className="text-xs text-slate-500">
                {variant.conditions?.length ? `When ${conditionText(variant.conditions)}:` : 'Can show:'}
                <div className="text-sm text-slate-900">
                  <EditableText text={variant} onSave={onSave} />
                </div>
              </div>
            ))}
          </div>
        ) : (
          <EditableText text={screen.text} onSave={onSave} />
        )}
      </div>
      {options && options.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1.5">
          {options.map((option, index) => (
            <span
              key={index}
              title={
                screen.option_conditions?.[option]
                  ? `Only when ${conditionText(screen.option_conditions[option])}`
                  : undefined
              }
              className={`rounded-md border bg-white px-2 py-0.5 text-xs text-slate-700 ${screen.option_conditions?.[option] ? 'border-dashed border-slate-400' : 'border-slate-300'}`}
            >
              {option}
            </span>
          ))}
        </div>
      )}
      {dynamicOptions && (
        <div className="mt-2 text-xs text-slate-500">
          Options from: <code>{dynamicOptions}</code>
        </div>
      )}
      {screen.text.preview && (
        <div className="mt-2 text-[11px] text-slate-500">This app shows: “{screen.text.preview}”</div>
      )}
      {screen.conditions && screen.conditions.length > 0 && (
        <div className="mt-2 text-[11px] text-slate-500">Only shown when {conditionText(screen.conditions)}.</div>
      )}
      {options && screen.option_conditions && options.some(option => screen.option_conditions?.[option]) && (
        <div className="mt-2 text-[11px] text-slate-500">
          {options
            .filter(option => screen.option_conditions?.[option])
            .map(option => `“${option}” only when ${conditionText(screen.option_conditions![option])}`)
            .join('; ')}
          .
        </div>
      )}
      {screen.text.kind === 'dynamic' && (
        <div className="mt-2 text-[11px] text-slate-500">
          {screen.text.fallback
            ? 'Worked out while the process runs; the wording it can use is shown.'
            : 'Text is built at runtime'}
        </div>
      )}
      {screen.text.file && <div className="mt-2 text-[11px] text-slate-500">Shared text from {screen.text.file}.</div>}
      {screen.origin && !screen.text.file && screen.text.span && (
        <div className="mt-2 text-[11px] text-slate-500">
          Shown by {screen.origin.file.split('/').pop()}, with text set in this script.
        </div>
      )}
    </div>
  )
}

type Props = {
  processId: number
  /** The installed app being viewed; its settings narrow the flow and edits can fork for it. */
  installId?: number
  /** How many apps run this process, to say who an edit to the base affects. */
  appsOnProcess?: number
  /** Called after the app is given its own copy of the process. */
  onForked?: (install: HandsetProcessInstall) => void
}

export default function HandsetProcessFlow({ processId, installId, appsOnProcess, onForked }: Props) {
  const [choice, setChoice] = useState<{
    text: HandsetFlowText
    value: string
    resolve: () => void
    reject: (reason: unknown) => void
  } | null>(null)
  const [editBase, setEditBase] = useState(false)
  const [code, setCode] = useState<{ nodeId: string; source?: HandsetFlowSource; error?: string } | null>(null)
  const [flow, setFlow] = useState<Flow | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [view, setView] = useState<FlowView>(storedView)
  const tidy = view === 'tidy'
  // Narrow the flow to what this app shows with its settings, or show everything possible.
  const [forApp, setForApp] = useState(true)
  const appId = forApp ? installId : undefined
  const chooseView = (next: FlowView) => {
    setView(next)
    try {
      sessionStorage.setItem(VIEW_KEY, next)
    } catch {
      // Not remembered; the choice still applies until the page is left.
    }
  }

  useEffect(() => {
    let current = true
    setFlow(null)
    setError(null)
    setSelectedId(null)
    getHandsetProcessFlow(processId, appId)
      .then(result => current && setFlow(result))
      .catch(e => current && setError(e?.message || 'Could not load the process flow'))
    return () => {
      current = false
    }
  }, [processId, appId])

  const screensById = useMemo(() => new Map((flow?.screens || []).map(screen => [screen.id, screen])), [flow])
  const nodesById = useMemo(() => new Map((flow?.nodes || []).map(node => [node.id, node])), [flow])
  // The tidy view folds shared flows and helpers into the stage that calls them.
  const drawn = useMemo(() => {
    if (!flow || !tidy) return flow
    const folded = new Set(flow.nodes.filter(node => node.folded).map(node => node.id))
    return {
      ...flow,
      nodes: flow.nodes.filter(node => !folded.has(node.id)),
      edges: flow.edges.filter(edge => !folded.has(edge.from) && !folded.has(edge.to)),
    }
  }, [flow, tidy])
  const positions = useMemo(() => (drawn ? layoutHandsetFlow(drawn, nodeSizeWithBadges) : {}), [drawn])
  const rank = useMemo(() => (drawn ? rankHandsetFlow(drawn) : new Map<string, number>()), [drawn])

  const hiddenRoutes = useMemo(() => {
    const routes = new Map<string, HiddenRoutes>()
    for (const edge of drawn?.edges || []) {
      const role = flowEdgeRole(edge, rank)
      if (!role) continue
      const route = routes.get(edge.from) || { back: [], loop: false, exit: false }
      if (role === 'back') route.back.push(nodesById.get(edge.to)?.label || edge.to)
      else route[role] = true
      routes.set(edge.from, route)
    }
    return routes
  }, [drawn, rank, nodesById])

  // The tidy view leaves out exits, back steps and repeats, except from the selected node.
  const shownEdges = useMemo(
    () => (drawn?.edges || []).filter(edge => !tidy || edge.from === selectedId || !flowEdgeRole(edge, rank)),
    [drawn, rank, tidy, selectedId]
  )
  const shownNodes = useMemo(
    () =>
      (drawn?.nodes || []).filter(
        node => !tidy || node.kind !== 'exit' || node.id === selectedId || shownEdges.some(edge => edge.to === node.id)
      ),
    [drawn, tidy, selectedId, shownEdges]
  )

  const nodes: Node[] = useMemo(
    () =>
      shownNodes.map(node => {
        const routes = tidy ? hiddenRoutes.get(node.id) : undefined
        const screens = node.screens.flatMap(id => screensById.get(id) || [])
        return {
          id: node.id,
          type: 'flow',
          position: positions[node.id],
          draggable: false,
          connectable: false,
          style: { width: screenNodeSize(node).width },
          data: {
            name: node.label,
            label: (
              <HandsetScreenNode
                node={node}
                screens={screens}
                selected={node.id === selectedId}
                title={flow?.title || flow?.name}
                anchor={controlAnchor}
                badges={routes && <HiddenRouteBadges routes={routes} />}
              />
            ),
          },
        }
      }),
    [flow, shownNodes, tidy, hiddenRoutes, positions, screensById, selectedId]
  )

  const edges: Edge[] = useMemo(() => {
    // Arrows leaving the same column each get their own lane, so two routes to the same
    // place run side by side instead of on top of each other.
    const lanes = new Map<number, number>()
    return shownEdges.map(edge => {
      const column = rank.get(edge.from) ?? 0
      const lane = lanes.get(column) ?? 0
      lanes.set(column, lane + 1)
      const touchesSelection = selectedId !== null && (edge.from === selectedId || edge.to === selectedId)
      const color = touchesSelection ? '#2563eb' : edge.kind === 'call' ? '#0891b2' : '#94a3b8'
      const from = nodesById.get(edge.from)
      // Leave from the button or option that causes the step, when the miniature draws it.
      const control =
        from && edge.kind !== 'call' && edge.kind !== 'entry'
          ? anchorFor(
              edge.triggers || [],
              from,
              from.screens.flatMap(id => screensById.get(id) || [])
            )
          : null
      return {
        id: `${edge.from}->${edge.to}:${edge.kind}`,
        source: edge.from,
        sourceHandle: control || 'out',
        target: edge.to,
        type: 'smoothstep',
        pathOptions: { offset: 10 + (lane % 7) * 7, borderRadius: 6 },
        markerEnd: { type: MarkerType.ArrowClosed, color },
        style: {
          stroke: color,
          strokeWidth: touchesSelection ? 2 : 1.25,
          strokeDasharray: edge.kind === 'call' ? '5 4' : undefined,
        },
      }
    })
  }, [shownEdges, selectedId, nodesById, screensById, rank])

  // The response is the flow re-read from the edited script, so line numbers stay true.
  const writeText = async (toProcess: number, text: HandsetFlowText, value: string) => {
    if (!text.span) return
    setFlow(
      await updateHandsetProcessFlowText(toProcess, {
        span: text.span,
        expected_text: text.text || '',
        text: value,
        install_id: appId,
        file: text.file,
      })
    )
  }

  // An app on a base process shares its script with every other app on that process, so the
  // first edit asks whether to change the base or give this app its own copy. Shared flows
  // are not part of the process script, and an app that already has a copy needs no question.
  const isFork = !!flow?.script_location.startsWith('Processes/Forks/')
  const saveText: SaveText = (text, value) => {
    if (text.file || installId === undefined || isFork || editBase) return writeText(processId, text, value)
    return new Promise<void>((resolve, reject) => setChoice({ text, value, resolve, reject }))
  }
  const answerChoice = async (answer: 'base' | 'fork' | 'cancel') => {
    if (!choice) return
    setChoice(null)
    try {
      if (answer === 'cancel') throw new Error('Not saved.')
      const target = processId
      if (answer === 'base') setEditBase(true)
      else {
        const forked = await forkHandsetProcessInstall(installId as number)
        // The copy is identical, so the same edit applies to it; tell the owner once it is saved.
        await writeText(forked.process_id, choice.text, choice.value)
        onForked?.(forked)
        return choice.resolve()
      }
      await writeText(target, choice.text, choice.value)
      choice.resolve()
    } catch (e) {
      choice.reject(e)
    }
  }

  const toggleCode = (node: HandsetFlowNode) => {
    if (code?.nodeId === node.id) return setCode(null)
    setCode({ nodeId: node.id })
    getHandsetProcessFlowSource(processId, {
      line: node.line as number,
      end_line: node.end_line as number,
      file: node.file,
    })
      .then(source => setCode(current => (current?.nodeId === node.id ? { nodeId: node.id, source } : current)))
      .catch(e =>
        setCode(current =>
          current?.nodeId === node.id ? { nodeId: node.id, error: e?.message || 'Could not load the code' } : current
        )
      )
  }

  // Long processes are unreadable when fitted whole, so open on the first few steps.
  const openingNodes = nodes.filter(node => node.position.x < FLOW_COLUMN_WIDTH * 4).map(node => ({ id: node.id }))

  if (error) return <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700">{error}</div>
  if (!flow) return <div className="p-8 text-center text-sm text-slate-500">Reading process source…</div>

  const selected = selectedId ? nodesById.get(selectedId) : undefined
  const flagged = flow.nodes.filter(node => node.unreachable || node.missing_branch || node.kind === 'unknown')
  const describeFlag = (node: HandsetFlowNode) =>
    node.unreachable
      ? 'Nothing moves to this stage, so it can never run.'
      : node.missing_branch
        ? 'The script moves to this stage but has no branch for it.'
        : 'The next stage here is worked out at runtime, so it cannot be drawn.'

  return (
    <div className="relative flex h-[70vh] min-h-[420px] gap-4">
      {choice && (
        <div
          className="absolute inset-0 z-20 flex items-center justify-center bg-slate-900/30"
          role="dialog"
          aria-label="Where to save this change"
        >
          <div className="w-[26rem] rounded-xl bg-white p-4 shadow-xl">
            <div className="font-semibold text-slate-900">Where should this change apply?</div>
            <p className="mt-1 text-sm text-slate-600">
              This app runs the base process
              {appsOnProcess && appsOnProcess > 1
                ? `, which ${appsOnProcess - 1} other app${appsOnProcess > 2 ? 's' : ''} also use${appsOnProcess > 2 ? '' : 's'}.`
                : '.'}
            </p>
            <div className="mt-3 flex flex-col gap-2">
              <button
                type="button"
                onClick={() => answerChoice('fork')}
                className="rounded-lg border border-blue-600 bg-blue-600 p-2 text-left text-sm text-white hover:bg-blue-700"
              >
                <span className="font-medium">Just this app</span>
                <span className="block text-xs text-blue-100">
                  Give this app its own copy of the process and change that. It will no longer pick up changes to the
                  base.
                </span>
              </button>
              <button
                type="button"
                onClick={() => answerChoice('base')}
                className="rounded-lg border border-slate-300 p-2 text-left text-sm text-slate-800 hover:bg-slate-50"
              >
                <span className="font-medium">The base process</span>
                <span className="block text-xs text-slate-500">
                  Change it for every app that runs this process. Further edits here will not ask again.
                </span>
              </button>
              <button
                type="button"
                onClick={() => answerChoice('cancel')}
                className="self-end rounded-md px-2.5 py-1 text-xs text-slate-600 hover:bg-slate-100"
              >
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}
      <div className="relative min-w-0 flex-1 overflow-hidden rounded-xl border border-slate-200 bg-slate-50">
        <div
          role="group"
          aria-label="Diagram view"
          className="absolute right-2 top-2 z-10 flex rounded-md border border-slate-200 bg-white p-0.5 text-xs shadow-sm"
        >
          {(['tidy', 'full'] as const).map(option => (
            <button
              key={option}
              type="button"
              aria-pressed={view === option}
              title={
                option === 'tidy' ? 'Show back steps and exits as badges on each stage' : 'Draw every route as an arrow'
              }
              onClick={() => chooseView(option)}
              className={`rounded px-2 py-0.5 ${view === option ? 'bg-slate-800 text-white' : 'text-slate-600 hover:bg-slate-100'}`}
            >
              {option === 'tidy' ? 'Tidy' : 'All arrows'}
            </button>
          ))}
        </div>
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={NODE_TYPES}
          fitView
          fitViewOptions={{ nodes: openingNodes, padding: 0.08 }}
          minZoom={0.1}
          nodesDraggable={false}
          nodesConnectable={false}
          elementsSelectable={false}
          onNodeClick={(_event, node) => setSelectedId(node.id)}
          onPaneClick={() => setSelectedId(null)}
          proOptions={{ hideAttribution: true }}
        >
          <Background />
          <Controls showInteractive={false} />
          <MiniMap pannable zoomable />
        </ReactFlow>
      </div>

      <aside className="flex w-80 flex-shrink-0 flex-col gap-3 overflow-y-auto pr-1">
        {!selected && (
          <>
            <div className="text-sm text-slate-600">
              <div className="font-semibold text-slate-900">{flow.name}</div>
              <div className="text-xs text-slate-500">{flow.script_location}</div>
              <p className="mt-2">
                {flow.summary.screens} screens, {flow.summary.editable} with text that can be pinned to a line in the
                script.
                {flow.style === 'stages'
                  ? ` ${flow.summary.stages} named stages.`
                  : ' This script is not written as named stages, so the diagram shows which functions prompt and what they call, not the order of screens.'}
              </p>
              {installId !== undefined && (
                <div className="mt-3 rounded-lg border border-slate-200 p-2 text-xs">
                  <div className="flex overflow-hidden rounded-md border border-slate-200">
                    {[true, false].map(option => (
                      <button
                        key={String(option)}
                        type="button"
                        onClick={() => setForApp(option)}
                        className={`flex-1 px-2 py-1 ${forApp === option ? 'bg-slate-800 text-white' : 'bg-white text-slate-600 hover:bg-slate-50'}`}
                      >
                        {option ? 'This app' : 'Everything possible'}
                      </button>
                    ))}
                  </div>
                  <p className="mt-2 text-slate-500">
                    {forApp
                      ? 'Showing the screens, options and wording this app uses with its current settings.'
                      : 'Showing every screen, option and wording the script could use, whatever the settings.'}
                  </p>
                  {flow.settings_applied && Object.keys(flow.settings_applied).length > 0 && (
                    <dl
                      className="mt-2 grid grid-cols-[auto_1fr] gap-x-2 gap-y-0.5 text-slate-600"
                      data-testid="handset-flow-settings"
                    >
                      {Object.entries(flow.settings_applied).map(([key, value]) => (
                        <React.Fragment key={key}>
                          <dt className="break-all">{key}</dt>
                          <dd className="break-all font-medium text-slate-900">{settingValue(value)}</dd>
                        </React.Fragment>
                      ))}
                    </dl>
                  )}
                </div>
              )}
              <p className="mt-2 text-xs text-slate-500">
                Select a node to see its screens. Dashed boxes are steps with no screen.
                {tidy &&
                  ' Back steps and exits are shown as badges; select a stage to draw them. Shared flows are folded into the stage that calls them.'}
              </p>
            </div>
            {flagged.map(node => (
              <button
                key={node.id}
                type="button"
                onClick={() => setSelectedId(node.id)}
                className="rounded-lg border border-amber-200 bg-amber-50 p-2 text-left text-xs text-amber-900"
              >
                <span className="font-semibold">{node.label === '?' ? 'Unknown next stage' : node.label}</span>
                <span className="block">{describeFlag(node)}</span>
              </button>
            ))}
          </>
        )}

        {selected && (
          <>
            <div>
              <div className="text-[11px] uppercase tracking-wide text-slate-500">{KIND_NAMES[selected.kind]}</div>
              <div className="break-all font-semibold text-slate-900">{selected.label}</div>
              <div className="text-xs text-slate-500">
                {selected.file || flow.script_location}
                {selected.line ? `:${selected.line}` : ''}
              </div>
              {selected.line && selected.end_line && (
                <button
                  type="button"
                  onClick={() => toggleCode(selected)}
                  className="mt-1 text-xs font-medium text-blue-700 hover:underline"
                >
                  {code?.nodeId === selected.id ? 'Hide code' : 'View code'}
                </button>
              )}
            </div>
            {code?.nodeId === selected.id && (
              <div
                className="rounded-lg border border-slate-200 bg-slate-900 text-[11px] text-slate-100"
                data-testid="handset-flow-code"
              >
                {code.error && <div className="p-2 text-red-300">{code.error}</div>}
                {!code.error && !code.source && <div className="p-2 text-slate-400">Loading…</div>}
                {code.source && (
                  <pre className="max-h-80 overflow-auto p-2 leading-snug">
                    {code.source.lines.map((line, index) => (
                      <div key={index} className="whitespace-pre">
                        <span className="mr-3 inline-block w-8 select-none text-right text-slate-500">
                          {code.source!.line + index}
                        </span>
                        {line}
                      </div>
                    ))}
                  </pre>
                )}
                <div className="border-t border-slate-700 px-2 py-1 text-[10px] text-slate-400">Read only.</div>
              </div>
            )}
            {(selected.unreachable || selected.missing_branch || selected.kind === 'unknown') && (
              <div className="rounded-lg border border-amber-200 bg-amber-50 p-2 text-xs text-amber-900">
                {describeFlag(selected)}
              </div>
            )}
            {selected.kind === 'external' && (
              <div className="text-xs text-slate-500">
                A shared flow used by several processes. Its screens live in its own file.
              </div>
            )}
            {selected.screens.length === 0 && selected.kind === 'stage' && (
              <div className="text-xs text-slate-500">No screen is shown in this stage.</div>
            )}
            {selected.screens.map(id => {
              const screen = screensById.get(id)
              return screen ? <ScreenCard key={id} screen={screen} onSave={saveText} /> : null
            })}
            {flow.edges.some(edge => edge.from === selected.id) && (
              <div>
                <div className="mb-1 text-[11px] uppercase tracking-wide text-slate-500">Goes to</div>
                <div className="flex flex-col gap-1">
                  {flow.edges
                    .filter(edge => edge.from === selected.id)
                    .map(edge => {
                      const role = flowEdgeRole(edge, rank)
                      return (
                        <button
                          key={`${edge.to}:${edge.kind}`}
                          type="button"
                          onClick={() => setSelectedId(edge.to)}
                          className="flex items-center justify-between rounded-md border border-slate-200 px-2 py-1 text-left text-xs hover:bg-slate-50"
                        >
                          <span className="break-all">
                            {edge.kind === 'call' ? 'calls ' : ''}
                            {nodesById.get(edge.to)?.label === '?'
                              ? 'decided at runtime'
                              : nodesById.get(edge.to)?.label}
                          </span>
                          <span className="ml-2 flex flex-shrink-0 items-center gap-1.5 text-slate-400">
                            {(edge.triggers || []).length > 0 && (
                              <span className="rounded bg-blue-50 px-1 text-blue-700">
                                on {triggerText(edge.triggers || [])}
                              </span>
                            )}
                            {(role === 'back' || role === 'loop') && (
                              <span className="rounded bg-slate-100 px-1 text-slate-600">
                                {role === 'back' ? 'back' : 'repeats'}
                              </span>
                            )}
                            line {edge.lines.join(', ')}
                          </span>
                        </button>
                      )
                    })}
                </div>
              </div>
            )}
          </>
        )}
      </aside>
    </div>
  )
}
