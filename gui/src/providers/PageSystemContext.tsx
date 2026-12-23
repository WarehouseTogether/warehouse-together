import { createContext, useContext } from 'react'

export type PageOverlayState = {
  id: string
  mode: 'modal' | 'side'
  title: string
  page: string
  params: URLSearchParams
}

export type PageOverlayInternalState = {
  contentReady: boolean
  isClosing: boolean
}

export type FlashTone = 'success' | 'error'

export type PageSystemContextType = {
  // Overlay management (now supports stacking)
  overlays: PageOverlayState[]
  overlayStates: Record<string, PageOverlayInternalState>
  updateOverlayState: (overlayId: string, updates: Partial<PageOverlayInternalState>) => void
  openOverlay: (config: Omit<PageOverlayState, 'id'>) => void
  closeOverlay: (overlayId?: string) => void
  // Update overlay title after page config loads
  setOverlayTitle: (overlayId: string, title: string) => void

  // Close all overlays at once
  closeAllOverlays: () => void

  // Page refresh coordination
  refreshPages: () => void
  refreshData: () => void
  showFlash: (message: string, tone?: FlashTone) => void
  refreshToken: number
  dataRefreshToken: number

  // Get refresh token for pages embedded in overlays
  getOverlayRefreshToken: (overlayId: string) => number
  getOverlayDataRefreshToken: (overlayId: string) => number
  // Refresh a specific overlay's embedded content (used by editor after deploy)
  refreshOverlayContent: (overlayId: string) => void
  refreshOverlayData: (overlayId: string) => void
}

export const PageSystemContext = createContext<PageSystemContextType | null>(null)

export const usePageSystem = () => {
  const context = useContext(PageSystemContext)
  if (!context) {
    throw new Error('usePageSystem must be used within a PageSystemProvider')
  }
  return context
}
