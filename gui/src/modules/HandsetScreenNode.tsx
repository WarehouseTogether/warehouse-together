import React from 'react'
import { AlertTriangle, ArrowLeft, ArrowRight, ChevronRight, Info, LogOut, Menu, ScanLine } from 'lucide-react'
import type { HandsetFlowNode, HandsetFlowScreen, HandsetFlowText } from '../lib/api'

/**
 * One node of the "Screens and flow" diagram. A stage that shows screens is drawn
 * as a miniature of the handset (same look as ExperimentalHandset); every other
 * node is a small pill. Plain component: usable as a ReactFlow label or standalone.
 */

// Phone nodes: a caption row above a fixed-size handset frame.
export const SCREEN_NODE_WIDTH = 200
export const SCREEN_NODE_HEIGHT = 210
const CAPTION_HEIGHT = 18
// Pills for internal steps, functions, shared flows, unknowns; exit is smaller.
export const COMPACT_NODE_WIDTH = 170
export const COMPACT_NODE_HEIGHT = 44
export const EXIT_NODE_WIDTH = 96
export const EXIT_NODE_HEIGHT = 32

/** Only stages that put something on screen get the handset frame. */
export function hasHandsetFrame(node: HandsetFlowNode): boolean {
  return node.kind === 'stage' && node.screens.length > 0
}

/** Size of the node itself, without any badges passed underneath. */
export function screenNodeSize(node: HandsetFlowNode): { width: number; height: number } {
  if (hasHandsetFrame(node)) return { width: SCREEN_NODE_WIDTH, height: SCREEN_NODE_HEIGHT }
  if (node.kind === 'exit') return { width: EXIT_NODE_WIDTH, height: EXIT_NODE_HEIGHT }
  return { width: COMPACT_NODE_WIDTH, height: COMPACT_NODE_HEIGHT }
}

type Props = {
  node: HandsetFlowNode
  /** This node's screens, in order. */
  screens: HandsetFlowScreen[]
  selected: boolean
  /** Rendered under the node, e.g. "back" / "exit" badges. */
  badges?: React.ReactNode
  /** The process name, shown in the handset's title bar. */
  title?: string
  /** Renders a connection point inside a control: 'back', 'continue' or 'option:<index>'. */
  anchor?: Anchor
}

type Anchor = (key: string) => React.ReactNode

/** The controls the miniature draws for a screen. */
function screenControls(screen: HandsetFlowScreen) {
  const options = Array.isArray(screen.options) ? screen.options : []
  const dynamicOptions = !!screen.options && !Array.isArray(screen.options)
  const choices = options.filter(option => !isBack(option))
  const showInput = screen.kind === 'input' && screen.input_type === 'input'
  return {
    choices,
    shownChoices: choices.slice(0, 3),
    dynamicOptions,
    showBack: options.some(isBack),
    showInput,
    // Matches useHandsetUI: Continue for a text prompt, or an alert with nothing to pick.
    showContinue: showInput || (screen.kind === 'alert' && !choices.length && !dynamicOptions),
  }
}

/**
 * Which control on a node's miniature an arrow should leave from, given what triggers it:
 * "back", "continue", an option's text, or "not:<one of those>". Null when no control matches.
 */
export function anchorFor(triggers: string[], node: HandsetFlowNode, screens: HandsetFlowScreen[]): string | null {
  const screen = hasHandsetFrame(node) ? primaryScreen(screens) : undefined
  if (!screen) return null
  const { choices, shownChoices, showBack, showContinue } = screenControls(screen)
  const same = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase()
  // With nothing recorded, a step forward comes from Continue, or from the only thing there is to pick.
  if (!triggers.length) return showContinue ? 'continue' : choices.length === 1 ? 'option:0' : null
  for (const trigger of triggers) {
    if (trigger.startsWith('not:')) {
      // "Anything but Back" is unambiguous when one other choice exists.
      if (same(trigger.slice(4), 'back') && showBack) {
        if (showContinue && !choices.length) return 'continue'
        if (choices.length === 1) return 'option:0'
      }
      continue
    }
    if (same(trigger, 'back') && showBack) return 'back'
    if (same(trigger, 'continue') && showContinue) return 'continue'
    const index = shownChoices.findIndex(option => same(option, trigger))
    if (index >= 0) return `option:${index}`
  }
  return null
}

export default function HandsetScreenNode({ node, screens, selected, badges, title, anchor }: Props) {
  return (
    <div className="flex flex-col items-center gap-1" data-testid="handset-screen-node">
      {hasHandsetFrame(node) ? (
        <PhoneNode node={node} screens={screens} selected={selected} title={title} anchor={anchor} />
      ) : (
        <CompactNode node={node} selected={selected} />
      )}
      {badges && <div className="flex flex-wrap justify-center gap-1">{badges}</div>}
    </div>
  )
}

const SELECTED_RING = 'ring-2 ring-blue-500 ring-offset-2'

function flagText(node: HandsetFlowNode): string | null {
  if (node.unreachable) return 'Unreachable'
  if (node.missing_branch) return 'Missing branch'
  return null
}

