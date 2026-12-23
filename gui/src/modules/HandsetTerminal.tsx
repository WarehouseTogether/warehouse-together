import React, { useEffect, useMemo, useRef, useState } from 'react'
import MarkdownText from './HandsetMarkdown'
import ExperimentalHandset from './ExperimentalHandset'
import { ArrowLeft, Wifi, WifiOff, RotateCcw, AlertTriangle, Menu, LogOut } from 'lucide-react'
import { useHandsetSocket } from '../hooks/useHandsetSocket'
import { useHandsetUI } from '../hooks/useHandsetUI'
import { useHandsetKeyboard } from '../hooks/useHandsetKeyboard'
import { getHandsetConfig } from '../lib/api'
import { parseHandsetError } from '../lib/handsetErrors'

type HandsetTerminalProps = {
  handsetPort?: number
  className?: string
  pendingInstallId?: number | null
  onInstallStarted?: () => void
}

/**
 * HandsetTerminal - A React component that replaces the legacy HTML handset interface
 * Features:
 * - Socket.io connection to handset server
 * - Modular hooks for state management
 * - Keyboard shortcuts (Enter, number keys, backspace)
 * - Modern UI matching the main application design
 * - Segregated from main GUI logic for future expansion
 */
export default function HandsetTerminal({
  handsetPort,
  className = '',
  pendingInstallId,
  onInstallStarted,
}: HandsetTerminalProps) {
  const [configuredPort, setConfiguredPort] = useState<number>(handsetPort || 8081)
  const [configLoading, setConfigLoading] = useState(true)
  const [expandedMessageIds, setExpandedMessageIds] = useState<Record<string, boolean>>({})
  const [showAlertDetails, setShowAlertDetails] = useState(false)
  const [menuOpen, setMenuOpen] = useState(false)
  const [standardLayout, setStandardLayout] = useState(() => {
    const params = new URLSearchParams(window.location.search)
    return params.get('layout') !== 'classic' && params.get('experimental') !== 'false'
  })

  const toggleLayout = () => {
    const url = new URL(window.location.href)
    url.searchParams.delete('experimental')
    if (standardLayout) url.searchParams.set('layout', 'classic')
    else url.searchParams.delete('layout')
    window.history.replaceState(window.history.state, '', url)
    setStandardLayout(value => !value)
    setMenuOpen(false)
  }
  const menuRef = useRef<HTMLDivElement | null>(null)

  const { state, sendInput, emitStartInstall, clearMessages, reconnect } = useHandsetSocket(
    configLoading ? null : configuredPort
  )
  const { uiState, updateFromRequest, setInputValue, clearInput, focusInput, inputRef } = useHandsetUI()

  useEffect(() => {
    if (!menuOpen) return

    const closeOnOutsideClick = (event: MouseEvent) => {
      if (!menuRef.current?.contains(event.target as Node)) {
        setMenuOpen(false)
      }
    }
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setMenuOpen(false)
      }
    }

    document.addEventListener('mousedown', closeOnOutsideClick)
    document.addEventListener('keydown', closeOnEscape)
    return () => {
      document.removeEventListener('mousedown', closeOnOutsideClick)
      document.removeEventListener('keydown', closeOnEscape)
    }
  }, [menuOpen])

  // Finish configuration before opening a socket, and discard stale requests.
  useEffect(() => {
    let cancelled = false
    setConfigLoading(true)
    const loadConfig = async () => {
      try {
        const port = handsetPort || (await getHandsetConfig()).handset_server_port
        if (!cancelled) setConfiguredPort(port)
      } catch (error) {
        if (!cancelled) console.error('Failed to load handset config:', error)
      } finally {
        if (!cancelled) setConfigLoading(false)
      }
    }
    void loadConfig()
    return () => {
      cancelled = true
    }
  }, [handsetPort])

  // Emit start_install when we have a pending install and are connected
  useEffect(() => {
    if (pendingInstallId && state.connected) {
      emitStartInstall(pendingInstallId)
      onInstallStarted?.()
    }
  }, [pendingInstallId, state.connected, emitStartInstall, onInstallStarted])

  // Update UI state when socket state changes
  useEffect(() => {
    updateFromRequest(state.currentRequest)
    setShowAlertDetails(false)
  }, [state.currentRequest, updateFromRequest])
  const alertDetails = useMemo(() => {
    if (!state.currentRequest) return null
    const hasDetails = !!state.currentRequest.details || state.currentRequest.title.includes('Query content:')
    if (!hasDetails) return null
    return parseHandsetError(state.currentRequest.title, state.currentRequest.details)
  }, [state.currentRequest])

  const toggleMessageDetails = (messageId: string) => {
    setExpandedMessageIds(prev => ({
      ...prev,
      [messageId]: !prev[messageId],
    }))
  }

  // Keyboard shortcuts
  useHandsetKeyboard({
    uiState,
    enabled: state.connected && !!state.currentRequest && !menuOpen,
    onSubmit: () => {
      sendInput(uiState.inputValue, uiState.requestId)
      clearInput()
      focusInput()
    },
    onBack: () => {
      sendInput('back', uiState.requestId, true)
    },
    onButtonSelect: (option: string) => {
      sendInput(option, uiState.requestId, true)
    },
  })

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault()
    sendInput(uiState.inputValue, uiState.requestId)
    clearInput()
    focusInput()
  }

  const handleButtonClick = (option: string) => {
    sendInput(option, uiState.requestId, true)
  }

  const handleBackClick = () => {
    sendInput('back', uiState.requestId, true)
  }

  const handleLogout = () => {
    window.location.href = `/logout?next=${encodeURIComponent(standardLayout ? '/handset' : '/handset?layout=classic')}`
  }

  // Show loading state while fetching config
  if (configLoading) {
    return (
      <div className={`h-full w-full bg-slate-50 flex flex-col items-center justify-center ${className}`}>
        <div className="text-center">
          <div className="animate-pulse text-slate-600 mb-4">Loading handset configuration...</div>
          <div className="w-8 h-8 border-2 border-slate-300 border-t-slate-600 rounded-full animate-spin mx-auto"></div>
        </div>
      </div>
    )
  }

  if (standardLayout) {
    return (
      <ExperimentalHandset
        state={state}
        uiState={uiState}
        inputRef={inputRef}
        className={className}
        menuRef={menuRef}
        menuOpen={menuOpen}
        onMenuOpenChange={setMenuOpen}
        onInputChange={setInputValue}
        onSubmit={handleSubmit}
        onSelect={handleButtonClick}
        onBack={handleBackClick}
        onReconnect={reconnect}
        onLogout={handleLogout}
        onToggleLayout={toggleLayout}
        onClearMessages={clearMessages}
      />
    )
  }

  return (
    <div className={`h-full w-full bg-slate-50 flex flex-col ${className}`}>
      {/* Header */}
      <div className="bg-slate-800 text-white p-4 flex items-center shadow-lg min-h-[72px]">
        <div className="w-20 flex justify-start">
          {state.connected && state.currentRequest && uiState.showBack && (
            <button
              onClick={handleBackClick}
              className="flex items-center gap-2 px-3 py-2 bg-slate-700 hover:bg-slate-600 rounded-lg transition-colors"
            >
              <ArrowLeft className="h-4 w-4" />
              <span>Back</span>
            </button>
          )}
        </div>

        <h1 className="text-xl font-semibold flex-1 text-center">{state.title}</h1>

        <div className="w-20 flex justify-end">
          <div ref={menuRef} className="relative">
            <button
              type="button"
              onClick={() => setMenuOpen(prev => !prev)}
              className="relative flex items-center justify-center rounded-lg p-2 hover:bg-slate-700 transition-colors"
              aria-haspopup="menu"
              aria-expanded={menuOpen}
              aria-label="Open handset menu"
            >
              <Menu className="h-5 w-5" />
              <span
                className={`absolute -right-0.5 -top-0.5 h-2.5 w-2.5 rounded-full border border-slate-800 ${
                  state.connected ? 'bg-green-400' : state.connecting ? 'bg-yellow-400' : 'bg-red-400'
                }`}
              />
            </button>

            {menuOpen && (
              <div
                role="menu"
                className="absolute right-0 top-12 z-50 w-64 overflow-hidden rounded-xl border border-slate-200 bg-white text-slate-800 shadow-xl"
              >
                <div className="border-b border-slate-100 px-4 py-3">
                  <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Connectivity</div>
                  <div className="mt-2 flex items-center gap-2">
                    {state.connected ? (
                      <Wifi className="h-4 w-4 text-green-500" />
                    ) : (
                      <WifiOff className="h-4 w-4 text-red-500" />
                    )}
                    <div>
                      <div className="text-sm font-medium">
                        {state.connected ? 'Connected' : state.connecting ? 'Connecting...' : 'Disconnected'}
                      </div>
                      <div className="text-xs text-slate-500">Handset server port {configuredPort}</div>
                    </div>
                  </div>
                </div>

                {!state.connected && (
                  <button
                    type="button"
                    onClick={() => {
                      reconnect()
                      setMenuOpen(false)
                    }}
                    className="flex w-full items-center gap-3 px-4 py-3 text-left text-sm hover:bg-slate-50"
                    role="menuitem"
                  >
                    <RotateCcw className="h-4 w-4 text-slate-500" />
                    Reconnect
                  </button>
                )}

                <button
                  type="button"
                  onClick={toggleLayout}
                  className="flex min-h-12 w-full items-center px-4 py-3 text-left text-sm hover:bg-slate-50"
                  role="menuitem"
                >
                  Use standard layout
                </button>

                <button
                  type="button"
                  onClick={handleLogout}
                  className="flex w-full items-center gap-3 border-t border-slate-100 px-4 py-3 text-left text-sm text-red-600 hover:bg-red-50"
                  role="menuitem"
                >
                  <LogOut className="h-4 w-4" />
                  Logout
                </button>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Main Content */}
      <div className="flex-1 p-6 flex flex-col max-w-md mx-auto w-full">
        <div className="bg-white rounded-xl shadow-lg p-8 w-full">
          {/* Status/Instructions */}
          {state.connecting && (
            <div className="text-center text-slate-600 mb-6">
              <div className="animate-pulse">Connecting to handset server...</div>
            </div>
          )}

          {!state.connecting && !state.connected && (
            <div className="text-center text-red-600 mb-6">
              <div className="font-medium">Connection Lost</div>
              <div className="text-sm mt-1">Unable to connect to handset server</div>
            </div>
          )}

          {state.connected && !state.currentRequest && (
            <div role="status" className="text-center text-slate-600 mb-6">
              Please wait…
            </div>
          )}
          {state.connected && state.currentRequest && (
            <div className="text-center text-slate-700 mb-6">
              {alertDetails?.details ? (
                <div className="rounded-xl border border-red-200 bg-red-50 px-5 py-4 text-left">
                  <div className="flex items-start gap-3">
                    <div className="mt-0.5 rounded-full bg-red-100 p-1.5 text-red-600">
                      <AlertTriangle className="h-4 w-4" />
                    </div>
                    <div className="flex-1">
                      <div className="text-sm font-semibold uppercase tracking-wide text-red-600">Error</div>
                      <div className="mt-1 text-base font-semibold text-red-800">
                        <MarkdownText>{alertDetails.message}</MarkdownText>
                      </div>
                      <div className="mt-2">
                        <button
                          type="button"
                          onClick={() => setShowAlertDetails(prev => !prev)}
                          className="text-xs text-red-700 hover:text-red-900 underline"
                        >
                          {showAlertDetails ? 'Hide details' : 'Show details'}
                        </button>
                        {showAlertDetails && (
                          <pre className="mt-2 text-left text-[11px] text-red-800 whitespace-pre-wrap bg-white/80 border border-red-200 rounded-lg p-2">
                            {alertDetails.details}
                          </pre>
                        )}
                      </div>
                    </div>
                  </div>
                </div>
              ) : (
                <MarkdownText className="text-lg font-normal leading-relaxed">
                  {state.currentRequest.title}
                </MarkdownText>
              )}
            </div>
          )}

          {/* Input Form */}
          {state.connected && !state.currentRequest && (
            <div role="status" className="text-center text-slate-600 mb-6">
              Please wait…
            </div>
          )}
          {state.connected && state.currentRequest && (uiState.showInput || uiState.showSubmit) && (
            <form onSubmit={handleSubmit} className="space-y-4">
              {uiState.showInput && (
                <div className="relative">
                  <input
                    ref={inputRef}
                    type={uiState.inputType}
                    inputMode={uiState.inputMode}
                    step={uiState.inputType === 'number' ? 'any' : undefined}
                    value={uiState.inputValue}
                    onChange={e => setInputValue(e.target.value)}
                    className={`w-full px-4 py-3 border border-slate-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500 text-lg [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none ${
                      uiState.inputSuffix ? 'pr-28' : ''
                    }`}
                    placeholder=""
                    autoFocus
                  />
                  {uiState.inputSuffix && (
                    <span
                      aria-hidden="true"
                      className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 rounded-md border border-slate-200 bg-slate-100 px-3 py-1.5 text-sm font-semibold text-slate-500"
                    >
                      {uiState.inputSuffix}
                    </span>
                  )}
                </div>
              )}

              {uiState.showSubmit && (
                <button
                  type="submit"
                  className="w-full bg-blue-600 hover:bg-blue-700 text-white py-3 px-4 rounded-lg font-medium transition-colors"
                >
                  Submit
                </button>
              )}
            </form>
          )}

          {/* Button Options */}
          {state.connected && state.currentRequest && uiState.showButtons && uiState.buttonOptions.length > 0 && (
            <div className="space-y-2">
              {uiState.buttonOptions.map((option, index) => (
                <button
                  key={index}
                  onClick={() => handleButtonClick(option)}
                  className="w-full bg-slate-100 hover:bg-slate-200 text-slate-800 py-3 px-4 rounded-lg font-medium transition-colors text-left"
                >
                  {option}
                </button>
              ))}
            </div>
          )}
        </div>

        {/* Messages */}
        {state.messages.length > 0 && (
          <div className="mt-6 w-full space-y-2">
            {state.messages.map(message => (
              <div
                key={message.id}
                className={`p-3 rounded-lg text-sm ${
                  message.type === 'error'
                    ? 'bg-red-50 text-red-800 border border-red-200'
                    : 'bg-green-50 text-green-800 border border-green-200'
                }`}
              >
                <div>{message.message}</div>
                {message.details && (
                  <div className="mt-2">
                    <button
                      type="button"
                      onClick={() => toggleMessageDetails(message.id)}
                      className="text-xs text-slate-500 hover:text-slate-700 underline"
                    >
                      {expandedMessageIds[message.id] ? 'Hide details' : 'Show details'}
                    </button>
                    {expandedMessageIds[message.id] && (
                      <pre className="mt-2 text-left text-[11px] text-slate-600 whitespace-pre-wrap bg-white/70 border border-red-200 rounded-lg p-2">
                        {message.details}
                      </pre>
                    )}
                  </div>
                )}
              </div>
            ))}

            {state.messages.length > 1 && (
              <button onClick={clearMessages} className="text-sm text-slate-500 hover:text-slate-700 underline">
                Clear messages
              </button>
            )}
          </div>
        )}

        {/* Connection Help */}
        {!state.connecting && !state.connected && (
          <div className="mt-6 text-center text-sm text-slate-500">
            <p>Make sure the handset server is running on port {configuredPort}</p>
            <button onClick={reconnect} className="mt-2 text-blue-600 hover:text-blue-800 underline">
              Try reconnecting
            </button>
          </div>
        )}
      </div>
    </div>
  )
}
