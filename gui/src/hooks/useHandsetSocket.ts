import { useState, useEffect, useRef, useCallback } from 'react'
import { io, Socket } from 'socket.io-client'
import { getWhoAmI } from '../lib/api'
import { parseHandsetError } from '../lib/handsetErrors'

export type HandsetInputType = 'input' | 'alert' | 'buttons'
export type HandsetHtmlInputType = 'text' | 'number' | 'tel'
export type HandsetInputMode = 'none' | 'text' | 'tel' | 'url' | 'email' | 'numeric' | 'decimal' | 'search'

export type HandsetInputRequest = {
  title: string
  request_id?: string
  type: HandsetInputType
  options?: string[]
  details?: string
  severity?: 'error' | 'info'
  prompt_label?: string
  promptLabel?: string
  input_label?: string
  inputLabel?: string
  input_suffix?: string
  inputSuffix?: string
  input_type?: HandsetHtmlInputType
  inputType?: HandsetHtmlInputType
  input_mode?: HandsetInputMode
  inputMode?: HandsetInputMode
  sensitive?: boolean
}

export type HandsetMessage = {
  id: string
  type: 'error' | 'success'
  message: string
  details?: string
  timestamp: number
}

export type HandsetState = {
  connected: boolean
  connecting: boolean
  currentRequest: HandsetInputRequest | null
  messages: HandsetMessage[]
  title: string
}

export type UseHandsetSocketReturn = {
  state: HandsetState
  socket: Socket | null
  // option: the input is a menu choice (button, back), not typed or scanned
  // text. The server uses it so a scan that reads like a command stays a scan.
  sendInput: (input: string, requestId?: string, option?: boolean) => void
  emitStartInstall: (installId: number) => void
  clearMessages: () => void
  reconnect: () => void
}

const getHandsetSocketUrl = (handsetPort: number): string => {
  if (typeof window === 'undefined') {
    return `http://localhost:${handsetPort}`
  }

  const hostname = window.location.hostname
  const isLocalHost = hostname === 'localhost' || hostname === '127.0.0.1' || hostname === '[::1]' || hostname === '::1'

  if (isLocalHost) {
    return `http://localhost:${handsetPort}`
  }

  return window.location.origin
}

/**
 * Custom hook for managing handset socket connection and state
 * Handles authentication, reconnection, and socket event management
 */
