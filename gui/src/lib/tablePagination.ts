export type TablePaginationSummary = {
  pageCount: number
  currentPage: number
  rangeStart: number
  rangeEnd: number
  canPrevious: boolean
  canNext: boolean
}

export function summarizeTablePagination(
  totalRecords: number,
  pageIndex: number,
  pageSize: number
): TablePaginationSummary {
  const total = Number.isFinite(totalRecords) ? Math.max(0, Math.floor(totalRecords)) : 0
  const size = Number.isFinite(pageSize) ? Math.max(1, Math.floor(pageSize)) : 1
  const pageCount = Math.max(1, Math.ceil(total / size))
  const requestedIndex = Number.isFinite(pageIndex) ? Math.max(0, Math.floor(pageIndex)) : 0
  const safeIndex = total === 0 ? 0 : Math.min(requestedIndex, pageCount - 1)

  return {
    pageCount,
    currentPage: safeIndex + 1,
    rangeStart: total === 0 ? 0 : safeIndex * size + 1,
    rangeEnd: total === 0 ? 0 : Math.min((safeIndex + 1) * size, total),
    canPrevious: total > 0 && safeIndex > 0,
    canNext: total > 0 && safeIndex < pageCount - 1,
  }
}