function isBack(option: string) {
  return option.toLowerCase() === 'back'
}

/** Screen text with each runtime value shown as a chip. */
function ScreenText({ text }: { text: HandsetFlowText }) {
  if (text.kind === 'dynamic') {
    if (text.fallback) return <ScreenText text={text.fallback} />
    if (!text.source) return <span className="italic text-slate-400">(text built at runtime)</span>
    // Nothing readable in the script, so show what the script puts here.
    return (
      <code
        className="break-all rounded bg-slate-200 px-1 text-[0.85em] text-slate-600"
        title="Worked out while the process runs"
      >
        {text.source}
      </code>
    )
  }
  const parts: React.ReactNode[] = []
  // With an app's settings applied, show the text as that app shows it.
  let rest = text.preview ?? text.text ?? ''
  ;(text.placeholders || []).forEach((placeholder, index) => {
    const marker = `{${placeholder}}`
    const at = rest.indexOf(marker)
    if (at < 0) return
    parts.push(rest.slice(0, at))
    parts.push(
      <code key={index} className="rounded bg-blue-100 px-0.5 text-[0.9em] text-blue-800">
        {placeholder}
      </code>
    )
    rest = rest.slice(at + marker.length)
  })
  parts.push(rest)
  return <>{parts}</>
}

/** The screen the operator sees first: the first prompt, else the first alert, else anything. */
function primaryScreen(screens: HandsetFlowScreen[]): HandsetFlowScreen | undefined {
  return screens.find(s => s.kind === 'input') || screens.find(s => s.kind === 'alert') || screens[0]
}

/** "+2 alerts, +1 prompt" for the screens not drawn. */
function moreScreens(screens: HandsetFlowScreen[], shown?: HandsetFlowScreen): string | null {
  const names = { input: 'prompt', alert: 'alert', title: 'title' } as const
  const counts = new Map<string, number>()
  screens.filter(s => s !== shown).forEach(s => counts.set(names[s.kind], (counts.get(names[s.kind]) || 0) + 1))
  if (!counts.size) return null
  return [...counts].map(([name, n]) => `+${n} ${name}${n > 1 ? 's' : ''}`).join(', ')
}

function PhoneNode({
  node,
  screens,
  selected,
  title,
  anchor,
}: {
  node: HandsetFlowNode
  screens: HandsetFlowScreen[]
  selected: boolean
  title?: string
  anchor?: Anchor
}) {
  const screen = primaryScreen(screens)
  const more = moreScreens(screens, screen)
  const flag = flagText(node)
  return (
    <div style={{ width: SCREEN_NODE_WIDTH, height: SCREEN_NODE_HEIGHT }} className="flex flex-col text-left">
      <div style={{ height: CAPTION_HEIGHT }} className="flex items-center gap-1 px-1 text-[11px] leading-none">
        {flag && <AlertTriangle aria-label={flag} className="h-3 w-3 shrink-0 text-amber-600" />}
        <span
          className={`min-w-0 flex-1 truncate font-semibold ${flag ? 'text-amber-800' : 'text-slate-700'}`}
          title={node.label}
        >
          {node.label}
        </span>
        {more && (
          <span className="shrink-0 text-[10px] text-slate-500" data-testid="more-screens">
            {more}
          </span>
        )}
      </div>
      <div
        data-testid="handset-frame"
        className={`min-h-0 flex-1 rounded-[16px] p-[3px] shadow-sm ${flag ? 'bg-amber-500' : 'bg-slate-800'} ${selected ? SELECTED_RING : ''}`}
      >
        <div className="flex h-full flex-col overflow-hidden rounded-[13px] bg-slate-100 text-slate-900">
          {/* Title bar, as in ExperimentalHandset: process title + menu. */}
          <div className="flex h-5 shrink-0 items-center gap-1 border-b border-slate-200 bg-white px-2">
            {title ? (
              <span className="min-w-0 flex-1 truncate text-[8px] font-bold text-slate-900">{title}</span>
            ) : (
              <>
                <span className="h-1.5 w-16 rounded-full bg-slate-200" />
                <span className="flex-1" />
              </>
            )}
            <Menu className="h-2.5 w-2.5 text-slate-500" />
          </div>
          {screen ? <ScreenBody screen={screen} anchor={anchor} /> : <div className="flex-1" />}
        </div>
      </div>
    </div>
  )
}

