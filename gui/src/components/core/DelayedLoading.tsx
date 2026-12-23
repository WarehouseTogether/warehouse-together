import React, { useEffect, useState } from 'react'
import { usePageLoading } from './PageLoadingContext'

export const LOADING_FEEDBACK_DELAY_MS = 1000

/** Delay feedback, never the request, its result, or disabled control states. */
export function DelayedLoading({
  active = true,
  children,
  fallback = null,
  blocksPage = true,
  delayMs = LOADING_FEEDBACK_DELAY_MS,
}: {
  active?: boolean
  children: React.ReactNode
  fallback?: React.ReactNode
  blocksPage?: boolean
  delayMs?: number
}) {
  const [visible, setVisible] = useState(false)
  usePageLoading(active && blocksPage)

  useEffect(() => {
    setVisible(false)
    if (!active) return
    const timer = window.setTimeout(() => setVisible(true), delayMs)
    return () => window.clearTimeout(timer)
  }, [active, delayMs])

  return <>{active && visible ? children : fallback}</>
}
