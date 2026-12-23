import { describe, expect, it } from 'vitest'

import { keepSelectedRows } from '../../../gui/src/lib/rowSelection'
import { zplMedia } from '../../../gui/src/lib/zplMedia'

describe('keepSelectedRows', () => {
  const rows = [{ id: 1 }, { id: 2 }, { id: 3 }]

  it('follows a record to its new position', () => {
    expect(keepSelectedRows(['1'], rows, [{ id: 9 }, { id: 1 }, { id: 2 }])).toEqual(['2'])
  })
  it('drops records that are gone, ambiguous or have no id', () => {
    expect(keepSelectedRows(['0', '1'], rows, [{ id: 2 }])).toEqual(['0'])
    expect(keepSelectedRows(['0'], rows, [{ id: 1 }, { id: 1 }])).toEqual([])
    expect(keepSelectedRows(['0'], [{ code: 'A' }], [{ code: 'A' }])).toEqual([])
  })
})

describe('zplMedia', () => {
  it('prefers the stored size, then the ZPL, then a default', () => {
    expect(zplMedia('^XA^PW800^LL400^XZ', '{"width_mm":50,"height_mm":25,"dpi":300}')).toMatchObject({
      width_mm: 50,
      height_mm: 25,
      dpmm: 12,
    })
    expect(zplMedia('^XA^PW800^LL400^XZ', '{"width_mm":null}')).toMatchObject({ width_mm: 100, height_mm: 50, dpmm: 8 })
    expect(zplMedia('^XA^XZ', 'not json')).toMatchObject({ width_mm: 100, height_mm: 150, orientation: 'portrait' })
  })
})
