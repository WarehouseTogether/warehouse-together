import React, { useEffect, useState } from 'react'
import { ArrowRight, Check } from 'lucide-react'
import { getGettingStarted, hideGettingStarted, type GettingStartedStep } from '../lib/api'
import type { Route } from '../lib/router'

const STEPS: Record<GettingStartedStep['key'], { title: string; text: string; page: string; importable?: boolean }> = {
  location_types: {
    title: 'Add your location types',
    text: 'For example pallet racking, pick faces and docks.',
    page: 'location_types',
  },
  locations: { title: 'Add your locations', text: 'The places stock is kept.', page: 'locations', importable: true },
  clients: {
    title: 'Add your clients',
    text: 'Who owns the stock. If it is all yours, add your own company.',
    page: 'clients',
  },
  items: { title: 'Add your items', text: 'The products you hold.', page: 'items', importable: true },
  email: { title: 'Set up email', text: 'Lets people reset their own passwords.', page: 'admin_email' },
  users: { title: 'Add your team', text: 'Give each person their own sign-in.', page: 'admin_users' },
}
const IMPORT_PAGE = 'data_import_new'

type GettingStartedProps = {
  /** Names of the pages in this person's menu; steps they cannot open are left out. */
  pages: Set<string>
  onNavigate: (route: Route) => void
}

/** What an administrator still has to set up on a new system. Shows nothing once it is all done. */
export default function GettingStarted({ pages, onNavigate }: GettingStartedProps) {
  const [steps, setSteps] = useState<GettingStartedStep[]>([])

  useEffect(() => {
    let current = true
    getGettingStarted()
      .then(result => current && setSteps(result.steps))
      .catch(() => {}) // the start screen works without it
    return () => {
      current = false
    }
  }, [])

  const shown = steps.filter(step => STEPS[step.key] && pages.has(STEPS[step.key].page))
  const done = shown.filter(step => step.done).length
  if (done === shown.length) return null

  const open = (pageName: string) => onNavigate({ type: 'dynamic', pageName, params: new URLSearchParams() })
  const hide = async () => {
    await hideGettingStarted()
    setSteps([])
  }

  return (
    <section
      aria-labelledby="getting-started"
      className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6"
    >
      <div className="flex items-start justify-between gap-4">
        <div>
          <h2 id="getting-started" className="text-base font-semibold text-slate-900">
            Set up your warehouse
          </h2>
          <p className="mt-1 text-sm text-slate-500">
            {done} of {shown.length} done. Only administrators see this.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void hide().catch(() => {})}
          className="shrink-0 text-sm font-medium text-slate-500 hover:text-slate-800"
        >
          Hide this
        </button>
      </div>
      <ol className="mt-4 divide-y divide-slate-100">
        {shown.map((step, index) => {
          const { title, text, page, importable } = STEPS[step.key]
          return (
            <li key={step.key} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3">
              <span
                className={`grid h-7 w-7 shrink-0 place-items-center rounded-full text-sm font-semibold ${
                  step.done ? 'bg-emerald-100 text-emerald-700' : 'bg-indigo-50 text-indigo-700'
                }`}
              >
                {step.done ? <Check className="h-4 w-4" aria-label="Done" /> : index + 1}
              </span>
              <div className="min-w-[10rem] flex-1">
                <p className={`text-sm font-medium ${step.done ? 'text-slate-500' : 'text-slate-900'}`}>{title}</p>
                {!step.done && <p className="text-sm text-slate-500">{text}</p>}
              </div>
              {!step.done && (
                <div className="flex items-center gap-4 text-sm font-medium text-indigo-600">
                  {importable && pages.has(IMPORT_PAGE) && (
                    <button type="button" onClick={() => open(IMPORT_PAGE)} className="hover:text-indigo-800">
                      Import a file
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => open(page)}
                    aria-label={`Open: ${title}`}
                    className="inline-flex items-center gap-1 hover:text-indigo-800"
                  >
                    Open <ArrowRight className="h-4 w-4" />
                  </button>
                </div>
              )}
            </li>
          )
        })}
      </ol>
    </section>
  )
}
