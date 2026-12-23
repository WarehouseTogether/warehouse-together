import React, { useEffect, useId, useRef } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  AlertTriangle,
  CheckCircle2,
  ChevronRight,
  CircleAlert,
  Info,
  Keyboard,
  Loader2,
  LogOut,
  Menu,
  RotateCcw,
  Smartphone,
  Wifi,
  WifiOff,
} from 'lucide-react'
import type { HandsetState } from '../hooks/useHandsetSocket'
import type { HandsetUIState } from '../hooks/useHandsetUI'
import { parseHandsetError } from '../lib/handsetErrors'
import MarkdownText from './HandsetMarkdown'
import './experimentalHandset.css'

type Props = {
  state: HandsetState
  uiState: HandsetUIState
  inputRef: React.RefObject<HTMLInputElement>
  menuRef: React.RefObject<HTMLDivElement>
  className: string
  menuOpen: boolean
  onMenuOpenChange: (open: boolean) => void
  onInputChange: (value: string) => void
  onSubmit: (event: React.FormEvent) => void
  onSelect: (option: string) => void
  onBack: () => void
  onReconnect: () => void
  onLogout: () => void
  onToggleLayout: () => void
  onClearMessages: () => void
}

function ErrorDetails({ details }: { details?: string }) {
  if (!details) return null
  return (
    <details className="mt-2 text-sm font-normal">
      <summary className="cursor-pointer py-3 underline underline-offset-4">Technical details</summary>
      <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-white/70 p-3 text-xs">
        {details}
      </pre>
    </details>
  )
}

