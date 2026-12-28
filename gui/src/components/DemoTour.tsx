import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { ArrowDown, ArrowLeft, ArrowRight, ArrowUp, X } from 'lucide-react'
import { TOUR_STEPS, type TourHint, type TourNotes } from '../lib/demoTour'
import { http } from '../lib/http'
import { CONTACT_URL, GUIDE_URL } from '../lib/demoLinks'

// Shared by every visitor, so it is only used if the visitor's own order could not be made.
const SHARED_ORDER = 'PO-10490'
const CHECK_EVERY_MS = 200
const CARD_WIDTH = 320
const GAP = 16

type Box = { left: number; top: number; width: number; height: number }

const boxOf = (element: Element): Box => {
  const { left, top, width, height } = element.getBoundingClientRect()
  return { left, top, width, height }
}
const HANDSET = '[aria-label="Handset terminal"]'

/** The part of the target that can be seen: wide tables run on past the edge of the page. */
function visibleBox(target: HTMLElement): Box | null {
  // The frame around a handset input is drawn by its parent.
  const framed = target instanceof HTMLInputElement && target.closest(HANDSET)
  const box = boxOf(framed ? (target.parentElement ?? target) : target)
  const canvas = target.closest('[data-page-canvas]')
  const edge = canvas ? boxOf(canvas) : { left: 0, top: 0, width: window.innerWidth, height: window.innerHeight }
  const left = Math.max(box.left, edge.left + GAP / 2)
  const top = Math.max(box.top, edge.top)
  const width = Math.min(box.left + box.width, edge.left + edge.width - GAP) - left
  const height = Math.min(box.top + box.height, edge.top + edge.height - GAP / 2) - top
  return width > 0 && height > 0 ? { left, top, width, height } : null
}
const sameBox = (a: Box | null, b: Box | null) =>
  a === b || (!!a && !!b && a.left === b.left && a.top === b.top && a.width === b.width && a.height === b.height)

const overlap = (a: Box, b: Box) =>
  Math.max(0, Math.min(a.left + a.width, b.left + b.width) - Math.max(a.left, b.left)) *
  Math.max(0, Math.min(a.top + a.height, b.top + b.height) - Math.max(a.top, b.top))

/** Beside the target, on whichever side has room, without covering the window it is in. */
function cardPosition(target: Box | null, avoid: Box | null, cardHeight: number) {
  const width = window.innerWidth
  const height = window.innerHeight
  const clampTop = (top: number) => Math.max(GAP, Math.min(top, height - cardHeight - GAP))
  const clampLeft = (left: number) => Math.max(GAP, Math.min(left, width - CARD_WIDTH - GAP))
  const corner = { left: width - CARD_WIDTH - GAP, top: height - cardHeight - GAP }
  if (!target) return corner
  const box = avoid ?? target
  const right = box.left + box.width + GAP
  if (right + CARD_WIDTH + GAP <= width) return { left: right, top: clampTop(target.top) }
  const left = box.left - CARD_WIDTH - GAP
  if (left >= GAP) return { left, top: clampTop(target.top) }
  // No room beside the window: the corner hides less of it than a card under the target would.
  if (avoid && overlap(target, { ...corner, width: CARD_WIDTH, height: cardHeight }) === 0) return corner
  const below = target.top + target.height + GAP
  if (below + cardHeight + GAP <= height) return { left: clampLeft(target.left), top: below }
  return { left: clampLeft(target.left), top: clampTop(target.top - cardHeight - GAP) }
}

/** What the arrow should leave uncovered, because the visitor needs to see it to follow the step. */
const SURROUNDINGS = `${HANDSET}, [role="dialog"], [role="menu"], tr, nav, aside`

type ArrowSide = 'below' | 'right' | 'left' | 'above'
const ARROW_ACROSS = { width: 136, height: 40 }
const ARROW_UPRIGHT = { width: 92, height: 72 }

/** The side of the target where the arrow hides least. It never covers the card if there is another choice. */
function placeArrow(target: Box, surroundings: Box | null, card: Box): Box & { side: ArrowSide } {
  const middle = target.left + target.width / 2 - ARROW_UPRIGHT.width / 2
  const centre = target.top + target.height / 2 - ARROW_ACROSS.height / 2
  const sides: (Box & { side: ArrowSide })[] = [
    { side: 'below', left: middle, top: target.top + target.height + GAP / 2, ...ARROW_UPRIGHT },
    { side: 'right', left: target.left + target.width + GAP / 2, top: centre, ...ARROW_ACROSS },
    { side: 'left', left: target.left - ARROW_ACROSS.width - GAP / 2, top: centre, ...ARROW_ACROSS },
    { side: 'above', left: middle, top: target.top - ARROW_UPRIGHT.height - GAP / 2, ...ARROW_UPRIGHT },
  ]
  const screen = { left: 0, top: 0, width: window.innerWidth, height: window.innerHeight }
  const covered = (arrow: Box, box: Box) => overlap(arrow, box) / (arrow.width * arrow.height)
  const cost = (arrow: Box) => {
    const hidden = surroundings ? covered(arrow, surroundings) : 0
    // Crossing the edge of a row or a window hides nothing, so it is no reason to choose another side.
    return (1 - covered(arrow, screen)) * 100 + covered(arrow, card) * 10 + (hidden > 0.25 ? hidden : 0)
  }
  return sides.reduce((best, side) => (cost(side) < cost(best) ? side : best))
}

