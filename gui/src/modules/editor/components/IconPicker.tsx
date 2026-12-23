import React, { useEffect, useMemo, useState } from 'react'
import { getIconForName, commonIconNames, loadAllLucideIconNames } from '../../../lib/icons'

type IconPickerProps = {
  value?: string
  onChange: (iconName: string) => void
  icons?: string[]
  className?: string
}

export default function IconPicker({ value, onChange, icons = commonIconNames, className }: IconPickerProps) {
  const [query, setQuery] = useState('')
  const [showAll, setShowAll] = useState(false)
  const [page, setPage] = useState(1)
  const [allIcons, setAllIcons] = useState<string[]>(commonIconNames)
  const pageSize = 60

  useEffect(() => {
    if (!showAll || allIcons.length > commonIconNames.length) {
      return
    }

    let cancelled = false

    loadAllLucideIconNames()
      .then(loadedIcons => {
        if (!cancelled) {
          setAllIcons(loadedIcons)
        }
      })
      .catch(() => {
        if (!cancelled) {
          setAllIcons(commonIconNames)
        }
      })

    return () => {
      cancelled = true
    }
  }, [allIcons.length, showAll])

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    const base = showAll ? allIcons : icons
    const list = !q ? base : base.filter(n => n.includes(q))
    return list
  }, [allIcons, query, icons, showAll])

  const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize))
  const currentPage = Math.min(page, totalPages)
  const pageItems = filtered.slice((currentPage - 1) * pageSize, currentPage * pageSize)

  return (
    <div className={className}>
      <div className="mb-2 flex items-center gap-2">
        <input
          type="text"
          value={query}
          onChange={e => setQuery(e.target.value)}
          placeholder="Search icons…"
          className="border rounded px-2 py-1.5 w-full text-sm"
        />
        <div className="shrink-0 text-slate-500 text-xs">{filtered.length}</div>
      </div>
      <div className="mb-2 flex items-center gap-2 text-xs">
        <button
          type="button"
          className={['px-2 py-1 border rounded', showAll ? 'border-slate-200' : 'border-indigo-300 bg-indigo-50'].join(
            ' '
          )}
          onClick={() => {
            setShowAll(false)
            setPage(1)
          }}
        >
          Common
        </button>
        <button
          type="button"
          className={['px-2 py-1 border rounded', showAll ? 'border-indigo-300 bg-indigo-50' : 'border-slate-200'].join(
            ' '
          )}
          onClick={() => {
            setShowAll(true)
            setPage(1)
          }}
        >
          All
        </button>
        <div className="ml-auto text-slate-600">
          Page {currentPage} / {totalPages}
        </div>
      </div>
      <div className="grid grid-cols-6 md:grid-cols-8 lg:grid-cols-10 gap-2">
        {pageItems.map(name => {
          const selected = value && value.toLowerCase() === name
          return (
            <button
              key={name}
              type="button"
              title={name}
              onClick={() => onChange(name)}
              className={[
                'flex flex-col items-center gap-1 border rounded p-2 hover:bg-slate-50',
                selected ? 'border-indigo-300 ring-2 ring-indigo-200 bg-indigo-50' : 'border-slate-200',
              ].join(' ')}
            >
              <span className="text-slate-700 text-xl">{getIconForName(name, 'h-6 w-6')}</span>
              <span className="text-[10px] text-slate-600 truncate w-full text-center">{name}</span>
            </button>
          )
        })}
      </div>
      {totalPages > 1 && (
        <div className="mt-2 flex items-center justify-between text-xs">
          <button
            type="button"
            className="px-2 py-1 border rounded disabled:opacity-50"
            disabled={currentPage <= 1}
            onClick={() => setPage(p => Math.max(1, p - 1))}
          >
            Prev
          </button>
          <div className="text-slate-600">
            {(currentPage - 1) * pageSize + 1} - {Math.min(filtered.length, currentPage * pageSize)} of{' '}
            {filtered.length}
          </div>
          <button
            type="button"
            className="px-2 py-1 border rounded disabled:opacity-50"
            disabled={currentPage >= totalPages}
            onClick={() => setPage(p => Math.min(totalPages, p + 1))}
          >
            Next
          </button>
        </div>
      )}
    </div>
  )
}
