import React, { useMemo, useState } from 'react'
import { AlertCircle, CheckCircle2, Home, KeyRound, Loader2 } from 'lucide-react'
import type { CurrentUser, DynamicMenuFolder, MenuItem, MenuResponse } from '../lib/api'
import { setOwnDefaultPage } from '../lib/api'
import { currentRoute, parseDefaultPage, resolveDefaultPage } from '../lib/router'

type HomepageOption = { value: string; label: string }
type HomepageGroup = { label: string; options: HomepageOption[] }

const DASHBOARD_VALUE = ''

/** Stored values use the /ui#... form so the server-side /login_redirect can follow them too. */
const toStoredValue = (url: string): string | null => {
  const route = currentRoute(parseDefaultPage(url))
  if (!route) return null
  if (route.type === 'dynamic') return `/ui#/pages/${encodeURIComponent(route.pageName)}`
  const query = route.params.toString()
  return `/ui#${route.route}${query ? `?${query}` : ''}`
}

const collectDynamicGroups = (folders: DynamicMenuFolder[], prefix: string, groups: HomepageGroup[]) => {
  folders.forEach(folder => {
    const label = prefix ? `${prefix} › ${folder.name}` : folder.name
    const options = [...folder.pages]
      .sort((a, b) => a.weight - b.weight)
      .map(page => ({ value: `/ui#/pages/${encodeURIComponent(page.name)}`, label: page.alias || page.name }))
    if (options.length) groups.push({ label, options })
    collectDynamicGroups(folder.children || [], label, groups)
  })
}

const collectStaticOptions = (items: MenuItem[], options: HomepageOption[]) => {
  items.forEach(item => {
    if (item.children?.length) {
      collectStaticOptions(item.children, options)
      return
    }
    const value = item.url ? toStoredValue(item.url) : null
    if (value) options.push({ value, label: item.name })
  })
}

const buildHomepageGroups = (menu: MenuResponse | null): HomepageGroup[] => {
  if (!menu) return []
  const groups: HomepageGroup[] = []
  const staticOptions: HomepageOption[] = []
  collectStaticOptions(menu.static_menu, staticOptions)
  if (staticOptions.length) groups.push({ label: 'Admin', options: staticOptions })
  collectDynamicGroups(menu.dynamic_menu_tree?.length ? menu.dynamic_menu_tree : menu.dynamic_menu, '', groups)
  return groups
}

type UserSettingsPageProps = {
  user: CurrentUser
  menu: MenuResponse | null
  menuLoaded: boolean
  onUserUpdated: (user: CurrentUser) => void
  onChangePassword: () => void
}

export default function UserSettingsPage({
  user,
  menu,
  menuLoaded,
  onUserUpdated,
  onChangePassword,
}: UserSettingsPageProps) {
  const groups = useMemo(() => buildHomepageGroups(menu), [menu])

  // Normalise the saved value so it matches an option, and flag one the user can no longer open.
  const savedValue = user.default_page ? (toStoredValue(user.default_page) ?? user.default_page) : DASHBOARD_VALUE
  const savedIsAccessible = !user.default_page || (menu ? Boolean(resolveDefaultPage(user.default_page, menu)) : true)
  const savedInOptions = groups.some(g => g.options.some(o => o.value === savedValue))

  const [selected, setSelected] = useState<string>(savedValue)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [savedMessage, setSavedMessage] = useState<string | null>(null)

  const dirty = selected !== savedValue

  const save = async () => {
    try {
      setSaving(true)
      setError(null)
      setSavedMessage(null)
      const result = await setOwnDefaultPage(selected || null)
      onUserUpdated({ ...user, default_page: result.default_page })
      setSavedMessage('Homepage saved.')
    } catch (saveError: any) {
      setError(saveError?.message || 'Failed to save homepage')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="mx-auto max-w-2xl space-y-4">
      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex items-start gap-3">
          <div className="grid h-9 w-9 flex-shrink-0 place-items-center rounded-lg bg-indigo-50 text-indigo-600">
            <Home className="h-5 w-5" />
          </div>
          <div className="min-w-0 flex-1">
            <h2 className="text-base font-semibold text-slate-800">Homepage</h2>
            <p className="mt-0.5 text-sm text-slate-500">
              The page you land on after signing in, and when you click the logo.
            </p>
          </div>
        </div>

        <div className="mt-4 space-y-3">
          <label htmlFor="user-homepage" className="block text-sm font-medium text-slate-700">
            Open this page
          </label>
          {!menuLoaded ? (
            <div className="flex items-center gap-2 text-sm text-slate-500">
              <Loader2 className="h-4 w-4 animate-spin" /> Loading pages…
            </div>
          ) : (
            <select
              id="user-homepage"
              value={selected}
              onChange={e => {
                setSelected(e.target.value)
                setSavedMessage(null)
              }}
              className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/30"
            >
              <option value={DASHBOARD_VALUE}>Operations dashboard (default)</option>
              {savedValue && !savedInOptions ? (
                <option value={savedValue}>Current setting: {user.default_page}</option>
              ) : null}
              {groups.map(group => (
                <optgroup key={group.label} label={group.label}>
                  {group.options.map(option => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </optgroup>
              ))}
            </select>
          )}

          {!savedIsAccessible ? (
            <div className="flex items-start gap-2 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800">
              <AlertCircle className="mt-0.5 h-4 w-4 flex-shrink-0" />
              <span>
                Your current homepage isn't available to you any more, so the dashboard opens instead. Pick a new one
                below.
              </span>
            </div>
          ) : null}
          {error ? (
            <div className="flex items-start gap-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700">
              <AlertCircle className="mt-0.5 h-4 w-4 flex-shrink-0" />
              <span>{error}</span>
            </div>
          ) : null}

          <div className="flex items-center justify-end gap-3">
            {savedMessage ? (
              <span className="flex items-center gap-1.5 text-sm text-emerald-700">
                <CheckCircle2 className="h-4 w-4" /> {savedMessage}
              </span>
            ) : null}
            <button
              type="button"
              onClick={save}
              disabled={!dirty || saving || !menuLoaded}
              className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
              Save homepage
            </button>
          </div>
        </div>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex items-center gap-3">
          <div className="grid h-9 w-9 flex-shrink-0 place-items-center rounded-lg bg-slate-100 text-slate-600">
            <KeyRound className="h-5 w-5" />
          </div>
          <div className="min-w-0 flex-1">
            <h2 className="text-base font-semibold text-slate-800">Password</h2>
            <p className="mt-0.5 text-sm text-slate-500">Change the password you sign in with.</p>
          </div>
          <button
            type="button"
            onClick={onChangePassword}
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm text-slate-700 hover:bg-slate-50"
          >
            Change password
          </button>
        </div>
      </section>
    </div>
  )
}
