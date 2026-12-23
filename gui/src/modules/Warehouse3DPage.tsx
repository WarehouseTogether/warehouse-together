import { DelayedLoading } from '../components/core/DelayedLoading'
import { useEffect, useMemo, useState } from 'react'
import { Box, RefreshCw } from 'lucide-react'
import { listAreas, listAreaZoneMappings, type AreaSummary, type AreaZoneMapping, type PageConfig } from '../lib/api'
import { usePageSystem } from '../providers/PageSystemContext'
import WarehouseScene from './warehouse3d/WarehouseScene'
import { loadLocations, MAX_LOCATIONS, type LocationRecord, zoneColor } from './warehouse3d/data'

type Props = { pageName: string; pageConfig: PageConfig; urlParams: URLSearchParams; refreshToken?: number }
const control = 'rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700'

export default function Warehouse3DPage({ pageName, pageConfig, urlParams, refreshToken = 0 }: Props) {
  const { openOverlay, dataRefreshToken } = usePageSystem()
  const config = pageConfig.config?.warehouse_3d || {}
  const source = String(config.source_page || '')
  const editPage = String(config.edit_page || '')
  const units = String(config.units || 'm')
  const [records, setRecords] = useState<LocationRecord[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [reload, setReload] = useState(0)
  const [query, setQuery] = useState('')
  const [zone, setZone] = useState('')
  const [area, setArea] = useState('')
  const [areas, setAreas] = useState<AreaSummary[]>([])
  const [areaZones, setAreaZones] = useState<AreaZoneMapping[]>([])
  const [areaError, setAreaError] = useState<string | null>(null)
  const [areasLoading, setAreasLoading] = useState(true)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const paramsKey = urlParams.toString()
  const requestedLocation = urlParams.get('location_id') || null

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    setRecords([])
    setTotal(0)
    if (!source || !/^[A-Za-z0-9_.-]+$/.test(source)) {
      setError('Configure warehouse_3d.source_page with a table page containing location geometry.')
      setLoading(false)
      return
    }
    const sourceParams = new URLSearchParams(paramsKey)
    sourceParams.delete('location_id')
    loadLocations(source, sourceParams, () => cancelled)
      .then(result => {
        if (!cancelled) {
          setRecords(result.rows)
          setTotal(result.total)
        }
      })
      .catch((reason: unknown) => {
        if (!cancelled) setError(reason instanceof Error ? reason.message : 'Could not load locations.')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [source, paramsKey, refreshToken, dataRefreshToken, reload])

  useEffect(() => {
    let cancelled = false
    setAreasLoading(true)
    setAreaError(null)
    async function allPages<T>(fetchPage: (page: number) => Promise<{ data: T[]; meta: any }>) {
      const rows: T[] = []
      for (let page = 1; ; page++) {
        const response = await fetchPage(page)
        if (cancelled) return []
        rows.push(...response.data)
        if (!response.data.length || page >= (response.meta?.page?.total_pages ?? 1)) return rows
      }
    }
    Promise.all([
      allPages(page => listAreas({ page, size: 500, sort: 'id' })),
      allPages(page => listAreaZoneMappings({ page, size: 500 })),
    ])
      .then(([nextAreas, nextMappings]) => {
        if (!cancelled) {
          setAreas(nextAreas)
          setAreaZones(nextMappings)
        }
      })
      .catch(() => {
        if (!cancelled) {
          setArea('')
          setAreaError('Areas could not be loaded. Zone highlighting is still available. Use Refresh to retry.')
        }
      })
      .finally(() => {
        if (!cancelled) setAreasLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [reload, dataRefreshToken, refreshToken])

  useEffect(() => {
    setSelectedId(requestedLocation)
    setZone('')
    setArea('')
    setQuery('')
  }, [pageName, source, paramsKey, requestedLocation])
  const active = records
  const zonesInArea = useMemo(
    () => new Set(areaZones.filter(mapping => mapping.area_id === area).map(mapping => mapping.zone_id)),
    [areaZones, area]
  )
  const zones = useMemo(
    () =>
      Array.from(new Set(active.map(row => row.zone)))
        .filter(zone => !area || zonesInArea.has(zone))
        .sort(),
    [active, area, zonesInArea]
  )
  const searched = useMemo(
    () => active.filter(row => row.id.toLowerCase().includes(query.toLowerCase())),
    [active, query]
  )
  const filtered = useMemo(
    () => searched.filter(row => (!zone || row.zone === zone) && (!area || zonesInArea.has(row.zone))),
    [searched, zone, area, zonesInArea]
  )
  const geometry = useMemo(() => searched.flatMap(row => (row.geometry ? [row.geometry] : [])), [searched])
  const highlightedIds = useMemo(
    () => (area || zone ? new Set(filtered.filter(row => row.geometry).map(row => row.id)) : null),
    [area, zone, filtered]
  )
  const missing = active.filter(row => !row.geometry).length
  const selected = active.find(row => row.id === selectedId)
  const [listPage, setListPage] = useState(0)
  useEffect(() => {
    const index = filtered.findIndex(row => row.id === requestedLocation)
    setListPage(index < 0 ? 0 : Math.floor(index / 100))
  }, [filtered, requestedLocation])
  const listed = filtered.slice(listPage * 100, (listPage + 1) * 100)

  return (
    <div className="space-y-4 p-4 sm:p-6">
      {error && (
        <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-800">
          {error}
          <button type="button" className="ml-3 underline" onClick={() => setReload(value => value + 1)}>
            Retry
          </button>
        </div>
      )}
      {loading ? (
        <DelayedLoading>
          <div role="status" className="p-8 text-sm text-slate-500">
            Loading warehouse locations…
          </div>
        </DelayedLoading>
      ) : (
        !error && (
          <>
            {areaError && (
              <div role="status" className="text-sm text-amber-700">
                {areaError}
              </div>
            )}
            {requestedLocation && !records.some(row => row.id === requestedLocation) && (
              <div role="status" className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
                Location {requestedLocation} is not included in this 3D layout.
              </div>
            )}
            {total > MAX_LOCATIONS && (
              <div role="status" className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
                Showing the first {MAX_LOCATIONS.toLocaleString()} of {total.toLocaleString()} locations. Narrow the
                source table SQL or page parameters to view a smaller warehouse area.
              </div>
            )}
            {missing > 0 && (
              <div className="rounded-lg border border-slate-200 bg-slate-50 px-4 py-3 text-sm text-slate-600">
                {missing.toLocaleString()} locations need valid X, Y, Z and positive length, width and height before
                they can appear in 3D. Select a location to set its geometry.
              </div>
            )}
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                className={`${control} inline-flex items-center gap-2`}
                onClick={() => setReload(value => value + 1)}
                disabled={loading}
              >
                <RefreshCw className="h-4 w-4" />
                Refresh
              </button>
              <input
                aria-label="Search locations"
                className={`${control} min-w-0 flex-1 sm:max-w-xs`}
                placeholder="Search locations…"
                value={query}
                onChange={event => setQuery(event.target.value)}
              />
              <select
                aria-label="Highlight by area"
                className={control}
                value={area}
                disabled={areasLoading || !!areaError}
                onChange={event => {
                  setArea(event.target.value)
                  setZone('')
                }}
              >
                <option value="">
                  <DelayedLoading blocksPage={false} active={areasLoading} fallback="All areas">
                    Loading areas…
                  </DelayedLoading>
                </option>
                {areas.map(item => (
                  <option key={item.id} value={item.id}>
                    {item.name && item.name !== item.id ? `${item.id} — ${item.name}` : item.id}
                  </option>
                ))}
              </select>
              <select
                aria-label="Filter by zone"
                className={control}
                value={zone}
                onChange={event => setZone(event.target.value)}
              >
                <option value="">All zones</option>
                {zones.filter(Boolean).map(item => (
                  <option key={item} value={item}>
                    {item}
                  </option>
                ))}
              </select>
              <span className="text-sm text-slate-500">
                {geometry.length.toLocaleString()} mapped ·{' '}
                {highlightedIds
                  ? `${highlightedIds.size.toLocaleString()} highlighted`
                  : `${filtered.length.toLocaleString()} locations`}{' '}
                · {units}
              </span>
            </div>
            <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_300px]">
              <div className="min-w-0 space-y-3">
                {geometry.length ? (
                  <WarehouseScene
                    locations={geometry}
                    highlightedIds={highlightedIds}
                    selectedId={selected?.id || null}
                    focusId={requestedLocation}
                    onSelect={setSelectedId}
                  />
                ) : (
                  <div className="flex min-h-[420px] items-center justify-center rounded-xl border border-dashed border-slate-300 bg-slate-50 p-8 text-center">
                    <div>
                      <Box className="mx-auto mb-3 h-8 w-8 text-slate-400" />
                      <h2 className="font-medium text-slate-800">
                        {filtered.length
                          ? 'No mapped locations yet'
                          : active.length
                            ? 'No matching locations'
                            : 'No locations found'}
                      </h2>
                      <p className="mt-2 max-w-md text-sm text-slate-500">
                        {filtered.length
                          ? 'Select a location from the list to add its position and dimensions.'
                          : active.length
                            ? 'Change your search or zone filter.'
                            : 'Create locations first, then set their position and dimensions.'}
                      </p>
                    </div>
                  </div>
                )}
                <div className="flex flex-wrap gap-x-4 gap-y-2">
                  {zones.map(item => (
                    <span key={item} className="inline-flex items-center gap-1.5 text-xs text-slate-600">
                      <span className="h-2.5 w-2.5 rounded-sm" style={{ background: zoneColor(item) }} />
                      {item || 'No zone'}
                    </span>
                  ))}
                </div>
              </div>
              <aside className="overflow-hidden rounded-xl border border-slate-200 bg-white">
                <div className="border-b border-slate-200 p-4">
                  <h2 className="text-sm font-semibold text-slate-900">Location details</h2>
                  {selected ? (
                    <div className="mt-3 space-y-3 text-sm">
                      <p className="break-all font-medium text-indigo-700">{selected.id}</p>
                      <p className="text-slate-500">Zone: {selected.zone || 'Unassigned'}</p>
                      {selected.geometry ? (
                        <dl className="space-y-2 text-slate-600">
                          <div>
                            <dt className="text-xs text-slate-400">Position X / Y / Z ({units})</dt>
                            <dd>
                              {selected.geometry.x} / {selected.geometry.y} / {selected.geometry.z}
                            </dd>
                          </div>
                          <div>
                            <dt className="text-xs text-slate-400">Length × width × height ({units})</dt>
                            <dd>
                              {selected.geometry.length} × {selected.geometry.width} × {selected.geometry.height}
                            </dd>
                          </div>
                        </dl>
                      ) : (
                        <p className="text-amber-700">Geometry is incomplete or invalid.</p>
                      )}
                      {editPage && (
                        <button
                          type="button"
                          className="rounded-lg bg-indigo-600 px-3 py-2 text-sm text-white hover:bg-indigo-700"
                          onClick={() =>
                            openOverlay({
                              page: editPage,
                              params: new URLSearchParams({ location_id: selected.id }),
                              mode: 'modal',
                              title: 'Edit location geometry',
                            })
                          }
                        >
                          Edit geometry
                        </button>
                      )}
                    </div>
                  ) : (
                    <p className="mt-2 text-sm text-slate-500">Select a box or a location below.</p>
                  )}
                </div>
                <div className="max-h-72 overflow-y-auto p-2" aria-label="Locations">
                  {listed.map(row => (
                    <button
                      type="button"
                      key={row.id}
                      aria-pressed={selected?.id === row.id}
                      onClick={() => setSelectedId(row.id)}
                      className={`mb-1 flex w-full items-center justify-between gap-2 rounded-lg px-3 py-2 text-left text-sm ${selected?.id === row.id ? 'bg-indigo-50 text-indigo-700' : 'text-slate-600 hover:bg-slate-50'}`}
                    >
                      <span className="truncate">{row.id}</span>
                      {!row.geometry && <span className="shrink-0 text-xs text-amber-700">Needs geometry</span>}
                    </button>
                  ))}
                </div>
                {filtered.length > 100 && (
                  <div className="flex items-center justify-between border-t p-2 text-xs">
                    <button
                      className={control}
                      disabled={listPage === 0}
                      onClick={() => setListPage(value => value - 1)}
                    >
                      Previous
                    </button>
                    <span>
                      {listPage + 1} / {Math.ceil(filtered.length / 100)}
                    </span>
                    <button
                      className={control}
                      disabled={(listPage + 1) * 100 >= filtered.length}
                      onClick={() => setListPage(value => value + 1)}
                    >
                      Next
                    </button>
                  </div>
                )}
              </aside>
            </div>
          </>
        )
      )}
    </div>
  )
}
