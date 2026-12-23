import React, { useCallback, useLayoutEffect, useRef, useState } from 'react'
import { DelayedLoading } from './DelayedLoading'
import { PageLoadingContext } from './PageLoadingContext'

function PageSlot({ children, onReady }: { children: React.ReactNode; onReady: () => void }) {
  const [loading, setLoading] = useState(true)
  const work = useRef(new Set<symbol>())
  const frame = useRef<number | null>(null)
  const mounted = useRef(false)
  const ready = useRef(onReady)
  ready.current = onReady

  const settle = useCallback(() => {
    if (frame.current !== null) cancelAnimationFrame(frame.current)
    if (!mounted.current || work.current.size) return
    // Allow child effects to start the next loading stage (config, views, then rows).
    frame.current = requestAnimationFrame(() => {
      frame.current = requestAnimationFrame(() => {
        if (mounted.current && !work.current.size) {
          setLoading(false)
          ready.current()
        }
      })
    })
  }, [])

  const register = useCallback(() => {
    const token = Symbol()
    work.current.add(token)
    setLoading(true)
    settle()
    return () => {
      work.current.delete(token)
      settle()
    }
  }, [settle])

  useLayoutEffect(() => {
    mounted.current = true
    settle()
    return () => {
      mounted.current = false
      if (frame.current !== null) cancelAnimationFrame(frame.current)
    }
  }, [settle])

  return (
    <PageLoadingContext.Provider value={register}>
      {loading && <span hidden data-page-loading />}
      {children}
    </PageLoadingContext.Provider>
  )
}

/** Retain the visible page until its replacement is ready, without remounting the replacement. */
export function PageTransition({ pageKey, children }: { pageKey: string; children: React.ReactNode }) {
  const [displayedKey, setDisplayedKey] = useState(pageKey)
  const displayedContent = useRef(children)
  const requestedKey = useRef(pageKey)
  requestedKey.current = pageKey
  if (pageKey === displayedKey) displayedContent.current = children
  const pending = pageKey !== displayedKey
  const pages = pending
    ? [
        { key: displayedKey, content: displayedContent.current },
        { key: pageKey, content: children },
      ]
    : [{ key: pageKey, content: children }]

  return (
    <div className="relative h-full" aria-busy={pending}>
      {pages.map(page => (
        <div
          key={page.key}
          className="h-full"
          data-page-transition={page.key}
          aria-hidden={pending || undefined}
          {...(pending ? { inert: '' } : {})}
          style={
            page.key !== displayedKey
              ? { position: 'absolute', inset: 0, width: '100%', overflow: 'hidden', visibility: 'hidden' }
              : undefined
          }
        >
          <PageSlot
            onReady={() => {
              if (page.key === requestedKey.current) setDisplayedKey(page.key)
            }}
          >
            {page.content}
          </PageSlot>
        </div>
      ))}
      {pending && (
        <div className="absolute inset-0 z-20 cursor-progress">
          <DelayedLoading delayMs={150} blocksPage={false}>
            <div
              role="progressbar"
              aria-label="Loading page"
              className="absolute inset-0 flex items-center justify-center"
            >
              <div className="rounded-full bg-white p-3 shadow-sm">
                <div className="h-8 w-8 rounded-full border-2 border-indigo-600 border-t-transparent motion-safe:animate-spin" />
              </div>
            </div>
          </DelayedLoading>
          <DelayedLoading>
            <div
              role="status"
              className="absolute right-3 top-3 rounded-lg border bg-white px-3 py-2 text-sm text-slate-600 shadow-sm"
            >
              Loading page…
            </div>
          </DelayedLoading>
        </div>
      )}
    </div>
  )
}
