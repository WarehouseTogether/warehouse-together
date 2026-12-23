import { DelayedLoading } from '../components/core/DelayedLoading'
import { DialogOverlay, DialogPanel } from '../components/core/DialogOverlay'
import React, { useCallback, useRef, useState, useEffect } from 'react'
import { Maximize2, Settings } from 'lucide-react'
import EmbeddedPage from '../modules/EmbeddedPage'
import { PageOverlayState, usePageSystem } from './PageSystemContext'
import PageEditorPopover from '../modules/PageEditorPopover'
import { getPageConfig, type PageConfig } from '../lib/api'
import { confirmDiscardLayout } from '../lib/dialogs'

type PageOverlayRendererProps = {
  overlay: PageOverlayState
  onClose: () => void
  contentReady: boolean
  setContentReady: (ready: boolean) => void
  isClosing: boolean
  zIndex?: number
  designMode?: boolean
}

export function PageOverlayRenderer({
  overlay,
  onClose,
  contentReady,
  setContentReady,
  isClosing,
  zIndex = 50,
  designMode = false,
}: PageOverlayRendererProps) {
  const modalHeaderRef = useRef<HTMLDivElement | null>(null)
  const modalContentRef = useRef<HTMLDivElement | null>(null)
  const [modalWidth, setModalWidth] = useState<number | null>(null)
  const firstMeasureRef = useRef<boolean>(false)
  const [contentVisible, setContentVisible] = useState<boolean>(false)
  const [contentMaxHeight, setContentMaxHeight] = useState<number | null>(null)
  const { refreshOverlayContent } = usePageSystem()

  const [layoutDraft, setLayoutDraft] = useState<PageConfig | null>(null)
  const [showEditor, setShowEditor] = useState(false)
  const [loadedConfig, setLoadedConfig] = useState<PageConfig | null>(null)

  useEffect(() => {
    if (!designMode) {
      setShowEditor(false)
      setLayoutDraft(null)
      setLoadedConfig(null)
    }
  }, [designMode])

  // Debounce sizing to avoid visible jumps after initial show
  const settleTimerRef = useRef<number | null>(null)
  const pendingSizeRef = useRef<{ w: number; contentMaxH: number; type: 'form' | 'table' } | null>(null)
  const appliedSizeRef = useRef<{ w: number; contentMaxH: number; type: 'form' | 'table' } | null>(null)
  useEffect(() => {
    return () => {
      if (settleTimerRef.current) window.clearTimeout(settleTimerRef.current)
    }
  }, [])

  useEffect(() => {
    setModalWidth(null)
    setContentMaxHeight(null)
    setContentVisible(false)
    firstMeasureRef.current = false
    pendingSizeRef.current = null
    appliedSizeRef.current = null
    if (settleTimerRef.current) {
      window.clearTimeout(settleTimerRef.current)
      settleTimerRef.current = null
    }
  }, [overlay.id, overlay.page, overlay.params.toString()])

  // Load page config when editor requested
  useEffect(() => {
    if (!showEditor) return
    let cancelled = false
    ;(async () => {
      try {
        const cfg = await getPageConfig(overlay.page, overlay.params)
        if (!cancelled) setLoadedConfig(cfg)
      } catch {}
    })()
    return () => {
      cancelled = true
    }
  }, [showEditor, overlay.page, overlay.params.toString()])

  const handleResize = useCallback(
    ({
      width,
      type,
      uiMinWidth,
    }: {
      height: number
      width: number
      type: 'form' | 'table'
      uiMinWidth?: number | null
    }) => {
      const headerH = modalHeaderRef.current?.offsetHeight || 48
      const maxH = Math.round(window.innerHeight * 0.9)
      const viewportMax = Math.round(window.innerWidth * 0.8)
      const defaultFormWidth = Math.min(960, Math.round(window.innerWidth * 0.72))
      let baseWidth =
        uiMinWidth && uiMinWidth > 0
          ? uiMinWidth
          : type === 'form'
            ? Math.min(Math.max(width, 680), defaultFormWidth)
            : viewportMax
      baseWidth = Math.min(baseWidth, viewportMax)
      baseWidth = Math.max(baseWidth, type === 'form' ? 560 : 360)
      const contentMaxH = Math.max(120, maxH - headerH)

      pendingSizeRef.current = { w: baseWidth, contentMaxH, type }
      if (settleTimerRef.current) window.clearTimeout(settleTimerRef.current)
      settleTimerRef.current = window.setTimeout(() => {
        const pending = pendingSizeRef.current
        if (pending) {
          const last = appliedSizeRef.current
          const widthChanged = !last || last.type !== pending.type || Math.abs(last.w - pending.w) > 4
          const heightChanged = !last || Math.abs(last.contentMaxH - pending.contentMaxH) > 4

          if (heightChanged) setContentMaxHeight(pending.contentMaxH)
          if (widthChanged) {
            setModalWidth(prev => {
              const prevNum = typeof prev === 'number' ? prev : 0
              if (pending.type === 'form') return pending.w
              return Math.max(prevNum, pending.w)
            })
          }
          appliedSizeRef.current = pending
        }
        if (!firstMeasureRef.current) {
          firstMeasureRef.current = true
          window.requestAnimationFrame(() => {
            setContentVisible(true)
          })
        }
      }, 120)
    },
    []
  )

  const closePage = async () => {
    if (layoutDraft && !(await confirmDiscardLayout())) return false
    onClose()
    return true
  }

  return (
    <DialogOverlay
      label={overlay.title || 'Page'}
      onClose={closePage}
      placement={overlay.mode === 'modal' ? 'center' : 'drawer'}
      zIndex={zIndex}
      backdropVisible={contentReady && !isClosing}
      ready={overlay.mode === 'modal' ? contentVisible : contentReady}
      closing={isClosing}
    >
      <DelayedLoading active={!contentReady && !isClosing}>
        <div className="absolute inset-0 grid place-items-center pointer-events-none">
          <div className="px-4 py-3 text-sm text-slate-200 bg-black/40 rounded-lg">Loading…</div>
        </div>
      </DelayedLoading>
      <DialogPanel
        animated={false}
        className={`${
          overlay.mode === 'modal'
            ? isClosing
              ? 'overflow-hidden bg-white rounded-2xl shadow-xl transition-opacity duration-200 motion-reduce:transition-none ease-out opacity-0'
              : `overflow-hidden bg-white rounded-2xl shadow-xl transition-opacity duration-200 motion-reduce:transition-none ${contentVisible ? 'opacity-100' : 'opacity-0 pointer-events-none'}`
            : `absolute right-0 top-0 h-full max-h-none w-[min(720px,96vw)] bg-white shadow-xl border-l transition-transform duration-300 motion-reduce:transition-none ease-out ${
                contentReady && !isClosing ? 'translate-x-0' : 'translate-x-full'
              }`
        }`}
        style={
          overlay.mode === 'modal'
            ? { width: modalWidth ? `${modalWidth}px` : 'min(680px, calc(100vw - 2rem))', maxHeight: '90vh' }
            : undefined
        }
        data-overlay-mode={overlay.mode}
        data-overlay-id={overlay.id}
      >
        <div ref={modalHeaderRef} className="px-4 py-3 border-b flex items-center justify-between">
          <div className="font-semibold text-slate-800">{overlay.title}</div>
          <div className="flex items-center gap-2">
            {contentVisible && designMode && (
              <button
                className="rounded p-1 text-slate-600 hover:bg-slate-100"
                title="Edit this overlay page"
                onClick={() => setShowEditor(true)}
              >
                <Settings className="h-4 w-4" />
              </button>
            )}
            <button
              className="rounded p-1 text-slate-600 hover:bg-slate-100"
              title="Open full page"
              onClick={async () => {
                const paramsStr = overlay.params?.toString() || ''
                const encodedPage = encodeURIComponent(overlay.page).replace(/%2F/g, '/')
                const hash = `#/pages/${encodedPage}${paramsStr ? `?${paramsStr}` : ''}`
                if (await closePage()) window.location.hash = hash
              }}
            >
              <Maximize2 className="h-4 w-4" />
            </button>
            <button className="text-sm text-slate-600 hover:underline" onClick={closePage}>
              Close
            </button>
          </div>
        </div>
        <div
          ref={modalContentRef}
          className="overflow-auto"
          style={overlay.mode === 'modal' && contentMaxHeight ? { maxHeight: `${contentMaxHeight}px` } : undefined}
        >
          <div className={contentVisible ? '' : 'opacity-0 pointer-events-none'}>
            <EmbeddedPage
              pageName={overlay.page}
              params={overlay.params}
              onReady={ready => setContentReady(ready)}
              overlayId={overlay.id}
              onLayoutDraft={designMode ? setLayoutDraft : undefined}
              onResize={handleResize}
            />
          </div>
        </div>
        {showEditor && loadedConfig && (
          <PageEditorPopover
            initialConfig={layoutDraft || loadedConfig}
            onClose={() => setShowEditor(false)}
            onDeployed={() => {
              setLayoutDraft(null)
              // refresh only this overlay's content so the editor changes appear immediately
              refreshOverlayContent(overlay.id)
            }}
          />
        )}
      </DialogPanel>
    </DialogOverlay>
  )
}
