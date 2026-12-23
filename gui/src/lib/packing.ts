type Allocation = { id: number; quantity: number; orderId: string | null }
type StagedAllocation = { allocationId: number; quantity: number }

// Assign only stock still in the tote, excluding the other items in this carton.
export function assignPackingAllocations(
  allocations: Allocation[],
  staged: { allocations: StagedAllocation[] }[],
  quantity: number,
  orderId?: string | null
): StagedAllocation[] {
  if (!Number.isInteger(quantity) || quantity <= 0) throw new Error('Invalid quantity')
  const used = new Map<number, number>()
  for (const item of staged) {
    for (const allocation of item.allocations) {
      used.set(allocation.allocationId, (used.get(allocation.allocationId) || 0) + allocation.quantity)
    }
  }
  const result: StagedAllocation[] = []
  let remaining = quantity
  for (const allocation of allocations) {
    if (orderId && allocation.orderId !== orderId) continue
    const take = Math.min(remaining, allocation.quantity - (used.get(allocation.id) || 0))
    if (take <= 0) continue
    result.push({ allocationId: allocation.id, quantity: take })
    remaining -= take
    if (remaining === 0) break
  }
  if (remaining > 0) throw new Error('Not enough allocated stock remains for this quantity')
  return result
}

type Page<T> = { data: T[]; meta?: { page?: { number: number; total_pages: number } } }

export async function loadAllPackingRows<T>(get: (url: string) => Promise<Page<T>>, url: string): Promise<T[]> {
  const rows: T[] = []
  let page = 1
  let totalPages = 1
  do {
    const response = await get(`${url}&page[number]=${page}`)
    rows.push(...(response.data || []))
    totalPages = response.meta?.page?.total_pages ?? 1
    if (page < totalPages && !response.data?.length) {
      throw new Error('Could not load all stock. Please scan the tote again.')
    }
    page++
  } while (page <= totalPages)
  return rows
}

// ---------------------------------------------------------------------------
// Serials at carton close
// ---------------------------------------------------------------------------

// Products in these modes need one serial per unit that isn't already on a
// serial line. The server normalises scans (GS1, ASCII, length) and decides.
export const PACK_SERIAL_MODES = ['OUT', 'IN_OUT', 'FULL']

export function serialKey(serial: string) {
  return serial.trim().toUpperCase()
}

export function packsWithSerials(mode?: string | null) {
  return PACK_SERIAL_MODES.includes(String(mode || 'NONE').toUpperCase())
}

type SourceAllocation = { id: number; serialNumber?: string | null }
export type SerialAllocation = StagedAllocation & { serialRequired?: boolean }

// Mark the allocations whose units need a scan: the product packs with serials
// and the stock line has no serial yet. Lines with a serial keep it.
export function markSerialAllocations(
  allocations: StagedAllocation[],
  sources: SourceAllocation[],
  mode?: string | null
): SerialAllocation[] {
  if (!packsWithSerials(mode)) return allocations
  const serialById = new Map(sources.map(source => [source.id, source.serialNumber ?? null]))
  return allocations.map(allocation =>
    serialById.get(allocation.allocationId) ? allocation : { ...allocation, serialRequired: true }
  )
}

export function serialUnits(allocations: SerialAllocation[]) {
  return allocations.reduce((sum, allocation) => sum + (allocation.serialRequired ? allocation.quantity : 0), 0)
}

type SerialItem = { allocations: SerialAllocation[]; serialNumbers?: string[] }

// Split each item's scans across its allocations in order, then group them per
// allocation as the carton-close request needs: one serial per unit moved.
export function serialsByAllocation(items: SerialItem[]): Map<number, string[]> {
  const result = new Map<number, string[]>()
  for (const item of items) {
    const scans = item.serialNumbers || []
    let next = 0
    for (const allocation of item.allocations) {
      if (!allocation.serialRequired) continue
      const taken = scans.slice(next, next + allocation.quantity)
      next += allocation.quantity
      if (taken.length !== allocation.quantity) throw new Error('Scan one serial per unit before closing the carton')
      result.set(allocation.allocationId, [...(result.get(allocation.allocationId) || []), ...taken])
    }
  }
  return result
}

export function cartonMoves(moves: Map<number, number>, items: SerialItem[]) {
  const serials = serialsByAllocation(items)
  return [...moves].map(([allocation_id, quantity]) => {
    const serial_numbers = serials.get(allocation_id)
    return serial_numbers?.length ? { allocation_id, quantity, serial_numbers } : { allocation_id, quantity }
  })
}

