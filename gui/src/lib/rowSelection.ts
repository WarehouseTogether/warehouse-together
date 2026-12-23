type Row = Record<string, unknown>

/**
 * Carry a selection of row indexes across a reload of the same view. Rows are
 * matched on their `id` column; one that is gone, has no `id` or shares it with
 * another row is deselected, so an action can never reach a different record.
 */
export function keepSelectedRows(selected: string[], before: Row[], after: Row[]): string[] {
  return selected.flatMap(rowId => {
    const id = before[Number(rowId)]?.id
    if (id === undefined || id === null) return []
    const matches = after.flatMap((row, index) => (row.id === id ? [String(index)] : []))
    return matches.length === 1 ? matches : []
  })
}
