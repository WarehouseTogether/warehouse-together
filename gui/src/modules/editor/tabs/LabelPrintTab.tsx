import React from 'react'

type LabelPrintingConfig = {
  printer_code?: string
  copies?: number
}

type LabelPrintTabProps = {
  printing: LabelPrintingConfig
  onChangePrinting: (printing: LabelPrintingConfig) => void
}

export default function LabelPrintTab({ printing, onChangePrinting }: LabelPrintTabProps) {
  const nextPrinting = {
    printer_code: printing.printer_code ?? '',
    copies: printing.copies ?? 1,
  }

  return (
    <div className="space-y-4 max-w-2xl">
      <div>
        <div className="text-sm font-semibold text-slate-800">Print Defaults</div>
        <div className="text-xs text-slate-500">
          These defaults are used when the label page opens. Users can still choose a different printer or copy count at
          runtime.
        </div>
      </div>

      <label className="space-y-1 block">
        <div className="text-xs text-slate-600">Default Printer Code</div>
        <input
          type="text"
          className="border rounded px-3 py-2 w-full"
          value={nextPrinting.printer_code}
          onChange={e => onChangePrinting({ ...nextPrinting, printer_code: e.target.value })}
          placeholder="e.g. RECEIVING_ZEBRA_1"
        />
      </label>

      <label className="space-y-1 block">
        <div className="text-xs text-slate-600">Default Copies</div>
        <input
          type="number"
          min="1"
          step="1"
          className="border rounded px-3 py-2 w-32"
          value={nextPrinting.copies}
          onChange={e => onChangePrinting({ ...nextPrinting, copies: Math.max(1, Number(e.target.value) || 1) })}
        />
      </label>

      <div className="rounded-xl border bg-slate-50 p-3 text-sm text-slate-700">
        Runtime behavior: the label page prefers the user&apos;s last selected printer, then this configured printer
        code, then the first active label printer.
      </div>
    </div>
  )
}
