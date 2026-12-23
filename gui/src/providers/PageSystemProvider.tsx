import React, { useState, useEffect } from 'react'
import { AlertCircle, CheckCircle2 } from 'lucide-react'
import {
  PageSystemContext,
  PageSystemContextType,
  PageOverlayState,
  PageOverlayInternalState,
  FlashTone,
} from './PageSystemContext'

export function PageSystemProvider({ children }: { children: React.ReactNode }) {
  // Overlay stack - supports nested overlays
  const [overlays, setOverlays] = useState<PageOverlayState[]>([])
  const [overlayStates, setOverlayStates] = useState<Record<string, PageOverlayInternalState>>({})

  // Page refresh coordination
  const [refreshToken, setRefreshToken] = useState<number>(0)
  const [dataRefreshToken, setDataRefreshToken] = useState<number>(0)
  const [flash, setFlash] = useState<{ id: number; message: string; tone: FlashTone } | null>(null)
  const [flashVisible, setFlashVisible] = useState(false)
  const flashIdRef = React.useRef(0)

  // Per-overlay refresh tokens for overlay content
  const [overlayRefreshTokens, setOverlayRefreshTokens] = useState<Record<string, number>>({})
  const [overlayDataRefreshTokens, setOverlayDataRefreshTokens] = useState<Record<string, number>>({})

  // Utility function to generate unique overlay IDs
  const makeOverlayId = () => `ov_${Math.random().toString(36).slice(2, 8)}${Date.now().toString(36)}`

  // Function to close overlay with animation
  const closeOverlay = (overlayId?: string) => {
    if (overlayId) {
      // Close specific overlay and all overlays above it in the stack
      const targetIndex = overlays.findIndex(o => o.id === overlayId)
      if (targetIndex !== -1) {
        const overlaysToClose = overlays.slice(targetIndex)

        // Start closing animations for all overlays to be closed
        const newStates = { ...overlayStates }
        overlaysToClose.forEach(overlay => {
          newStates[overlay.id] = { ...newStates[overlay.id], isClosing: true }
        })
        setOverlayStates(newStates)

        // Remove overlays after animation
        setTimeout(() => {
          setOverlays(prev => prev.slice(0, targetIndex))
          setOverlayStates(prev => {
            const updated = { ...prev }
            overlaysToClose.forEach(overlay => {
              delete updated[overlay.id]
            })
            return updated
          })
        }, 300) // Match animation duration
      }
    } else {
      // Close the topmost overlay
      const topOverlay = overlays[overlays.length - 1]
      if (topOverlay) {
        closeOverlay(topOverlay.id)
      }
    }
  }

  // Close all overlays immediately (no animation), used for direct navigation
  const closeAllOverlays = () => {
    if (overlays.length === 0) return
    setOverlays([])
    setOverlayStates({})
  }

  // Function to open overlay (adds to stack)
  const openOverlay = (config: Omit<PageOverlayState, 'id'>) => {
    const newOverlay = {
      id: makeOverlayId(),
      ...config,
    }

    setOverlays(prev => [...prev, newOverlay])
    setOverlayStates(prev => ({
      ...prev,
      [newOverlay.id]: { contentReady: false, isClosing: false },
    }))
    // Initialize refresh token for this overlay's content
    setOverlayRefreshTokens(prev => ({
      ...prev,
      [newOverlay.id]: 0,
    }))
    setOverlayDataRefreshTokens(prev => ({
      ...prev,
      [newOverlay.id]: 0,
    }))
  }

  // Function to trigger only data refreshes (smooth, no config reload)
  const refreshData = React.useCallback(() => {
    setDataRefreshToken(prev => prev + 1)
    setOverlayDataRefreshTokens(prev => {
      const next = { ...prev }
      Object.keys(next).forEach(id => {
        next[id] = (next[id] || 0) + 1
      })
      return next
    })

    // Also dispatch a global event
    window.dispatchEvent(new CustomEvent('refresh-datatables'))
  }, [])

  // Function to trigger full page refreshes (including config)
  const refreshPages = React.useCallback(() => {
    setRefreshToken(prev => prev + 1)
    setOverlayRefreshTokens(prev => {
      const next = { ...prev }
      Object.keys(next).forEach(id => {
        next[id] = (next[id] || 0) + 1
      })
      return next
    })

    // Also trigger data refresh when page refresh is called
    refreshData()
  }, [refreshData])

  const showFlash = React.useCallback((message: string, tone: FlashTone = 'success') => {
    flashIdRef.current += 1
    setFlash({ id: flashIdRef.current, message, tone })
  }, [])

  useEffect(() => {
    if (!flash) return

    setFlashVisible(true)
    // Problems, and longer messages, need time to be read.
    const shownFor = flash.tone === 'error' ? 8000 : flash.message.length > 60 ? 6000 : 3000
    const fadeTimer = window.setTimeout(() => setFlashVisible(false), shownFor - 400)
    const removeTimer = window.setTimeout(() => {
      setFlash(current => (current?.id === flash.id ? null : current))
    }, shownFor)

    return () => {
      window.clearTimeout(fadeTimer)
      window.clearTimeout(removeTimer)
    }
  }, [flash])

  // An error belongs to the page it happened on. A success message stays, as
  // saving often moves to another page.
  useEffect(() => {
    if (flash?.tone !== 'error') return
    const page = () => window.location.hash.split('?')[0]
    const shownOn = page()
    const clear = () => {
      if (page() !== shownOn) setFlash(null)
    }
    window.addEventListener('hashchange', clear)
    return () => window.removeEventListener('hashchange', clear)
  }, [flash])

  // Expose refresh functionality to the global window object
  useEffect(() => {
    ;(window as any).refreshAllDataTables = refreshData
    return () => {
      delete (window as any).refreshAllDataTables
    }
  }, [refreshData])

  // Function to update an overlay's title
  const setOverlayTitle = (overlayId: string, title: string) => {
    setOverlays(prev => prev.map(o => (o.id === overlayId ? { ...o, title } : o)))
  }

  // Function to refresh the content of a specific overlay
  const refreshOverlayContent = (overlayId: string) => {
    setOverlayRefreshTokens(prev => ({
      ...prev,
      [overlayId]: (prev[overlayId] || 0) + 1,
    }))
  }

  // Function to get refresh token for content embedded in an overlay
  const getOverlayRefreshToken = (overlayId: string): number => {
    return overlayRefreshTokens[overlayId] || 0
  }

  // Handle PostMessage communication (updated for overlay stack)
  useEffect(() => {
    const onMsg = (e: MessageEvent) => {
      if (!e || !e.data || typeof e.data !== 'object') return
      const { type, overlayId } = e.data as any

      if (type === 'embedded:close_and_refresh') {
        // If message targets a specific overlay id
        if (overlayId) {
          // Only close if we have that specific overlay
          const overlayIndex = overlays.findIndex(o => o.id === overlayId)
          if (overlayIndex !== -1) {
            closeOverlay(overlayId)

            // Refresh ALL parents in the overlay chain (cascade refresh)
            const randomDelay = Math.random() * 100 // 0-100ms random delay
            setTimeout(() => {
              // Refresh the root page
              setRefreshToken(r => r + 1)

              // Refresh all parent overlays (from direct parent up to root)
              for (let i = overlayIndex - 1; i >= 0; i--) {
                const parentOverlay = overlays[i]
                if (parentOverlay) {
                  refreshOverlayContent(parentOverlay.id)
                }
              }
            }, randomDelay)
          }
          return
        }
        // Fallback (legacy): close topmost overlay and refresh globally
        if (overlays.length > 0) {
          closeOverlay()
          setRefreshToken(r => r + 1)
        }
      } else if (type === 'embedded:open_overlay') {
        try {
          const { mode, title, page, params } = e.data as any
          const search = typeof params === 'string' ? new URLSearchParams(params) : new URLSearchParams()
          openOverlay({
            mode: mode === 'modal' ? 'modal' : 'side',
            title: title || page,
            page,
            params: search,
          })
        } catch {}
      }
    }

    window.addEventListener('message', onMsg)
    return () => window.removeEventListener('message', onMsg)
  }, [overlays])

  // Helper function to update overlay state
  const updateOverlayState = (overlayId: string, updates: Partial<PageOverlayInternalState>) => {
    setOverlayStates(prev => ({
      ...prev,
      [overlayId]: { ...prev[overlayId], ...updates },
    }))
  }

  const contextValue: PageSystemContextType = {
    overlays,
    overlayStates,
    updateOverlayState,
    openOverlay,
    closeOverlay,
    setOverlayTitle,
    closeAllOverlays,
    refreshPages,
    refreshData,
    showFlash,
    refreshToken,
    dataRefreshToken,
    getOverlayRefreshToken,
    getOverlayDataRefreshToken: id => overlayDataRefreshTokens[id] || 0,
    refreshOverlayContent,
    refreshOverlayData: id => {
      setOverlayDataRefreshTokens(prev => ({ ...prev, [id]: (prev[id] || 0) + 1 }))
    },
  }

  return (
    <PageSystemContext.Provider value={contextValue}>
      {children}
      {flash && (
        <div
          className={`pointer-events-none fixed left-1/2 top-4 z-[10000] flex max-w-[calc(100vw-2rem)] -translate-x-1/2 items-center gap-2 rounded-full px-4 py-2 text-sm font-medium text-white shadow-lg ring-1 transition-all duration-300 sm:max-w-xl ${
            flash.tone === 'error' ? 'bg-red-600 ring-red-700/20' : 'bg-emerald-600 ring-emerald-700/20'
          } ${flashVisible ? 'translate-y-0 opacity-100' : '-translate-y-2 opacity-0'}`}
          role={flash.tone === 'error' ? 'alert' : 'status'}
          aria-live={flash.tone === 'error' ? 'assertive' : 'polite'}
        >
          {flash.tone === 'error' ? (
            <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
          ) : (
            <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
          )}
          <span className="min-w-0 whitespace-pre-line break-words">{flash.message}</span>
        </div>
      )}
    </PageSystemContext.Provider>
  )
}
