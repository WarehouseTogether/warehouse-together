type TableSource = { type: 'operation'; operation: string }

type TableRowSourceProps = {
  source?: TableSource
  /** undefined switches the table back to SQL. */
  onChange: (source: TableSource | undefined) => void
  /** Forms reuse this for load_source ("Values from"). */
  label?: string
  sqlLabel?: string
  idPrefix?: string
  hint?: string
}

/** Chooses where a table page's rows come from: its SQL or a registered page operation. */
export default function TableRowSource({
  source,
  onChange,
  label = 'Rows from',
  sqlLabel = 'SQL query',
  idPrefix = 'table_row_source',
  hint = 'Called with the page parameters; returns a list of rows. Filters, sorting and paging work as for SQL.',
}: TableRowSourceProps) {
  return (
    <div className="space-y-2">
      <div>
        <label htmlFor={idPrefix} className="block text-[11px] text-slate-500 mb-1">
          {label}
        </label>
        <select
          id={idPrefix}
          className="border rounded px-2 py-1 text-sm"
          value={source ? 'operation' : 'sql'}
          onChange={e =>
            onChange(
              e.target.value === 'operation' ? { type: 'operation', operation: source?.operation || '' } : undefined
            )
          }
        >
          <option value="sql">{sqlLabel}</option>
          <option value="operation">Page operation</option>
        </select>
      </div>
      {source && (
        <div>
          <label htmlFor={`${idPrefix}_operation`} className="block text-[11px] text-slate-500 mb-1">
            Operation name
          </label>
          <input
            id={`${idPrefix}_operation`}
            className="border rounded px-2 py-1 text-sm w-full font-mono"
            value={source.operation}
            onChange={e => onChange({ type: 'operation', operation: e.target.value })}
            placeholder="area.action"
          />
          <div className="mt-1 text-[11px] text-slate-500">{hint}</div>
        </div>
      )}
    </div>
  )
}
