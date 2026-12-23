import React, { useMemo } from 'react'
import { ArrowRight, Boxes, Layers3, ShieldCheck } from 'lucide-react'

import type { CurrentUser, DynamicMenuFolder, MenuItem, MenuResponse } from '../lib/api'
import { parseDefaultPage, type Route } from '../lib/router'
import GettingStarted from '../components/GettingStarted'

export type LaunchpadLink = {
  key: string
  label: string
  destination: Route
}

export type LaunchpadSection = {
  key: string
  label: string
  icon?: string
  links: LaunchpadLink[]
}

const collectDynamicLinks = (folder: DynamicMenuFolder, links: LaunchpadLink[]) => {
  folder.pages.forEach(page => {
    links.push({
      key: `page:${page.name}`,
      label: page.alias || page.name,
      destination: { type: 'dynamic', pageName: page.name, params: new URLSearchParams() },
    })
  })
  ;(folder.children || []).forEach(child => collectDynamicLinks(child, links))
}

const collectStaticLinks = (item: MenuItem, links: LaunchpadLink[]) => {
  if (item.children?.length) {
    item.children.forEach(child => collectStaticLinks(child, links))
    return
  }

  const destination = parseDefaultPage(item.url)
  if (!destination) return
  links.push({ key: `static:${item.id}`, label: item.name, destination })
}

/**
 * Build launchpad choices only from the already role-filtered menu response.
 * Dynamic operations are intentionally shown before administrative utilities.
 */
export const buildLaunchpadSections = (menu: MenuResponse): LaunchpadSection[] => {
  const dynamicFolders = menu.dynamic_menu_tree?.length ? menu.dynamic_menu_tree : menu.dynamic_menu
  const dynamicSections = dynamicFolders.flatMap(folder => {
    const links: LaunchpadLink[] = []
    collectDynamicLinks(folder, links)
    return links.length ? [{ key: `folder:${folder.id}`, label: folder.name, icon: folder.icon, links }] : []
  })

  const staticSections = menu.static_menu.flatMap(item => {
    const links: LaunchpadLink[] = []
    collectStaticLinks(item, links)
    return links.length ? [{ key: `static-group:${item.id}`, label: item.name, icon: item.icon, links }] : []
  })

  return [...dynamicSections, ...staticSections]
}

type OperationsLaunchpadProps = {
  menu: MenuResponse | null
  menuLoaded: boolean
  user: CurrentUser
  onNavigate: (route: Route) => void
}

export default function OperationsLaunchpad({ menu, menuLoaded, user, onNavigate }: OperationsLaunchpadProps) {
  const sections = useMemo(() => (menu ? buildLaunchpadSections(menu) : []), [menu])
  const pageNames = useMemo(
    () =>
      new Set(
        sections.flatMap(section =>
          section.links.flatMap(({ destination }) => (destination.type === 'dynamic' ? [destination.pageName] : []))
        )
      ),
    [sections]
  )
  const visibleSections = sections.slice(0, 6)
  const displayName = user.username?.trim() || user.email?.split('@')[0] || 'there'

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="bg-gradient-to-br from-slate-900 via-slate-800 to-indigo-900 px-6 py-7 text-white sm:px-8">
          <h2 className="break-words text-2xl font-semibold tracking-tight">Welcome, {displayName}</h2>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-300">
            Choose where to start below, or search for any page by name.
          </p>
        </div>
      </section>

      {menuLoaded && user.roles.includes('admin') && <GettingStarted pages={pageNames} onNavigate={onNavigate} />}

      {!menuLoaded ? (
        <section aria-label="Loading work areas" className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {[0, 1, 2].map(item => (
            <div key={item} className="h-44 animate-pulse rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
              <div className="h-9 w-9 rounded-xl bg-slate-100" />
              <div className="mt-4 h-4 w-32 rounded bg-slate-100" />
              <div className="mt-4 h-3 w-full rounded bg-slate-100" />
              <div className="mt-2 h-3 w-3/4 rounded bg-slate-100" />
            </div>
          ))}
        </section>
      ) : visibleSections.length > 0 ? (
        <section>
          <div className="mb-3 flex items-end justify-between gap-4">
            <div>
              <h2 className="text-base font-semibold text-slate-900">Start work</h2>
            </div>
            {sections.length > visibleSections.length && (
              <p className="hidden text-xs text-slate-400 sm:block">There are more in the menu.</p>
            )}
          </div>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {visibleSections.map(section => {
              const SectionIcon = section.key.startsWith('static-group:') ? ShieldCheck : Boxes
              return (
                <article
                  key={section.key}
                  className="flex min-h-48 flex-col rounded-2xl border border-slate-200 bg-white p-5 shadow-sm transition-shadow hover:shadow-md"
                >
                  <div className="flex items-center gap-3">
                    <span className="grid h-9 w-9 place-items-center rounded-xl bg-indigo-50 text-indigo-600">
                      <SectionIcon className="h-4 w-4" />
                    </span>
                    <h3 className="min-w-0 truncate font-semibold text-slate-800">{section.label}</h3>
                  </div>
                  <div className="mt-4 space-y-1">
                    {section.links.slice(0, 4).map(link => (
                      <button
                        key={link.key}
                        type="button"
                        onClick={() => onNavigate(link.destination)}
                        className="group flex w-full items-center gap-2 rounded-xl px-3 py-2 text-left text-sm text-slate-600 transition-colors hover:bg-indigo-50 hover:text-indigo-700"
                      >
                        <span className="min-w-0 flex-1 truncate">{link.label}</span>
                        <ArrowRight className="h-4 w-4 shrink-0 text-slate-300 transition-transform group-hover:translate-x-0.5 group-hover:text-indigo-500" />
                      </button>
                    ))}
                  </div>
                </article>
              )
            })}
          </div>
        </section>
      ) : (
        <section className="rounded-2xl border border-slate-200 bg-white px-6 py-10 text-center shadow-sm">
          <span className="mx-auto grid h-11 w-11 place-items-center rounded-2xl bg-slate-100 text-slate-500">
            <Layers3 className="h-5 w-5" />
          </span>
          <h2 className="mt-4 font-semibold text-slate-800">Your account has no pages yet</h2>
          <p className="mx-auto mt-2 max-w-md text-sm leading-6 text-slate-500">
            Ask an administrator to add you to a permission group, then sign in again.
          </p>
        </section>
      )}
    </div>
  )
}
