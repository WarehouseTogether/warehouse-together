import React, { useState } from 'react'
import {
  DndContext,
  PointerSensor,
  useSensor,
  useSensors,
  DragEndEvent,
  DragStartEvent,
  DragOverlay,
  DragOverEvent,
  useDroppable,
} from '@dnd-kit/core'
import { arrayMove, SortableContext, verticalListSortingStrategy } from '@dnd-kit/sortable'
import { CSS } from '@dnd-kit/utilities'
import type { FormField } from '../types'
import type { FolderSummary } from '../../../lib/api'
import { createNewField } from '../utils'
import FieldPalette from '../components/FieldPalette'
import FormFieldRenderer from '../components/FormFieldRenderer'
import FieldProperties from '../components/FieldProperties'
import {
  resolveFormElementLayout,
  resolveFormLayout,
  type FormLayoutConfig,
  type FormLayoutGap,
  type FormLabelPosition,
} from '../../../lib/formLayout'

type FormBuilderTabProps = {
  parameters?: string[]
  formStructure: FormField[]
  formLayout?: FormLayoutConfig
  selectedIndex: number | null
  pages: string[]
  folders?: FolderSummary[]
  onUpdateStructure: (structure: FormField[]) => void
  onUpdateFormLayout: (layout: FormLayoutConfig) => void
  onSelectField: (index: number | null) => void
  loadSqlColumns?: string[]
}

function PreviewDroppable({ children }: { children: React.ReactNode }) {
  const { setNodeRef } = useDroppable({ id: 'preview-list' })
  return <div ref={setNodeRef}>{children}</div>
}