export const useHandsetSocket = (handsetPort: number | null = 8081): UseHandsetSocketReturn => {
  const [state, setState] = useState<HandsetState>({
    connected: false,
    connecting: true,
    currentRequest: null,
    messages: [],
    title: 'Warehouse Together',
  })

  const socketRef = useRef<Socket | null>(null)
  const requestRef = useRef<HandsetInputRequest | null>(null)
  const [connectionAttempt, setConnectionAttempt] = useState(0)

  const addMessage = useCallback((message: string, type: 'error' | 'success', details?: string) => {
    const parsed = type === 'error' ? parseHandsetError(message, details) : { message }
    const newMessage: HandsetMessage = {
      id: Date.now().toString(),
      type,
      message: parsed.message,
      details: parsed.details,
      timestamp: Date.now(),
    }

    setState(prev => ({
      ...prev,
      messages: [...prev.messages, newMessage],
    }))
  }, [])

  const displayDisconnectMessage = useCallback((message: string) => {
    setState(prev => ({
      ...prev,
      messages: [
        {
          id: Date.now().toString(),
          type: 'error' as const,
          message,
          timestamp: Date.now(),
        },
      ],
    }))
  }, [])

  // Each effect owns one socket. Pending authentication may finish after cleanup,
  // so both initialization and callbacks must check that this attempt is current.
  useEffect(() => {
    if (handsetPort === null) return
    let cancelled = false
    let socket: Socket | null = null
    const active = () => !cancelled && socketRef.current === socket
    requestRef.current = null
    setState(prev => ({ ...prev, connected: false, connecting: true, currentRequest: null }))

    const initialize = async () => {
      try {
        const whoAmI = await getWhoAmI()
        if (cancelled) return
        if (whoAmI.user?.handset_reauthentication_required) {
          window.location.assign('/logout?next=%2Fhandset')
          return
        }
        const handsetToken = whoAmI.authenticated && whoAmI.user?.handset_token
        if (!handsetToken) {
          setState(prev => ({ ...prev, connecting: false }))
          displayDisconnectMessage('Please sign in to use the handset.')
          return
        }
        socket = io(getHandsetSocketUrl(handsetPort), {
          path: '/socket.io',
          auth: { handsetToken },
          autoConnect: false,
        })
        socketRef.current = socket
        socket.on('connect', () => {
          if (!active()) return
          // Buffered input_request events can precede connect. Preserve them.
          setState(prev => ({ ...prev, connected: true, connecting: false }))
        })
        socket.on('disconnect', (reason: string) => {
          if (!active()) return
          requestRef.current = null
          setState(prev => ({ ...prev, connected: false, connecting: false, currentRequest: null }))
          displayDisconnectMessage(
            reason === 'io server disconnect'
              ? 'This handset connection was closed by the server. It may have been opened on another connection.'
              : 'Connection lost. Please check your connection or try reconnecting.'
          )
        })
        socket.on('input_request', (data: HandsetInputRequest | null = null) => {
          if (!active()) return
          requestRef.current = data
          setState(prev => ({ ...prev, currentRequest: data, messages: [] }))
        })
        socket.on('title', (data: { title: string }) => {
          if (active()) setState(prev => ({ ...prev, title: data.title }))
        })
        socket.on('error', (data: { message: string; details?: string }) => {
          if (active()) addMessage(data.message, 'error', data.details)
        })
        socket.on('success', (data: { message: string }) => {
          if (active()) addMessage(data.message, 'success')
        })
        socket.on('session_ended', () => {
          if (!active()) return
          requestRef.current = null
          socket?.disconnect()
          window.location.assign('/logout?next=%2Fhandset')
        })
        socket.on('refresh_desktop_ui', () => {
          if (!active()) return
          window.dispatchEvent(new CustomEvent('refresh-datatables'))
          if (typeof (window as any).refreshAllDataTables === 'function') {
            ;(window as any).refreshAllDataTables()
          }
        })
        socket.on('connect_error', (error?: Error & { data?: { code?: string; message?: string } }) => {
          if (!active()) return
          if (error?.data?.code === 'SESSION_ENDED') {
            window.location.assign('/logout?next=%2Fhandset')
            return
          }
          requestRef.current = null
          setState(prev => ({ ...prev, connected: false, connecting: false, currentRequest: null }))
          displayDisconnectMessage(
            error?.data?.message ||
              'Failed to connect to handset server. Please check if the handset server is running.'
          )
        })
        socket.connect()
      } catch {
        if (cancelled) return
        setState(prev => ({ ...prev, connecting: false, connected: false }))
        displayDisconnectMessage('Failed to initialize handset connection.')
      }
    }
    void initialize()
    return () => {
      cancelled = true
      if (socketRef.current === socket) {
        socketRef.current = null
        requestRef.current = null
      }
      socket?.removeAllListeners()
      socket?.disconnect()
    }
  }, [handsetPort, connectionAttempt, addMessage, displayDisconnectMessage])

  const sendInput = useCallback(
    (input: string, requestId?: string, option = false) => {
      if (socketRef.current?.connected) {
        const request = requestRef.current
        if (!request) return
        if (!request.request_id) {
          addMessage('The handset connection needs updating. Please refresh this page and reconnect.', 'error')
          return
        }
        if (requestId !== request.request_id) return
        // Clear synchronously as well as in React state: two taps in one frame
        // must not produce two responses. Reconnect restores the server's truth.
        requestRef.current = null
        setState(prev => ({ ...prev, currentRequest: null }))
        socketRef.current.emit('input_response', { input, request_id: request.request_id, option })
      } else {
        console.warn('Cannot send input: socket not connected')
        addMessage('Cannot send input: not connected to server', 'error')
      }
    },
    [addMessage]
  )

  const emitStartInstall = useCallback(
    (installId: number) => {
      if (socketRef.current?.connected) {
        console.log('Emitting start_install for install_id:', installId)
        socketRef.current.emit('start_install', { install_id: installId })
      } else {
        console.warn('Cannot start install: socket not connected')
        addMessage('Cannot start install: not connected to server', 'error')
      }
    },
    [addMessage]
  )

  const clearMessages = useCallback(() => {
    setState(prev => ({ ...prev, messages: [] }))
  }, [])

  const reconnect = useCallback(() => {
    // Disable submissions immediately; the effect cleans up the old transport.
    requestRef.current = null
    setState(prev => ({ ...prev, connected: false, connecting: true, currentRequest: null, messages: [] }))
    setConnectionAttempt(attempt => attempt + 1)
  }, [])

  return {
    state,
    socket: socketRef.current,
    sendInput,
    emitStartInstall,
    clearMessages,
    reconnect,
  }
}
