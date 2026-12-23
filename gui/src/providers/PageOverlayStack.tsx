import React from 'react'
import { usePageSystem } from './PageSystemContext'
import { PageOverlayRenderer } from './PageOverlayRenderer'

export function PageOverlayStack({ designMode = false }: { designMode?: boolean }) {
  const { overlays, overlayStates, updateOverlayState, closeOverlay } = usePageSystem()

  return (
    <>
      {overlays.map((overlay, index) => (
        <PageOverlayRenderer
          key={overlay.id}
          overlay={overlay}
          onClose={() => closeOverlay(overlay.id)}
          contentReady={overlayStates[overlay.id]?.contentReady || false}
          setContentReady={ready => updateOverlayState(overlay.id, { contentReady: ready })}
          isClosing={overlayStates[overlay.id]?.isClosing || false}
          zIndex={50 + index * 10} // Stack overlays with increasing z-index
          designMode={designMode}
        />
      ))}
    </>
  )
}