/** Points at the next click without dimming the page, so the visitor can see where they are. */
function TourArrow({ side, label, ...box }: Box & { side: ArrowSide; label: string }) {
  const Icon = { below: ArrowUp, right: ArrowLeft, left: ArrowRight, above: ArrowDown }[side]
  const layout = { below: 'flex-col', right: 'flex-row', left: 'flex-row-reverse', above: 'flex-col-reverse' }[side]
  const upright = side === 'below' || side === 'above'
  return (
    <div
      aria-hidden="true"
      data-tour-arrow={side}
      className="pointer-events-none fixed z-[60] motion-safe:transition-all motion-safe:duration-200"
      style={box}
    >
      <div
        className={`flex h-full items-center gap-1 ${layout} ${
          upright ? 'motion-safe:animate-tour-nudge-y' : 'motion-safe:animate-tour-nudge-x'
        }`}
      >
        <Icon className="h-9 w-9 shrink-0 text-indigo-600 drop-shadow-[0_0_2px_white]" strokeWidth={3.5} />
        <span className="whitespace-nowrap rounded-full bg-indigo-600 px-3 py-1.5 text-sm font-semibold leading-none text-white shadow-lg ring-2 ring-white">
          {label}
        </span>
      </div>
    </div>
  )
}

/** React only notices a value set through the element's own setter. */
function fillInput(input: HTMLInputElement, value: string) {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')?.set?.call(input, value)
  input.dispatchEvent(new Event('input', { bubbles: true }))
  input.focus()
}

