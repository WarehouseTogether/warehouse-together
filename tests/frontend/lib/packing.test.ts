import { expect, it } from 'vitest'
import {
  assignPackingAllocations, cartonMoves, loadAllPackingRows, markSerialAllocations, offersSerialOverride,
  replaceSerial, serialErrorEntries, serialErrorTargets, serialUnits, serialsNamedInError,
} from '../../../gui/src/lib/packing'
const allocations = [
  { id: 1, quantity: 4, orderId: 'A' },
  { id: 2, quantity: 6, orderId: 'A' },
  { id: 3, quantity: 8, orderId: 'B' },
]
it('distributes an edited quantity across receipt layers without borrowing staged or other order stock', () => {
  const otherItems = [{ allocations: [{ allocationId: 1, quantity: 2 }] }]
  expect(assignPackingAllocations(allocations, otherItems, 5, 'A')).toEqual([
    { allocationId: 1, quantity: 2 }, { allocationId: 2, quantity: 3 },
  ])
  expect(() => assignPackingAllocations(allocations, otherItems, 9, 'A')).toThrow('Not enough')
})
it('fails the scan if a later inventory page cannot load', async () => {
  await expect(loadAllPackingRows(async url => {
    if (url.endsWith('=2')) throw new Error('Network failed')
    return { data: [1], meta: { page: { number: 1, total_pages: 2 } } }
  }, '/inventory?container=tote')).rejects.toThrow('Network failed')
})

it('marks only units without a serial for packing modes', () => {
  const staged = [{ allocationId: 1, quantity: 1 }, { allocationId: 2, quantity: 3 }]
  const sources = [{ id: 1, serialNumber: 'K1' }, { id: 2, serialNumber: null }]
  for (const mode of ['NONE', 'IN', undefined]) expect(markSerialAllocations(staged, sources, mode)).toEqual(staged)
  const marked = markSerialAllocations(staged, sources, 'out')
  expect(marked).toEqual([{ allocationId: 1, quantity: 1 }, { allocationId: 2, quantity: 3, serialRequired: true }])
  expect(serialUnits(marked)).toBe(3)
})

it('groups each item scans per allocation in move order', () => {
  const items = [
    { allocations: [{ allocationId: 5, quantity: 1, serialRequired: true }, { allocationId: 6, quantity: 1, serialRequired: true }], serialNumbers: ['A', 'B'] },
    { allocations: [{ allocationId: 5, quantity: 2, serialRequired: true }], serialNumbers: ['C', 'D'] },
    { allocations: [{ allocationId: 7, quantity: 4 }] },
  ]
  expect(cartonMoves(new Map([[5, 3], [6, 1], [7, 4]]), items)).toEqual([
    { allocation_id: 5, quantity: 3, serial_numbers: ['A', 'C', 'D'] },
    { allocation_id: 6, quantity: 1, serial_numbers: ['B'] },
    { allocation_id: 7, quantity: 4 },
  ])
  expect(() => cartonMoves(new Map([[5, 2]]), [{ allocations: [{ allocationId: 5, quantity: 2, serialRequired: true }], serialNumbers: ['A'] }])).toThrow('one serial per unit')
})

it('finds the scans a server message names', () => {
  const scans = ['ab1', ']C1(01)09501101530003(21)SN-2', 'TOO-LONG']
  expect(serialsNamedInError('Serial AB1 is already on hand for product SKU', scans)).toEqual(['ab1'])
  expect(serialsNamedInError('Serial SN-2 is shipped, not in the warehouse; a supervisor can override', scans)).toEqual([scans[1]])
  expect(serialsNamedInError('Serial number is longer than 50 characters; scan the serial on its own', scans)).toEqual([])
  expect(offersSerialOverride('Serial X is unknown, not in the warehouse; a supervisor can override')).toBe(true)
  expect(offersSerialOverride('Serial X is already on hand')).toBe(false)
})

it('replaces one scan case-insensitively', () => {
  const items = [{ allocations: [], serialNumbers: ['A1', 'B1'] }]
  expect(replaceSerial(items, 'b1', 'C1')[0].serialNumbers).toEqual(['A1', 'C1'])
})

it('resolves structured carton-close entries against the moves sent', () => {
  const moves = [
    { allocation_id: 4, quantity: 2, serial_numbers: ['A1', 'A2'] },
    { allocation_id: 5, quantity: 1, serial_numbers: ['B1'] },
    { allocation_id: 6, quantity: 3 },
  ]
  expect(serialErrorEntries({ errors: { receipt: 'x' } })).toBeNull()
  const entries = serialErrorEntries({ errors: { serial_numbers: [
    { index: 1, serial: 'A2', move_index: 0, allocation_id: 4, message: 'm' },
    { index: 0, serial: 'B1', allocation_id: 5, code: 'SERIAL_OVERRIDE_REQUIRED', status: 'SHIPPED', message: 'm' },
    { index: null, serial: 'a1', message: 'm' },
  ] } })!
  expect(serialErrorTargets(entries, moves)).toEqual({ rescan: ['A2', 'B1', 'A1'], reenter: [], override: true })
  expect(serialErrorTargets([{ index: null, serial: null, move_index: 1, message: 'm' }], moves)).toEqual({
    rescan: [], reenter: [5], override: false,
  })
  expect(serialErrorTargets([{ index: null, serial: null, message: 'm' }], moves).reenter).toEqual(['all'])
})

it('matches carton-close entries on allocation_id before move_index', () => {
  // Sent in staging order, not allocation-id order.
  const moves = [
    { allocation_id: 9, quantity: 1, serial_numbers: ['Z1'] },
    { allocation_id: 3, quantity: 2, serial_numbers: ['C1', 'C2'] },
  ]
  // A server reporting move_index in sorted allocation order says 0 for allocation 3.
  expect(serialErrorTargets([{ index: 1, serial: 'C2', move_index: 0, allocation_id: 3, message: 'm' }], moves).rescan)
    .toEqual(['C2'])
  expect(serialErrorTargets([{ index: 0, serial: null, move_index: 1, allocation_id: 9, message: 'm' }], moves).rescan)
    .toEqual(['Z1'])
  expect(serialErrorTargets([{ index: null, serial: null, move_index: 1, allocation_id: 9, message: 'm' }], moves).reenter)
    .toEqual([9])
  // Without allocation_id, move_index is a position in the moves sent.
  expect(serialErrorTargets([{ index: 0, serial: null, move_index: 1, message: 'm' }], moves).rescan).toEqual(['C1'])
})
