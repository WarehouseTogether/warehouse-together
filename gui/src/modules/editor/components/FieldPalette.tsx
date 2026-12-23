import React from 'react'
import { useDraggable } from '@dnd-kit/core'
import { CSS } from '@dnd-kit/utilities'
import type { FormField } from '../types'
import { FIELD_PALETTE } from '../types'

type PaletteItemProps = {
  type: FormField['type']
  label: string
  onDoubleClick: (type: FormField['type']) => void
}

function PaletteItem({ type, label, onDoubleClick }: PaletteItemProps) {
  const id = `palette:${type}`
  const { attributes, listeners, setNodeRef, transform, isDragging } = useDraggable({
    id,
    data: { type },
  })

  const style: React.CSSProperties = {
    transform: CSS.Transform.toString(transform),
    opacity: isDragging ? 0 : 1, // Hide completely when dragging to prevent ghost
  }

  return (
    <div
      ref={setNodeRef}
      style={style}
      className="w-full text-left text-sm border rounded px-3 py-1.5 mb-1 hover:bg-slate-50 cursor-grab"
      onDoubleClick={() => onDoubleClick(type)}
      {...attributes}
      {...listeners}
      onDragStart={e => {
        // Prevent the default drag image
        const emptyImg = new Image()
        emptyImg.src = 'data:image/gif;base64,R0lGODlhAQABAIAAAAUEBAAAACwAAAAAAQABAAACAkQBADs='
        e.dataTransfer?.setDragImage(emptyImg, 0, 0)
      }}
    >
      + {label}
    </div>
  )
}

type FieldPaletteProps = {
  onAddField: (type: FormField['type']) => void
}

export default function FieldPalette({ onAddField }: FieldPaletteProps) {
  return (
    <div>
      <div className="text-sm text-slate-700 mb-2">Palette</div>
      <div>
        {FIELD_PALETTE.map(({ type, label }) => (
          <PaletteItem key={type} type={type} label={label} onDoubleClick={onAddField} />
        ))}
      </div>
    </div>
  )
}