// Words that follow "serial" in server messages without being a serial.
const NOT_SERIALS = new Set(['NUMBER', 'NUMBERS', 'LINE', 'LINES', 'PER', 'IS', 'MUST', 'MAY', 'ON', 'CAN'])

function namedSerials(message: string) {
  const names: string[] = []
  for (const match of message.matchAll(/\bserial\s+([^\s;,]+)/gi)) names.push(match[1])
  for (const match of message.matchAll(/\bserials\b[^:;]*:\s*([^;]+)/gi)) names.push(...match[1].split(','))
  return names
    .map(name => name.trim().replace(/^[.'"()]+|[.'"()]+$/g, ''))
    .filter(name => name && !NOT_SERIALS.has(serialKey(name)))
}

function gs1Holds(scanKey: string, nameKey: string) {
  if (!nameKey || scanKey.length <= nameKey.length) return false
  return (
    scanKey.includes(`(21)${nameKey}`) ||
    scanKey.includes(`21${nameKey}\x1d`) ||
    (scanKey.endsWith(nameKey) && scanKey.slice(0, -nameKey.length).endsWith('21'))
  )
}

// The scans a server message names, as scanned or read from a whole GS1 scan.
export function serialsNamedInError(message: string, serials: string[]): string[] {
  const named = new Set<string>()
  for (const name of namedSerials(message)) {
    const key = serialKey(name)
    const exact = serials.filter(serial => serialKey(serial) === key)
    for (const serial of exact.length ? exact : serials.filter(serial => gs1Holds(serialKey(serial), key))) {
      named.add(serial)
    }
  }
  return [...named]
}

export function offersSerialOverride(message: string) {
  return /supervisor can override/i.test(message)
}

// Replace one scan in the staged items; keys compare case-insensitively.
export function replaceSerial<T extends SerialItem>(items: T[], oldSerial: string, newSerial: string): T[] {
  const oldKey = serialKey(oldSerial)
  let replaced = false
  return items.map(item => {
    if (replaced || !item.serialNumbers?.some(serial => serialKey(serial) === oldKey)) return item
    replaced = true
    const index = item.serialNumbers.findIndex(serial => serialKey(serial) === oldKey)
    return { ...item, serialNumbers: item.serialNumbers.map((serial, i) => (i === index ? newSerial : serial)) }
  })
}

// One entry of errors.serial_numbers in a rejected carton close.
export type SerialErrorEntry = {
  index?: number | null
  serial?: string | null
  message?: string
  code?: string
  status?: string
  allocation_id?: number
  move_index?: number
}

export const SERIAL_OVERRIDE_REQUIRED = 'SERIAL_OVERRIDE_REQUIRED'

export function serialErrorEntries(data: unknown): SerialErrorEntry[] | null {
  const entries = (data as any)?.errors?.serial_numbers
  return Array.isArray(entries) && entries.every(entry => entry && typeof entry === 'object') ? entries : null
}

type SentMove = { allocation_id: number; quantity: number; serial_numbers?: string[] }

// Resolve the entries against the moves sent: the scans to rescan, and the
// allocations whose serials must be scanned again from the start (an entry
// with no index and no serial is about the move or request as a whole).
export function serialErrorTargets(entries: SerialErrorEntry[], moves: SentMove[]) {
  const rescan: string[] = []
  const reenter = new Set<number | 'all'>()
  const scans = moves.flatMap(move => move.serial_numbers || [])
  for (const entry of entries) {
    // allocation_id names the move whatever order the server reports moves in;
    // move_index (a position in the moves sent) is only a fallback.
    const move =
      typeof entry.allocation_id === 'number'
        ? moves.find(candidate => candidate.allocation_id === entry.allocation_id)
        : typeof entry.move_index === 'number'
          ? moves[entry.move_index]
          : undefined
    const byIndex = typeof entry.index === 'number' ? move?.serial_numbers?.[entry.index] : undefined
    const bySerial =
      entry.serial != null
        ? (move?.serial_numbers || scans).find(serial => serialKey(serial) === serialKey(String(entry.serial)))
        : undefined
    const serial = byIndex ?? bySerial
    if (serial !== undefined) {
      if (!rescan.includes(serial)) rescan.push(serial)
    } else {
      reenter.add(move ? move.allocation_id : (entry.allocation_id ?? 'all'))
    }
  }
  return {
    rescan,
    reenter: [...reenter],
    override: entries.some(entry => entry.code === SERIAL_OVERRIDE_REQUIRED),
  }
}
