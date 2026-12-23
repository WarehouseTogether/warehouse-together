import React from 'react'

export default function PageDescriptionField({
  value,
  onChange,
}: {
  value: string
  onChange: (value: string) => void
}) {
  return (
    <label className="block">
      <span className="block text-sm text-slate-600 mb-1">Page Description</span>
      <textarea
        className="border rounded px-3 py-2 w-full"
        rows={3}
        value={value}
        onChange={event => onChange(event.target.value)}
      />
      <span className="text-xs text-slate-500">Guidance shown above the page content. Leave blank to hide it.</span>
    </label>
  )
}