export default function FormBuilderTab({
  formStructure,
  parameters,
  formLayout,
  selectedIndex,
  pages,
  folders,
  onUpdateStructure,
  onUpdateFormLayout,
  onSelectField,
  loadSqlColumns,
}: FormBuilderTabProps) {
  const [activeId, setActiveId] = useState<string | null>(null)
  const [dropIndicatorIndex, setDropIndicatorIndex] = useState<number | null>(null)
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 5 } }))
  const resolvedLayout = resolveFormLayout(formLayout)

  const updateLayout = (updates: Partial<FormLayoutConfig>) => {
    onUpdateFormLayout({
      mode: 'grid',
      columns: { md: 2, xl: 2, ...(formLayout?.columns || {}) },
      gap: formLayout?.gap || 'normal',
      label_position: formLayout?.label_position || 'top',
      ...formLayout,
      ...updates,
    })
  }

  const addField = (type: FormField['type']) => {
    const newField = createNewField(type)
    onUpdateStructure([...formStructure, newField])
    onSelectField(formStructure.length)
  }

  const moveField = (index: number, direction: -1 | 1) => {
    const newIndex = index + direction
    if (newIndex < 0 || newIndex >= formStructure.length) return

    const newStructure = [...formStructure]
    const [item] = newStructure.splice(index, 1)
    newStructure.splice(newIndex, 0, item)
    onUpdateStructure(newStructure)
    onSelectField(newIndex)
  }

  const deleteField = (index: number) => {
    const newStructure = formStructure.filter((_, i) => i !== index)
    onUpdateStructure(newStructure)
    onSelectField(null)
  }

  const updateField = (index: number, updates: Partial<FormField>) => {
    const newStructure = [...formStructure]
    newStructure[index] = { ...newStructure[index], ...updates }
    onUpdateStructure(newStructure)
  }

  const handleDragStart = (event: DragStartEvent) => {
    setActiveId(String(event.active.id))
    setDropIndicatorIndex(null)
  }

  const handleDragOver = (event: DragOverEvent) => {
    const { active, over } = event
    if (!over || !active.id.toString().startsWith('palette:')) {
      setDropIndicatorIndex(null)
      return
    }

    const overId = String(over.id)

    // If hovering over the preview area, show indicator at the end
    if (overId === 'preview-list') {
      setDropIndicatorIndex(formStructure.length)
      return
    }

    // If hovering over a field, show indicator before that field
    const fieldIds = formStructure.map(f => f._id as string)
    const targetIndex = fieldIds.indexOf(overId)

    if (targetIndex !== -1) {
      setDropIndicatorIndex(targetIndex)
    } else {
      setDropIndicatorIndex(null)
    }
  }

  const handleDragEnd = (event: DragEndEvent) => {
    setActiveId(null)
    setDropIndicatorIndex(null)
    const { active, over } = event
    if (!over) return

    const activeId = String(active.id)
    const overId = String(over.id)

    // Add from palette
    if (activeId.startsWith('palette:')) {
      const type = (active.data.current as any)?.type as FormField['type']
      if (!type) return

      const newField = createNewField(type)

      // If dropping on the preview area or when empty, add to end
      if (overId === 'preview-list' || formStructure.length === 0) {
        onUpdateStructure([...formStructure, newField])
        onSelectField(formStructure.length)
        return
      }

      // If dropping on a specific field, insert before it
      const fieldIds = formStructure.map(f => f._id as string)
      const targetIndex = fieldIds.indexOf(overId)

      if (targetIndex !== -1) {
        const newStructure = [...formStructure]
        newStructure.splice(targetIndex, 0, newField)
        onUpdateStructure(newStructure)
        onSelectField(targetIndex)
        return
      }

      // Fallback: add to end
      onUpdateStructure([...formStructure, newField])
      onSelectField(formStructure.length)
      return
    }

    // Reorder within preview
    if (!activeId.startsWith('palette:') && !overId.startsWith('palette:')) {
      const ids = formStructure.map(f => f._id as string)
      const fromIndex = ids.indexOf(activeId)
      const toIndex = ids.indexOf(overId)

      if (fromIndex !== -1 && toIndex !== -1 && fromIndex !== toIndex) {
        const newStructure = arrayMove(formStructure, fromIndex, toIndex)
        onUpdateStructure(newStructure)
        onSelectField(toIndex)
      }
    }
  }

  const selectedField = selectedIndex !== null ? formStructure[selectedIndex] : null

  // Drop indicator component
  const DropIndicator = ({ index }: { index: number }) => (
    <div className="flex justify-center py-1">
      <div className="w-full h-0.5 bg-indigo-500 rounded-full shadow-sm animate-pulse" />
    </div>
  )

  return (
    <DndContext sensors={sensors} onDragStart={handleDragStart} onDragOver={handleDragOver} onDragEnd={handleDragEnd}>
      <div className="grid grid-cols-[160px_1fr_380px] gap-4 min-h-[60vh]">
        {/* Palette */}
        <FieldPalette onAddField={addField} />

        {/* Live Preview */}
        <div className="min-h-0">
          <div className="text-sm text-slate-700 mb-2">Preview</div>
          <div className="mb-3 rounded-lg border border-slate-200 bg-slate-50 p-3">
            <p className="text-sm font-medium text-slate-800">Responsive grid layout</p>
            <p className="text-xs text-slate-500">Forms always stack to one column on phones.</p>
            <div className="mt-3 grid grid-cols-2 gap-2">
              <label className="text-xs text-slate-600">
                Tablet columns
                <select
                  className="mt-1 w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-sm"
                  value={resolvedLayout.columns.md}
                  onChange={event =>
                    updateLayout({ columns: { ...resolvedLayout.columns, md: Number(event.target.value) } })
                  }
                >
                  {[1, 2, 3, 4].map(value => (
                    <option key={value} value={value}>
                      {value}
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-xs text-slate-600">
                Wide screen columns
                <select
                  className="mt-1 w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-sm"
                  value={resolvedLayout.columns.xl}
                  onChange={event =>
                    updateLayout({ columns: { ...resolvedLayout.columns, xl: Number(event.target.value) } })
                  }
                >
                  {[1, 2, 3, 4, 5, 6].map(value => (
                    <option key={value} value={value}>
                      {value}
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-xs text-slate-600">
                Spacing
                <select
                  className="mt-1 w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-sm"
                  value={resolvedLayout.gap}
                  onChange={event => updateLayout({ gap: event.target.value as FormLayoutGap })}
                >
                  <option value="compact">Compact</option>
                  <option value="normal">Normal</option>
                  <option value="spacious">Spacious</option>
                </select>
              </label>
              <label className="text-xs text-slate-600">
                Labels
                <select
                  className="mt-1 w-full rounded border border-slate-300 bg-white px-2 py-1.5 text-sm"
                  value={resolvedLayout.labelPosition}
                  onChange={event => updateLayout({ label_position: event.target.value as FormLabelPosition })}
                >
                  <option value="top">Above controls</option>
                  <option value="side">Beside controls</option>
                </select>
              </label>
            </div>
          </div>
          <div className="rounded-2xl border shadow-sm bg-white relative">
            <PreviewDroppable>
              <form className={`p-4 ${resolvedLayout.className}`} onSubmit={e => e.preventDefault()}>
                {formStructure.length === 0 && (
                  <div className="text-sm text-slate-500">No fields yet. Use the palette to add fields.</div>
                )}
                <SortableContext items={formStructure.map(f => f._id!)} strategy={verticalListSortingStrategy}>
                  {formStructure.map((field, index) => {
                    const placement = resolveFormElementLayout(
                      field.layout,
                      resolvedLayout,
                      field.type === 'header' || field.type === 'alert' || field.type === 'button'
                    )
                    return (
                      <React.Fragment key={field._id}>
                        {/* Show drop indicator before this field if needed */}
                        {dropIndicatorIndex === index && <DropIndicator index={index} />}
                        <FormFieldRenderer
                          field={field}
                          index={index}
                          isSelected={selectedIndex === index}
                          onSelect={() => onSelectField(index)}
                          onDelete={() => deleteField(index)}
                          className={placement.className}
                        />
                      </React.Fragment>
                    )
                  })}
                  {/* Show drop indicator at the end if needed */}
                  {dropIndicatorIndex === formStructure.length && <DropIndicator index={formStructure.length} />}
                </SortableContext>
              </form>
            </PreviewDroppable>
          </div>
        </div>

        {/* Properties panel */}
        <div>
          <div className="text-sm text-slate-700 mb-2">Field Properties</div>
          <FieldProperties
            parameters={parameters}
            field={selectedField}
            formLayout={formLayout}
            fieldIndex={selectedIndex}
            pages={pages}
            folders={folders}
            onUpdateField={updates => selectedIndex !== null && updateField(selectedIndex, updates)}
            onMoveField={direction => selectedIndex !== null && moveField(selectedIndex, direction)}
            onDeleteField={() => selectedIndex !== null && deleteField(selectedIndex)}
            loadSqlColumns={loadSqlColumns}
            formStructure={formStructure}
          />
        </div>
      </div>

      <DragOverlay>
        {activeId && activeId.startsWith('palette:') ? (
          <div className="w-48 text-left text-sm border rounded px-3 py-1.5 mb-1 bg-white shadow-lg">
            + {activeId.split(':')[1]}
          </div>
        ) : (
          activeId &&
          (() => {
            const field = formStructure.find(f => f._id === activeId)
            if (!field) return null
            return (
              <div className="w-full p-4 bg-white shadow-lg rounded border-2 border-blue-500">
                <div className="flex flex-col gap-1">
                  <label className="text-sm text-slate-700">
                    {field.label || field.name}
                    {field.required ? ' *' : ''}
                  </label>
                  <input
                    type={field.type === 'number' ? 'number' : 'text'}
                    className="border rounded px-3 py-2"
                    placeholder={field.placeholder || ''}
                    disabled
                  />
                </div>
              </div>
            )
          })()
        )}
      </DragOverlay>
    </DndContext>
  )
}