/** Presentation only: every action uses the existing handset session and wire protocol. */
export default function ExperimentalHandset({
  state,
  uiState,
  inputRef,
  menuRef,
  className,
  menuOpen,
  onMenuOpenChange,
  onInputChange,
  onSubmit,
  onSelect,
  onBack,
  onReconnect,
  onLogout,
  onToggleLayout,
  onClearMessages,
}: Props) {
  const id = useId()
  const shellRef = useRef<HTMLElement>(null)
  const scrollRef = useRef<HTMLDivElement>(null)
  const request = state.currentRequest
  const inputLabel = (request?.input_label ?? request?.inputLabel ?? '').trim()
  const error =
    request?.type === 'alert' && request.severity !== 'info' ? parseHandsetError(request.title, request.details) : null
  const promptLabel = (request?.prompt_label ?? request?.promptLabel ?? '').trim()
  const standalone = window.location.pathname.replace(/\/+$/, '') === '/handset'
  const connectionLabel = state.connected ? 'Connected' : state.connecting ? 'Connecting' : 'Offline'
  // The menu protocol includes its folder path in a generic selection prompt.
  // Present the current folder once, while preserving all actual process instructions.
  const menuPrompt =
    !error && request?.type === 'buttons' ? /^Select item(?: \(in: (.*)\))?$/.exec(request.title) : null
  const menuFolder = menuPrompt?.[1]
    ?.split('/')
    .filter(Boolean)
    .pop()
    ?.replace(/^\d+\.\s*/, '')
  const title = menuPrompt ? menuFolder || 'Menu' : state.title

  // Mobile keyboards can shrink the visual viewport without changing CSS viewport units.
  useEffect(() => {
    const viewport = window.visualViewport
    if (!standalone || !viewport) return
    let focusFrame = 0
    const updateHeight = () => {
      if (viewport.scale !== 1) return
      shellRef.current?.style.setProperty('--handset-visible-height', `${viewport.height}px`)
      cancelAnimationFrame(focusFrame)
      focusFrame = requestAnimationFrame(() => {
        if (document.activeElement === inputRef.current) {
          inputRef.current?.scrollIntoView?.({ block: 'nearest' })
        }
      })
    }
    updateHeight()
    viewport.addEventListener('resize', updateHeight)
    return () => {
      viewport.removeEventListener('resize', updateHeight)
      cancelAnimationFrame(focusFrame)
    }
  }, [standalone, inputRef])

  useEffect(() => {
    scrollRef.current?.scrollTo?.({ top: 0 })
  }, [request])

  return (
    <section
      ref={shellRef}
      aria-label="Handset terminal"
      className={`experimental-handset ${standalone ? 'experimental-handset-fullscreen' : ''} ${className}`}
    >
      <header className="shrink-0 border-b border-slate-200 bg-white">
        <div className="mx-auto flex w-full max-w-lg items-center gap-3 px-4 py-3">
          <h1 className="min-w-0 flex-1 break-words text-xl font-semibold leading-tight tracking-tight text-slate-900">
            {title}
          </h1>
          <span role="status" className="sr-only">
            {connectionLabel}
          </span>
          <div ref={menuRef} className="relative">
            <button
              type="button"
              aria-label="Open handset menu"
              aria-expanded={menuOpen}
              aria-controls={`${id}-menu`}
              onClick={() => onMenuOpenChange(!menuOpen)}
              className="relative flex h-12 w-12 shrink-0 items-center justify-center rounded-xl text-slate-700 hover:bg-slate-100"
            >
              <Menu className="h-5 w-5" />
              <span
                aria-hidden="true"
                title={connectionLabel}
                className={`absolute right-2 top-2 h-2 w-2 rounded-full ${state.connected ? 'bg-emerald-500' : state.connecting ? 'bg-amber-500' : 'bg-red-500'}`}
              />
            </button>
            {menuOpen && (
              <div
                id={`${id}-menu`}
                className="absolute right-0 top-14 z-30 w-64 rounded-2xl border border-slate-200 bg-white p-2 text-sm shadow-xl"
              >
                <div className="px-3 py-2 text-xs font-semibold uppercase tracking-wide text-slate-500">Handset</div>
                <div className="flex items-center gap-2 border-b border-slate-100 px-3 pb-3 pt-1 text-slate-600">
                  {state.connected ? (
                    <Wifi className="h-4 w-4 text-emerald-600" />
                  ) : (
                    <WifiOff className="h-4 w-4 text-amber-600" />
                  )}
                  {connectionLabel}
                </div>
                <button
                  type="button"
                  onClick={onToggleLayout}
                  className="flex min-h-12 w-full items-center gap-3 rounded-xl px-3 text-left hover:bg-slate-50"
                >
                  <Smartphone className="h-4 w-4" />
                  Use classic layout
                </button>
                {!state.connected && (
                  <button
                    type="button"
                    onClick={() => {
                      onReconnect()
                      onMenuOpenChange(false)
                    }}
                    className="flex min-h-12 w-full items-center gap-3 rounded-xl px-3 text-left hover:bg-slate-50"
                  >
                    <RotateCcw className="h-4 w-4" />
                    Reconnect
                  </button>
                )}
                <button
                  type="button"
                  onClick={onLogout}
                  className="flex min-h-12 w-full items-center gap-3 rounded-xl px-3 text-left text-red-700 hover:bg-red-50"
                >
                  <LogOut className="h-4 w-4" />
                  Logout
                </button>
              </div>
            )}
          </div>
        </div>
      </header>

      <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
        <main className="mx-auto w-full max-w-lg space-y-5 px-4 pb-6 pt-4">
          {!state.connected ? (
            <div role="status" className="rounded-2xl border border-slate-200 bg-white p-5">
              {state.connecting ? (
                <Loader2 className="mb-4 h-7 w-7 animate-spin text-blue-600" />
              ) : (
                <WifiOff className="mb-4 h-7 w-7 text-amber-600" />
              )}
              <h2 className="text-lg font-semibold">
                {state.connecting ? 'Connecting to your handset…' : 'Connection lost'}
              </h2>
              <p className="mt-2 text-sm leading-relaxed text-slate-600">
                {state.connecting
                  ? 'Your next screen will appear here.'
                  : 'Check your connection, then reconnect to continue.'}
              </p>
              {!state.connecting && (
                <button
                  type="button"
                  onClick={onReconnect}
                  className="mt-5 flex min-h-14 w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 font-semibold text-white hover:bg-blue-700"
                >
                  <RotateCcw className="h-4 w-4" />
                  Reconnect
                </button>
              )}
            </div>
          ) : request ? (
            <>
              {!menuPrompt && (
                <div className="space-y-2">
                  {promptLabel && (
                    <div
                      id={`${id}-prompt-label`}
                      className={`flex items-start gap-2 text-sm font-medium ${error ? 'text-red-700' : 'text-slate-600'}`}
                    >
                      {error ? (
                        <AlertTriangle aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
                      ) : (
                        <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
                      )}
                      <span className="min-w-0 break-words">{promptLabel}</span>
                    </div>
                  )}
                  <div
                    id={`${id}-prompt`}
                    role={error ? 'alert' : undefined}
                    aria-live={error ? 'assertive' : 'polite'}
                    aria-labelledby={promptLabel ? `${id}-prompt-label` : undefined}
                    className={`rounded-2xl border p-4 break-words ${error ? 'border-red-200 bg-red-50 text-red-900' : 'border-slate-200 bg-white text-slate-800'}`}
                  >
                    <MarkdownText className="text-lg font-normal leading-normal">
                      {error?.message ?? request.title}
                    </MarkdownText>
                    <ErrorDetails key={request.title} details={error?.details} />
                  </div>
                </div>
              )}

              {uiState.showInput && (
                <form id={`${id}-form`} onSubmit={onSubmit} className="space-y-2">
                  {inputLabel && (
                    <label
                      id={`${id}-label`}
                      htmlFor={`${id}-input`}
                      className="flex items-start gap-2 text-sm font-medium text-slate-600"
                    >
                      <Keyboard aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0" />
                      <span className="min-w-0 break-words">{inputLabel}</span>
                    </label>
                  )}
                  <div className="flex min-h-16 items-center gap-2 rounded-xl border-2 border-slate-300 bg-white px-4 focus-within:border-blue-600 focus-within:ring-4 focus-within:ring-blue-100">
                    <input
                      id={`${id}-input`}
                      ref={inputRef}
                      aria-labelledby={inputLabel ? `${id}-label` : `${id}-prompt`}
                      aria-describedby={
                        [inputLabel ? `${id}-prompt` : '', uiState.inputSuffix ? `${id}-suffix` : '']
                          .filter(Boolean)
                          .join(' ') || undefined
                      }
                      type={uiState.inputType}
                      inputMode={uiState.inputMode}
                      step={uiState.inputType === 'number' ? 'any' : undefined}
                      value={uiState.inputValue}
                      onChange={event => onInputChange(event.target.value)}
                      autoComplete="off"
                      autoCapitalize="none"
                      spellCheck={false}
                      autoFocus
                      className="min-w-0 flex-1 border-0 bg-transparent py-4 text-lg font-medium text-slate-900 outline-none [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
                    />
                    {uiState.inputSuffix && (
                      <span
                        id={`${id}-suffix`}
                        className="max-w-[40%] break-words rounded-lg bg-slate-100 px-3 py-2 text-lg font-semibold text-slate-600"
                      >
                        {uiState.inputSuffix}
                      </span>
                    )}
                  </div>
                </form>
              )}

              {uiState.showButtons && uiState.buttonOptions.length > 0 && (
                <div className="space-y-2.5" aria-label="Available options">
                  {uiState.buttonOptions.map(option => {
                    const numbered = option.match(/^\s*(\d+)\.\s*(.+)$/s)
                    return (
                      <button
                        type="button"
                        key={option}
                        onClick={() => onSelect(option)}
                        className="group flex min-h-16 w-full items-center gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 text-left text-lg font-normal leading-normal text-slate-800 shadow-sm transition-colors hover:border-blue-300 hover:bg-blue-50 active:bg-blue-100"
                      >
                        {numbered && (
                          <span className="flex h-9 min-w-9 shrink-0 items-center justify-center rounded-lg bg-slate-100 px-2 text-lg font-semibold tabular-nums text-slate-600 group-hover:bg-blue-100 group-hover:text-blue-700">
                            {numbered[1]}
                          </span>
                        )}
                        <span className="min-w-0 flex-1 break-words">{numbered ? numbered[2] : option}</span>
                        <ChevronRight className="h-5 w-5 shrink-0 text-slate-400" />
                      </button>
                    )
                  })}
                </div>
              )}
            </>
          ) : (
            <div
              role="status"
              className="flex items-center gap-3 rounded-2xl border border-slate-200 bg-white p-5 text-slate-600"
            >
              <Loader2 className="h-5 w-5 animate-spin" />
              Waiting for your next screen…
            </div>
          )}

          {state.messages.length > 0 && (
            <div className="space-y-3" aria-label="Messages">
              {state.messages.map(message => (
                <div
                  key={message.id}
                  role={message.type === 'error' ? 'alert' : 'status'}
                  className={`break-words rounded-xl border p-4 text-sm ${message.type === 'error' ? 'border-red-200 bg-red-50 text-red-800' : 'border-emerald-200 bg-emerald-50 text-emerald-800'}`}
                >
                  <div className="flex items-start gap-2">
                    {message.type === 'error' ? (
                      <CircleAlert className="mt-0.5 h-4 w-4 shrink-0" />
                    ) : (
                      <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
                    )}
                    <span>{message.message}</span>
                  </div>
                  <ErrorDetails details={message.details} />
                </div>
              ))}
              <button
                type="button"
                onClick={onClearMessages}
                className="min-h-12 px-2 text-sm text-slate-600 underline underline-offset-4"
              >
                Clear messages
              </button>
            </div>
          )}
        </main>
      </div>

      {state.connected && request && (uiState.showBack || uiState.showSubmit) && (
        <footer className="handset-action-bar shrink-0 border-t border-slate-200 bg-white">
          <div className="mx-auto flex w-full max-w-lg gap-3 px-4 py-3">
            {uiState.showBack && (
              <button
                type="button"
                onClick={onBack}
                className={`flex min-h-14 items-center justify-center gap-2 rounded-xl border border-slate-300 px-5 font-semibold text-slate-700 hover:bg-slate-50 ${uiState.showSubmit ? '' : 'w-full'}`}
              >
                <ArrowLeft className="h-5 w-5" />
                Back
              </button>
            )}
            {uiState.showSubmit &&
              (uiState.showInput ? (
                <button
                  type="submit"
                  form={`${id}-form`}
                  className="flex min-h-14 flex-1 items-center justify-center gap-2 rounded-xl bg-blue-600 px-5 font-semibold text-white hover:bg-blue-700 active:bg-blue-800"
                >
                  Continue
                  <ArrowRight className="h-5 w-5" />
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => onSelect(uiState.inputValue)}
                  className="flex min-h-14 flex-1 items-center justify-center gap-2 rounded-xl bg-blue-600 px-5 font-semibold text-white hover:bg-blue-700"
                >
                  Continue
                  <ArrowRight className="h-5 w-5" />
                </button>
              ))}
          </div>
        </footer>
      )}
    </section>
  )
}
