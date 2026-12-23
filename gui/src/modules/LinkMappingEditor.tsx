import React from 'react'
import { Loader2 } from 'lucide-react'
import type { FolderSummary } from '../lib/api'

export type LinkParamMapping = { type: string; value: string }
/** A page name, an app route such as "#/admin/pages", or a value source. */
export type LinkPageValue = string | { type: string; value: string }
export type LinkConfigValue = {
  link_page?: LinkPageValue
  parameters?: Record<string, LinkParamMapping>
  open_mode?: 'direct' | 'modal' | 'side'
}

type MappingOption = { type: string; label: string; options?: string[]; inputPlaceholder?: string }

type LinkMappingEditorProps = {
  value: LinkConfigValue
  onChange: (next: LinkConfigValue | string) => void
  pages: string[]
  folders?: FolderSummary[]
  loading: boolean
  onLoadParams: (targetPage: string) => void
  mappingOptions: MappingOption[]
  showOpenMode?: boolean
}

export default function LinkMappingEditor({
  value,
  onChange,
  pages,
  folders,
  loading,
  onLoadParams,
  mappingOptions,
  showOpenMode = true,
}: LinkMappingEditorProps) {
  const link = value || {}
  const parameters: Record<string, LinkParamMapping> = link.parameters || {}

  const rawPage = link.link_page
  const targetMode: 'page' | 'route' | 'value' =
    rawPage && typeof rawPage === 'object'
      ? 'value'
      : typeof rawPage === 'string' && rawPage.startsWith('#')
        ? 'route'
        : 'page'
  const pageName = typeof rawPage === 'string' && targetMode === 'page' ? rawPage : ''
  // Where a target page can come from: the same sources as parameters, minus fixed values.
  const pageSourceOptions = mappingOptions.filter(o => o.type !== 'literal' && o.type !== 'default')
  const setPage = (page: LinkPageValue) => onChange({ ...link, link_page: page, parameters: { ...parameters } })

  const getOptionsForType = (type: string): string[] | undefined => {
    return mappingOptions.find(o => o.type === type)?.options
  }

  const getPlaceholderForType = (type: string): string | undefined => {
    return mappingOptions.find(o => o.type === type)?.inputPlaceholder
  }

  return (
    <div className="border rounded-xl p-3 bg-white">
      <div className="grid grid-cols-1 md:grid-cols-3 gap-2 items-center">
        <div className="md:col-span-3">
          <label htmlFor="link_target_mode" className="block text-[11px] text-slate-500 mb-1">
            Target
          </label>
          <select
            id="link_target_mode"
            className="border rounded px-2 py-1 text-sm"
            value={targetMode}
            onChange={e => {
              const mode = e.target.value
              if (mode === 'route') setPage('#/')
              else if (mode === 'value') setPage({ type: pageSourceOptions[0]?.type || 'table_column', value: '' })
              else setPage('')
            }}
          >
            <option value="page">A page</option>
            <option value="route">An app route (#/...)</option>
            {pageSourceOptions.length > 0 && <option value="value">Page named by a value</option>}
          </select>
        </div>
        {targetMode === 'route' && (
          <div className="md:col-span-2">
            <label htmlFor="link_target_route" className="block text-[11px] text-slate-500 mb-1">
              App route
            </label>
            <input
              id="link_target_route"
              className="border rounded px-2 py-1 w-full text-sm font-mono"
              value={typeof rawPage === 'string' ? rawPage : ''}
              onChange={e => setPage(e.target.value)}
              placeholder="#/admin/pages?type=label"
            />
          </div>
        )}
        {targetMode === 'value' && typeof rawPage === 'object' && (
          <div className="md:col-span-2 grid grid-cols-2 gap-2">
            <select
              aria-label="Target page source"
              className="border rounded px-2 py-1 text-sm"
              value={rawPage.type}
              onChange={e => setPage({ type: e.target.value, value: '' })}
            >
              {pageSourceOptions.map(opt => (
                <option key={opt.type} value={opt.type}>
                  {opt.label}
                </option>
              ))}
            </select>
            {Array.isArray(getOptionsForType(rawPage.type)) ? (
              <select
                aria-label="Target page value"
                className="border rounded px-2 py-1 text-sm"
                value={rawPage.value}
                onChange={e => setPage({ type: rawPage.type, value: e.target.value })}
              >
                <option value="">-- Select --</option>
                {getOptionsForType(rawPage.type)!.map(k => (
                  <option key={k} value={k}>
                    {k}
                  </option>
                ))}
              </select>
            ) : (
              <input
                aria-label="Target page value"
                className="border rounded px-2 py-1 text-sm"
                value={rawPage.value}
                onChange={e => setPage({ type: rawPage.type, value: e.target.value })}
                placeholder={getPlaceholderForType(rawPage.type) || 'Name'}
              />
            )}
          </div>
        )}
        {targetMode === 'page' && (
          <div className="md:col-span-2">
            <label className="block text-[11px] text-slate-500 mb-1">Target Page</label>
            <select
              className="border rounded px-2 py-1 w-full text-sm"
              value={pageName}
              onChange={e => setPage(e.target.value)}
            >
              <option value="">-- Select a page --</option>
              {Array.isArray(folders) && folders.length > 0
                ? folders.map(f => (
                    <optgroup key={f.id} label={f.name}>
                      {f.pages.map(p => (
                        <option key={p.name} value={p.name}>
                          {p.alias || p.name}
                        </option>
                      ))}
                    </optgroup>
                  ))
                : pages.map(p => (
                    <option key={p} value={p}>
                      {p}
                    </option>
                  ))}
            </select>
          </div>
        )}
        <div className="flex items-center gap-2">
          {loading && <Loader2 className="h-4 w-4 animate-spin text-slate-500" />}
          <button
            className="text-xs border rounded px-2 py-1"
            disabled={!pageName}
            title={pageName ? undefined : 'Parameters load from a chosen page'}
            onClick={() => pageName && onLoadParams(pageName)}
          >
            Load Params
          </button>
          {!!link.link_page && (
            <button
              className="text-xs border rounded px-2 py-1 text-red-600 border-red-200 hover:bg-red-50"
              onClick={() => {
                onChange('')
              }}
              title="Clear link"
            >
              Clear
            </button>
          )}
        </div>
      </div>

      {showOpenMode && (
        <div className="mt-3 grid grid-cols-1 md:grid-cols-3 gap-2 items-center">
          <div className="text-[11px] text-slate-500">Open Mode</div>
          <div className="md:col-span-2">
            <select
              className="border rounded px-2 py-1 text-sm"
              value={link.open_mode || 'direct'}
              onChange={e => {
                const next: LinkConfigValue = { ...link, open_mode: e.target.value as any }
                onChange(next)
              }}
            >
              <option value="direct">Open directly</option>
              <option value="modal">Open in popover</option>
              <option value="side">Open in side panel</option>
            </select>
          </div>
        </div>
      )}

      <div className="mt-3">
        <div className="text-[12px] text-slate-600 mb-1">Parameter mappings</div>
        {Object.keys(parameters).length === 0 && (
          <div className="text-xs text-slate-500">No parameters; choose a target page and load its parameters.</div>
        )}
        {Object.entries(parameters).map(([paramName, mapping]) => {
          const options = getOptionsForType(mapping.type)
          const placeholder = getPlaceholderForType(mapping.type)
          return (
            <div key={paramName} className="grid grid-cols-1 md:grid-cols-3 gap-2 items-center py-1">
              <div className="text-sm text-slate-700">{paramName}</div>
              <select
                className="border rounded px-2 py-1 text-sm"
                value={mapping.type}
                onChange={e => {
                  const nextType = e.target.value
                  const next: LinkConfigValue = {
                    ...link,
                    parameters: { ...parameters, [paramName]: { type: nextType, value: '' } },
                  }
                  onChange(next)
                }}
              >
                {mappingOptions.map(opt => (
                  <option key={opt.type} value={opt.type}>
                    {opt.label}
                  </option>
                ))}
              </select>
              {mapping.type === 'default' ? (
                <div className="text-xs text-slate-500">Uses target page default</div>
              ) : Array.isArray(options) ? (
                <select
                  className="border rounded px-2 py-1 text-sm"
                  value={mapping.value}
                  onChange={e => {
                    const next: LinkConfigValue = {
                      ...link,
                      parameters: { ...parameters, [paramName]: { type: mapping.type, value: e.target.value } },
                    }
                    onChange(next)
                  }}
                >
                  <option value="">-- Select --</option>
                  {options.map(k => (
                    <option key={k} value={k}>
                      {k}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  className="border rounded px-2 py-1 text-sm"
                  placeholder={placeholder || 'Value'}
                  value={mapping.value}
                  onChange={e => {
                    const next: LinkConfigValue = {
                      ...link,
                      parameters: { ...parameters, [paramName]: { type: mapping.type, value: e.target.value } },
                    }
                    onChange(next)
                  }}
                />
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}
