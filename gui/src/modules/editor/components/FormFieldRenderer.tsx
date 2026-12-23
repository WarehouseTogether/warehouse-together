import React from 'react'
import { GripVertical, Trash2 } from 'lucide-react'
import { useSortable } from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import type { FormField } from '../types'
import { cls } from '../utils'

type FormFieldRendererProps = {
  field: FormField
  index: number
  isSelected: boolean
  onSelect: () => void
  onDelete: () => void
  className?: string
}

export default function FormFieldRenderer({
  field,
  index,
  isSelected,
  onSelect,
  onDelete,
  className,
}: FormFieldRendererProps) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({
    id: field._id!,
  })

  const style: React.CSSProperties = {
    transform: CSS.Transform.toString(transform),
    transition,
    opacity: isDragging ? 0.5 : 1,
  }

  const commonWrap = (inner: React.ReactNode) => (
    <div
      ref={setNodeRef}
      style={style}
      className={cls(
        'relative min-w-0 rounded p-1 transition-colors',
        className,
        isSelected ? 'ring-2 ring-indigo-300' : 'hover:bg-slate-50/50'
      )}
      onClick={onSelect}
    >
      <div className="absolute -left-5 top-2 text-slate-400 select-none cursor-grab" {...attributes} {...listeners}>
        <GripVertical className="h-4 w-4" />
      </div>
      {isSelected && (
        <button
          type="button"
          className="absolute -right-4 -top-3 text-red-600 hover:text-red-700 z-10"
          title="Delete field"
          onClick={e => {
            e.stopPropagation()
            onDelete()
          }}
        >
          <Trash2 className="h-4 w-4" />
        </button>
      )}
      {inner}
    </div>
  )

  if (field.type === 'image' || field.type === 'label_preview') {
    return commonWrap(
      <div className="flex flex-col gap-1">
        <span className="text-sm text-slate-700">
          {field.label || (field.type === 'image' ? 'Image' : 'Label preview')}
        </span>
        <div className="rounded border border-dashed border-slate-300 px-3 py-4 text-xs text-slate-500">
          {field.type === 'image' ? 'Image' : 'Label'} from {field.source_field || '(choose a field)'}
        </div>
      </div>
    )
  }

  if (field.type === 'file') {
    return commonWrap(
      <div className="flex flex-col gap-1">
        <span className="text-sm text-slate-700">
          {field.label || field.name}
          {field.required ? ' *' : ''}
        </span>
        <div className="rounded border border-dashed border-slate-300 px-3 py-2 text-xs text-slate-500">
          Choose a file
        </div>
      </div>
    )
  }

  // Header field
  if (field.type === 'header') {
    return commonWrap(<div className="text-sm font-semibold text-slate-600">{field.label || 'Header'}</div>)
  }

  // Alert field
  if (field.type === 'alert') {
    const message = (field as any).text || field.label || 'Alert text'
    const alertType = String((field as any).alertType || 'info').toLowerCase()
    const alertClasses: Record<string, string> = {
      info: 'bg-blue-50 border-blue-200 text-blue-900',
      success: 'bg-green-50 border-green-200 text-green-900',
      warning: 'bg-yellow-50 border-yellow-200 text-yellow-900',
      danger: 'bg-red-50 border-red-200 text-red-900',
    }
    const alertClass = alertClasses[alertType] || alertClasses.info

    return commonWrap(<div className={`p-2 border rounded text-sm ${alertClass}`}>{message}</div>)
  }

  // Select field
  if (field.type === 'select' && field.options) {
    return commonWrap(
      <div className="flex flex-col gap-1">
        <label htmlFor={`${field._id}_select`} className="text-sm text-slate-700">
          {field.label || field.name}
          {field.required ? ' *' : ''}
        </label>
        <select
          id={`${field._id}_select`}
          name={field.name}
          className="border rounded px-3 py-2"
          multiple={!!field.multiple}
          disabled
        >
          <option value="">Choose...</option>
          {field.options.map(option => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
      </div>
    )
  }

  // Radio field
  if (field.type === 'radio' && field.options) {
    return commonWrap(
      <div className="flex flex-col gap-1">
        <div className="text-sm text-slate-700">
          {field.label || field.name}
          {field.required ? ' *' : ''}
        </div>
        <div className="flex flex-col gap-1">
          {field.options.map(option => (
            <label key={option.value} className="inline-flex items-center gap-2 text-sm">
              <input type="radio" disabled className="border rounded" />
              <span>{option.label}</span>
            </label>
          ))}
        </div>
      </div>
    )
  }

  // Checkbox field
  if (field.type === 'checkbox') {
    return commonWrap(
      <div className="flex items-center gap-2">
        <input id={`${field._id}_checkbox`} name={field.name} type="checkbox" className="border rounded" disabled />
        <label htmlFor={`${field._id}_checkbox`} className="text-sm text-slate-700 select-none">
          {field.label || field.name}
          {field.required ? ' *' : ''}
        </label>
      </div>
    )
  }

  // Auto-generated id (hidden-like) preview
  if (field.type === 'autogen_id') {
    return commonWrap(
      <div className="flex flex-col gap-1">
        <label className="text-sm text-slate-700">{field.label || field.name}</label>
        <input type="text" className="border rounded px-3 py-2 opacity-60" placeholder="Will be generated" disabled />
      </div>
    )
  }

  // GUID field preview
  if (field.type === 'guid') {
    return commonWrap(
      <div className="flex flex-col gap-1">
        <label className="text-sm text-slate-700">
          {field.label || field.name}
          {field.required ? ' *' : ''}
        </label>
        <div className="flex gap-2">
          <input
            type="text"
            className="border rounded px-3 py-2 flex-1"
            placeholder={field.placeholder || 'xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx'}
            disabled
          />
          <button type="button" className="px-2 py-1 text-xs border rounded opacity-60" disabled>
            Generate
          </button>
        </div>
      </div>
    )
  }

  // Date field
  if (field.type === 'date') {
    return commonWrap(
      <div className="flex flex-col gap-1">
        <label htmlFor={`${field._id}_date`} className="text-sm text-slate-700">
          {field.label || field.name}
          {field.required ? ' *' : ''}
        </label>
        <input id={`${field._id}_date`} name={field.name} type="date" className="border rounded px-3 py-2" disabled />
      </div>
    )
  }

  // Code field
  if (field.type === 'code') {
    return commonWrap(
      <div className="flex flex-col gap-1">
        <label htmlFor={`${field._id}_code`} className="text-sm text-slate-700">
          {field.label || field.name}
          {field.required ? ' *' : ''}
          <span className="ml-2 text-[11px] uppercase text-slate-400">{field.language || 'text'}</span>
        </label>
        <textarea
          id={`${field._id}_code`}
          name={field.name}
          className="border rounded px-3 py-2 font-mono text-xs"
          rows={Math.min(field.rows || 10, 6)}
          disabled
        />
      </div>
    )
  }

  // Textarea field
  if (field.type === 'textarea') {
    return commonWrap(
      <div className="flex flex-col gap-1">
        <label htmlFor={`${field._id}_textarea`} className="text-sm text-slate-700">
          {field.label || field.name}
          {field.required ? ' *' : ''}
        </label>
        <textarea
          id={`${field._id}_textarea`}
          name={field.name}
          className="border rounded px-3 py-2"
          rows={3}
          disabled
        />
      </div>
    )
  }

  // Button field
  if (field.type === 'button') {
    return commonWrap(
      <button
        type="button"
        className="btn btn-primary px-3 py-2 text-sm border rounded opacity-80 cursor-default"
        disabled
      >
        {field.button_label || 'Submit'}
      </button>
    )
  }

  // Default text/number/autocomplete input
  return commonWrap(
    <div className="flex flex-col gap-1">
      <label htmlFor={`${field._id}_input`} className="text-sm text-slate-700">
        {field.label || field.name}
        {field.required ? ' *' : ''}
      </label>
      <input
        id={`${field._id}_input`}
        name={field.name}
        type={field.type === 'number' ? 'number' : field.type === 'password' ? 'password' : 'text'}
        className="border rounded px-3 py-2"
        placeholder={field.placeholder || ''}
        disabled
      />
      {field.autoPopulateColumn && (
        <div className="text-[11px] text-slate-500">
          Auto-populate: <code>{field.autoPopulateColumn}</code>
        </div>
      )}
    </div>
  )
}
