import React from 'react'
import { ArrowUpRight, X } from 'lucide-react'
import type { CurrentUser } from '../lib/api'
import { CONTACT_URL, GUIDE_URL } from '../lib/demoLinks'

/** Web/demo.py gives each visitor to the public demo an address ending like this. */
export const isDemoVisitor = (user: CurrentUser | null) => !!user?.email?.endsWith('@visitor.invalid')

const storageKey = (user: CurrentUser) => `demo-guide-closed:${user.id}`

export const wasDemoGuideClosed = (user: CurrentUser) => {
  try {
    return sessionStorage.getItem(storageKey(user)) === '1'
  } catch {
    return false
  }
}

export const rememberDemoGuideClosed = (user: CurrentUser) => {
  try {
    sessionStorage.setItem(storageKey(user), '1')
  } catch {
    // Without storage it opens again after a reload.
  }
}

type DemoGuideProps = {
  onStartTour: () => void
  onClose: () => void
}

/** Tells a first-time visitor to the public demo where to begin. */
export default function DemoGuide({ onStartTour, onClose }: DemoGuideProps) {
  const emailLink = `mailto:?subject=${encodeURIComponent('Warehouse Together demo')}&body=${encodeURIComponent(
    `Open this on a computer: ${window.location.origin}`
  )}`
  return (
    <aside
      aria-labelledby="demo-guide-title"
      className="fixed inset-x-3 bottom-3 z-30 rounded-2xl border border-slate-200 bg-white p-5 text-sm text-slate-600 shadow-xl sm:left-auto sm:right-4 sm:w-80"
    >
      <div className="flex items-start justify-between gap-3">
        <h2 id="demo-guide-title" className="text-base font-semibold text-slate-900">
          New here? Start with this
        </h2>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close guide"
          className="-mr-2 -mt-2 grid h-9 w-9 shrink-0 place-items-center rounded-xl text-slate-500 hover:bg-slate-100"
        >
          <X className="h-4 w-4" />
        </button>
      </div>
      <p className="mt-1 lg:hidden">
        The demo works best on a computer.{' '}
        <a href={emailLink} className="font-medium text-indigo-600 hover:text-indigo-800">
          Email myself the link
        </a>
      </p>
      <p className="mt-1">
        Receive a delivery, put it away and follow an order. Try anything you like: the warehouse is reset each night.
      </p>
      <button
        type="button"
        onClick={onStartTour}
        className="mt-4 hidden w-full rounded-xl bg-indigo-600 px-4 py-2.5 font-medium text-white hover:bg-indigo-700 lg:block"
      >
        Show me, click by click
      </button>
      <a
        href={GUIDE_URL}
        target="_blank"
        rel="noopener noreferrer"
        className="mt-2 flex items-center justify-center gap-1 rounded-xl border border-slate-200 px-4 py-2.5 font-medium text-slate-700 hover:bg-slate-50"
      >
        Read the getting started guide <ArrowUpRight className="h-4 w-4" />
      </a>
      <p className="mt-4 border-t border-slate-100 pt-3">
        Could this run your warehouse?{' '}
        <a
          href={CONTACT_URL}
          target="_blank"
          rel="noopener noreferrer"
          className="font-medium text-indigo-600 hover:text-indigo-800"
        >
          Talk to us
        </a>
      </p>
    </aside>
  )
}