/** A click-by-click tour of the public demo. The visitor does each step on the real screens. */
export default function DemoTour({ onClose }: { onClose: () => void }) {
  const [index, setIndex] = useState(0)
  const [hint, setHint] = useState<TourHint | null>(null)
  const [box, setBox] = useState<Box | null>(null)
  const [avoid, setAvoid] = useState<Box | null>(null)
  const [surroundings, setSurroundings] = useState<Box | null>(null)
  const [cardHeight, setCardHeight] = useState(0)
  const notes = useRef<TourNotes>({})
  const card = useRef<HTMLElement>(null)
  const step = TOUR_STEPS[index]

  useEffect(() => {
    const keepOrder = (order: string) => {
      notes.current = { ...notes.current, order }
    }
    http.post<{ purchase_order: string }>('/demo/delivery').then(
      delivery => keepOrder(delivery.purchase_order),
      () => keepOrder(SHARED_ORDER)
    )
  }, [])

  useEffect(() => {
    if (!step) return
    let scrolledTo: Element | null = null
    const check = () => {
      const next = step.next(notes.current)
      if (next === 'done') {
        setIndex(current => (TOUR_STEPS[current] === step ? current + 1 : current))
        return
      }
      if (next.notes) notes.current = { ...notes.current, ...next.notes }
      const { target } = next
      if (target && target !== scrolledTo) {
        scrolledTo = target
        if (!next.read) target.scrollIntoView?.({ block: 'nearest' })
      }
      const visible = target ? visibleBox(target) : null
      const container = target?.closest(`${HANDSET}, [role="dialog"], [role="menu"]`)
      const around = container ? boxOf(container) : null
      const nearby = target?.closest(SURROUNDINGS)
      const beside = nearby ? boxOf(nearby) : null
      // Checked several times a second, so render only when something moved or changed.
      setHint(old =>
        old?.text === next.text && old.target === target && old.value === next.value && old.read === next.read
          ? old
          : next
      )
      setBox(old => (sameBox(old, visible) ? old : visible))
      setAvoid(old => (sameBox(old, around) ? old : around))
      setSurroundings(old => (sameBox(old, beside) ? old : beside))
    }
    check()
    const timer = window.setInterval(check, CHECK_EVERY_MS)
    return () => window.clearInterval(timer)
  }, [step])

  useLayoutEffect(() => {
    setCardHeight(card.current?.offsetHeight ?? 0)
  }, [index, hint])

  const cardClass = 'fixed z-[61] rounded-2xl bg-white p-5 text-sm text-slate-600 shadow-2xl ring-1 ring-slate-200'
  const closeButton = (
    <button
      type="button"
      onClick={onClose}
      aria-label="End the tour"
      className="-mr-2 -mt-2 grid h-9 w-9 shrink-0 place-items-center rounded-xl text-slate-500 hover:bg-slate-100"
    >
      <X className="h-4 w-4" />
    </button>
  )

  if (!step) {
    return (
      <section
        aria-labelledby="demo-tour-title"
        className={`${cardClass} bottom-4 right-4`}
        style={{ width: CARD_WIDTH }}
      >
        <div className="flex items-start justify-between gap-3">
          <h2 id="demo-tour-title" className="text-base font-semibold text-slate-900">
            That's the tour
          </h2>
          {closeButton}
        </div>
        <p className="mt-1">
          You have received a delivery and put it away. Look around as long as you like. When you are ready, we can help
          you set this up for your own warehouse.
        </p>
        <a
          href={CONTACT_URL}
          target="_blank"
          rel="noopener noreferrer"
          className="mt-4 block rounded-xl bg-indigo-600 px-4 py-2.5 text-center font-medium text-white hover:bg-indigo-700"
        >
          Talk about your warehouse
        </a>
        <a
          href={GUIDE_URL}
          target="_blank"
          rel="noopener noreferrer"
          className="mt-2 block rounded-xl border border-slate-200 px-4 py-2.5 text-center font-medium text-slate-700 hover:bg-slate-50"
        >
          Open the getting started guide
        </a>
      </section>
    )
  }

  const highlight = box && {
    left: box.left - 6,
    top: box.top - 6,
    width: box.width + 12,
    height: box.height + 12,
  }
  const { target, value, read } = hint ?? {}
  const cardSize = { width: CARD_WIDTH, height: cardHeight }
  const corner = cardPosition(null, null, cardHeight)
  // There is no room beside a whole table or worksheet, so the card goes in the corner. It also goes there for a
  // click on the page itself, where it would hide what the visitor is working on.
  const useCorner =
    !!box &&
    (read ? box.width > window.innerWidth / 2 : !avoid && !value && overlap(box, { ...corner, ...cardSize }) === 0)
  // Leave room for the arrow between something to type into and the card.
  const typing = box && value && !avoid ? { ...box, width: box.width + ARROW_ACROSS.width + GAP } : box
  const position = useCorner ? corner : cardPosition(typing, avoid, cardHeight)
  const arrow = box && !read ? placeArrow(box, surroundings, { ...position, ...cardSize }) : null
  return (
    <>
      {highlight && (
        // Something to read is shown on its own: the shadow dims the rest. For something to do, the page stays
        // bright and an arrow points at it. Clicks pass through both, so nobody is ever stuck.
        <div
          aria-hidden="true"
          data-tour-highlight={read ? 'spotlight' : 'outline'}
          className={`pointer-events-none fixed z-[60] rounded-xl ring-4 ring-indigo-500 motion-safe:transition-all motion-safe:duration-200 ${
            read ? 'shadow-[0_0_0_200vmax_rgba(15,23,42,0.55)]' : ''
          }`}
          style={highlight}
        />
      )}
      {arrow && <TourArrow {...arrow} label={value ? 'Type here' : 'Click here'} />}
      <section
        ref={card}
        aria-labelledby="demo-tour-title"
        className={cardClass}
        style={{ ...position, width: CARD_WIDTH }}
        // A filter closes when it notices a press outside it, which would undo "Fill it in".
        onMouseDown={event => event.stopPropagation()}
        onTouchStart={event => event.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-xs font-medium text-slate-500">
              Step {index + 1} of {TOUR_STEPS.length}
            </p>
            <h2 id="demo-tour-title" className="text-base font-semibold text-slate-900">
              {step.title}
            </h2>
          </div>
          {closeButton}
        </div>
        <p className="mt-1" aria-live="polite">
          {hint?.text}
          {value && <strong className="mt-2 block font-mono text-base text-slate-900">{value}</strong>}
        </p>
        <div className="mt-4 flex items-center justify-between gap-3">
          {read ? (
            <button
              type="button"
              onClick={() => setIndex(index + 1)}
              className="rounded-xl bg-indigo-600 px-4 py-2 font-medium text-white hover:bg-indigo-700"
            >
              Next
            </button>
          ) : (
            <button
              type="button"
              onClick={() => setIndex(index + 1)}
              className="font-medium text-slate-500 hover:text-slate-800"
            >
              Skip this step
            </button>
          )}
          {value && target instanceof HTMLInputElement && (
            <button
              type="button"
              onClick={() => fillInput(target, value)}
              className="rounded-xl bg-indigo-600 px-4 py-2 font-medium text-white hover:bg-indigo-700"
            >
              Fill it in
            </button>
          )}
        </div>
      </section>
    </>
  )
}
