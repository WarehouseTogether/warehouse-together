import { getTableData } from '../../lib/api'

export type WarehouseLocation = {
  id: string
  zone: string
  x: number
  y: number
  z: number
  length: number
  width: number
  height: number
}
export type LocationRecord = {
  id: string
  zone: string
  geometry: WarehouseLocation | null
}

// Null and blank are unknown, never an implicit zero. PostgreSQL numerics may be strings.
function numeric(value: unknown): number | null {
  if (typeof value !== 'number' && typeof value !== 'string') return null
  if (typeof value === 'string' && !value.trim()) return null
  const result = Number(value)
  return Number.isFinite(result) ? result : null
}

export function parseLocation(row: Record<string, unknown>): LocationRecord | null {
  if (row.id == null || String(row.id).trim() === '') return null
  const id = String(row.id)
  const zone = row.zone_id == null ? '' : String(row.zone_id)
  const values = ['x', 'y', 'z', 'length', 'width', 'height'].map(key => numeric(row[key]))
  const [x, y, z, length, width, height] = values
  if (values.some(value => value === null) || [length, width, height].some(value => value! <= 0)) {
    return { id, zone, geometry: null }
  }
  return { id, zone, geometry: { id, zone, x: x!, y: y!, z: z!, length: length!, width: width!, height: height! } }
}

export const MAX_LOCATIONS = 10000
export async function loadLocations(source: string, params: URLSearchParams, cancelled: () => boolean) {
  const rows: LocationRecord[] = []
  const seen = new Set<string>()
  let start = 0
  let total = 0
  do {
    const response = await getTableData(source, {
      ...Object.fromEntries(params),
      start,
      length: Math.min(500, MAX_LOCATIONS - start),
      'order[0][column]': 0,
      'order[0][dir]': 'asc',
    })
    if (cancelled()) return { rows: [], total: 0 }
    if (!Array.isArray(response.data) || !Number.isFinite(response.recordsFiltered)) {
      throw new Error('The location source returned an invalid table response.')
    }
    total = response.recordsFiltered
    if (response.data.length === 0 && start < total) {
      throw new Error('Location loading stopped before all rows were received. Please refresh.')
    }
    for (const row of response.data) {
      const parsed = parseLocation(row)
      if (!parsed || seen.has(parsed.id))
        throw new Error('The location source must contain one row per unique location ID.')
      seen.add(parsed.id)
      rows.push(parsed)
    }
    start += response.data.length
  } while (start < total && start < MAX_LOCATIONS)
  return { rows, total }
}

export function zoneColor(zone: string): string {
  const colors = ['#6366f1', '#0891b2', '#059669', '#d97706', '#9333ea', '#e11d48']
  let hash = 0
  for (const char of zone) hash = (hash * 31 + char.charCodeAt(0)) | 0
  return colors[Math.abs(hash) % colors.length]
}
