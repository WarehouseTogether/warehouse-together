import React, { useState } from 'react'

export type CardSize = { width: number; height: number }
export const spans: Record<number, string> = {
  3: 'lg:col-span-3',
  4: 'lg:col-span-4',
  6: 'lg:col-span-6',
  8: 'lg:col-span-8',
  9: 'lg:col-span-9',
  12: 'lg:col-span-12',
}

const widths = Object.keys(spans).map(Number)
const clampHeight = (height: number) => Math.min(3, Math.max(1, height))

type Props = {
  label: string
  size: CardSize
  disabled: boolean
  preview: (size: CardSize | null) => void
  commit: (size: CardSize) => void
}

export default function DashboardResize({ label, size, disabled, preview, commit }: Props) {
  const [drag, setDrag] = useState<{
    x: number
    y: number
    column: number
    row: number
    start: CardSize
  } | null>(null)

  function start(e: React.PointerEvent<HTMLButtonElement>) {
    if (!e.isPrimary || e.button !== 0) return
    const button = e.currentTarget
    const grid = button.parentElement!.parentElement!
    const style = getComputedStyle(grid)
    // Stacked cards on small screens keep their configured desktop width.
    const columns = style.gridTemplateColumns.split(' ').length
    const column = columns === 12 ? (grid.clientWidth + parseFloat(style.columnGap)) / 12 : Infinity
    const row = parseFloat(style.gridAutoRows) + parseFloat(style.rowGap)
    button.setPointerCapture(e.pointerId)
    setDrag({ x: e.clientX, y: e.clientY, start: size, column, row })
  }

  function measure(e: React.PointerEvent, origin: NonNullable<typeof drag>) {
    const width = origin.start.width + (e.clientX - origin.x) / origin.column
    return {
      width: widths.reduce((a, b) => (Math.abs(b - width) < Math.abs(a - width) ? b : a)),
      height: clampHeight(origin.start.height + Math.round((e.clientY - origin.y) / origin.row)),
    }
  }

  function cancel() {
    setDrag(null)
    preview(null)
  }

  function keyDown(e: React.KeyboardEvent) {
    if (drag && e.key === 'Escape') {
      e.preventDefault()
      cancel()
      return
    }
    if (drag || !['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(e.key)) return
    e.preventDefault()
    const step = e.key === 'ArrowUp' || e.key === 'ArrowLeft' ? -1 : 1
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      const width = widths[widths.indexOf(size.width) + step]
      if (width) commit({ ...size, width })
    } else {
      commit({ ...size, height: clampHeight(size.height + step) })
    }
  }

  const dimensions = size.width + '/12 · ' + size.height + (size.height === 1 ? ' row' : ' rows')
  return (
    <button
      type="button"
      disabled={disabled}
      aria-label={'Resize ' + label}
      aria-description={dimensions + '. Drag or use arrow keys to resize.'}
      title={'Resize ' + label + ' · ' + dimensions + ' · Drag or use arrow keys'}
      className="absolute bottom-0 right-0 flex h-7 w-7 cursor-nwse-resize touch-none select-none items-end justify-end rounded-lg p-1.5 text-slate-400 hover:text-slate-800 focus-visible:ring-2 focus-visible:ring-slate-500"
      onPointerDown={start}
      onPointerMove={e => {
        if (drag && e.isPrimary) preview(measure(e, drag))
      }}
      onPointerUp={e => {
        if (!drag || !e.isPrimary) return
        const next = measure(e, drag)
        cancel()
        commit(next)
      }}
      onLostPointerCapture={cancel}
      onPointerCancel={cancel}
      onKeyDown={keyDown}
    >
      <svg
        aria-hidden="true"
        width="14"
        height="14"
        viewBox="0 0 16 16"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      >
        <path d="M3 13 13 3M9 13 13 9" />
      </svg>
      {drag && (
        <span className="pointer-events-none absolute bottom-7 right-2 whitespace-nowrap rounded-md bg-slate-800 px-2 py-1 text-xs text-white">
          {dimensions}
        </span>
      )}
    </button>
  )
}