function ScreenBody({ screen, anchor }: { screen: HandsetFlowScreen; anchor?: Anchor }) {
  const { choices, shownChoices, dynamicOptions, showBack, showInput, showContinue } = screenControls(screen)
  const isError = screen.kind === 'alert' && screen.severity !== 'info'

  return (
    <>
      <div className="min-h-0 flex-1 space-y-1 overflow-hidden px-1.5 py-1.5">
        {screen.kind === 'alert' && (
          <div
            className={`flex items-center gap-0.5 text-[8px] font-medium ${isError ? 'text-red-700' : 'text-slate-600'}`}
          >
            {isError ? <AlertTriangle className="h-2 w-2" /> : <Info className="h-2 w-2" />}
            {isError ? 'Error' : 'Info'}
          </div>
        )}
        <div
          data-testid="screen-prompt"
          className={`rounded-lg border px-1.5 py-1 text-[10px] leading-snug ${
            isError ? 'border-red-200 bg-red-50 text-red-900' : 'border-slate-200 bg-white text-slate-800'
          }`}
        >
          <div className="line-clamp-3 break-words">
            <ScreenText text={screen.text} />
          </div>
        </div>
        {showInput && (
          <div
            data-testid="screen-input"
            className="flex h-5 items-center rounded-md border-2 border-slate-300 bg-white px-1 text-slate-300"
          >
            <ScanLine className="h-2.5 w-2.5" />
          </div>
        )}
        {shownChoices.map((option, index) => {
          const numbered = option.match(/^\s*(\d+)\.\s*(.+)$/s)
          return (
            <div
              key={index}
              data-testid="screen-option"
              className="relative flex h-5 items-center gap-1 rounded-md border border-slate-200 bg-white px-1.5 text-[9px] text-slate-800 shadow-sm"
            >
              {anchor?.(`option:${index}`)}
              {numbered && (
                <span className="rounded bg-slate-100 px-0.5 font-semibold text-slate-600">{numbered[1]}</span>
              )}
              <span className="min-w-0 flex-1 truncate">{numbered ? numbered[2] : option}</span>
              <ChevronRight className="h-2.5 w-2.5 shrink-0 text-slate-400" />
            </div>
          )
        })}
        {choices.length > shownChoices.length && (
          <div className="text-center text-[8px] text-slate-500">
            +{choices.length - shownChoices.length} more options
          </div>
        )}
        {dynamicOptions && (
          <div className="flex h-5 items-center rounded-md border border-dashed border-slate-300 bg-white px-1.5 text-[9px] italic text-slate-400">
            (options built at runtime)
          </div>
        )}
      </div>
      {(showBack || showContinue) && (
        <div className="flex shrink-0 gap-1 border-t border-slate-200 bg-white px-1.5 py-1">
          {showBack && (
            <span
              data-testid="screen-back"
              className={`relative flex h-4 items-center justify-center gap-0.5 rounded-md border border-slate-300 px-1.5 text-[8px] font-semibold text-slate-700 ${showContinue ? '' : 'flex-1'}`}
            >
              {anchor?.('back')}
              <ArrowLeft className="h-2 w-2" />
              Back
            </span>
          )}
          {showContinue && (
            <span className="relative flex h-4 flex-1 items-center justify-center gap-0.5 rounded-md bg-blue-600 text-[8px] font-semibold text-white">
              {anchor?.('continue')}
              Continue
              <ArrowRight className="h-2 w-2" />
            </span>
          )}
        </div>
      )}
    </>
  )
}

const KIND_NAMES: Record<HandsetFlowNode['kind'], string> = {
  function: 'Function',
  stage: 'Internal step',
  external: 'Shared flow',
  exit: 'End',
  unknown: 'Decided at runtime',
}

function compactTone(node: HandsetFlowNode): string {
  if (flagText(node)) return 'border-solid border-amber-500 bg-amber-50 text-amber-900'
  if (node.kind === 'function') return 'border-solid border-indigo-600 bg-indigo-50 text-indigo-900'
  if (node.kind === 'external') return 'border-solid border-cyan-600 bg-cyan-50 text-cyan-900'
  if (node.kind === 'unknown') return 'border-dashed border-red-600 bg-red-50 text-red-900'
  return 'border-dashed border-slate-400 bg-slate-100 text-slate-700'
}

function CompactNode({ node, selected }: { node: HandsetFlowNode; selected: boolean }) {
  const ring = selected ? SELECTED_RING : ''
  if (node.kind === 'exit') {
    return (
      <div
        data-testid="compact-node"
        style={{ width: EXIT_NODE_WIDTH, height: EXIT_NODE_HEIGHT }}
        className={`flex items-center justify-center gap-1 rounded-full bg-slate-800 text-[11px] font-semibold text-white ${ring}`}
      >
        <LogOut className="h-3 w-3" />
        {node.label === 'exit' ? 'End' : node.label}
      </div>
    )
  }
  const flag = flagText(node)
  return (
    <div
      data-testid="compact-node"
      style={{ width: COMPACT_NODE_WIDTH, height: COMPACT_NODE_HEIGHT }}
      className={`flex items-center gap-1.5 rounded-full border-[1.5px] px-3 text-left ${compactTone(node)} ${ring}`}
    >
      {flag && <AlertTriangle aria-label={flag} className="h-3.5 w-3.5 shrink-0 text-amber-600" />}
      <div className="min-w-0 flex-1 leading-tight">
        <div className="truncate text-[11px] font-semibold" title={node.label}>
          {node.label}
        </div>
        <div className="truncate text-[9px] uppercase tracking-wide opacity-70">{flag || KIND_NAMES[node.kind]}</div>
      </div>
    </div>
  )
}
