import React, { useEffect, useRef, useState } from 'react'

type DraggableListProps<T> = {
  items: T[]
  getId: (item: T) => string | number
  renderItem: (item: T, isDragging: boolean) => React.ReactNode
  onReorder: (ordered: T[]) => void
  onDragStartItem?: (item: T, event: React.DragEvent) => void
  onDragEndItem?: (item: T, event: React.DragEvent) => void
}

export default function DraggableList<T>({
  items,
  getId,
  renderItem,
  onReorder,
  onDragStartItem,
  onDragEndItem,
}: DraggableListProps<T>) {
  const [local, setLocal] = useState(items)
  const localRef = useRef(items)
  const isDragging = useRef(false)
  useEffect(() => {
    if (isDragging.current) return
    setLocal(items)
    localRef.current = items
  }, [items])
  const dragIndex = useRef<number | null>(null)

  const onDragStart = (item: T, index: number) => (e: React.DragEvent) => {
    isDragging.current = true
    dragIndex.current = index
    e.dataTransfer.effectAllowed = 'move'
    onDragStartItem?.(item, e)
  }

  const onDragOver = (index: number) => (e: React.DragEvent) => {
    e.preventDefault()
    if (dragIndex.current === null || dragIndex.current === index) return
    const next = [...local]
    const [moved] = next.splice(dragIndex.current, 1)
    next.splice(index, 0, moved)
    dragIndex.current = index
    localRef.current = next
    setLocal(next)
  }

  const onDrop = () => {
    onReorder(localRef.current)
    isDragging.current = false
    dragIndex.current = null
  }

  return (
    <div>
      {local.map((item, index) => (
        <div
          key={String(getId(item))}
          draggable
          onDragStart={onDragStart(item, index)}
          onDragOver={onDragOver(index)}
          onDrop={onDrop}
          onDragEnd={e => {
            isDragging.current = false
            dragIndex.current = null
            onDragEndItem?.(item, e)
          }}
        >
          {renderItem(item, dragIndex.current === index)}
        </div>
      ))}
    </div>
  )
}
