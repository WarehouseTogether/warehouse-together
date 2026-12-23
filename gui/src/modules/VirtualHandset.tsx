import React, { useState, useRef, useCallback } from 'react'
import { X, Minus, Maximize2, Minimize2 } from 'lucide-react'
import HandsetTerminal from './HandsetTerminal'

type VirtualHandsetProps = {
  position: { x: number; y: number }
  onPositionChange: (position: { x: number; y: number }) => void
  size: { width: number; height: number }
  onSizeChange: (size: { width: number; height: number }) => void
  minimized: boolean
  onMinimizedChange: (minimized: boolean) => void
  onClose: () => void
  pendingInstallId?: number | null
  onInstallStarted?: () => void
}

export default function VirtualHandset({
  position,
  onPositionChange,
  size,
  onSizeChange,
  minimized,
  onMinimizedChange,
  onClose,
  pendingInstallId,
  onInstallStarted,
}: VirtualHandsetProps) {
  const [isDragging, setIsDragging] = useState(false)
  const [dragOffset, setDragOffset] = useState({ x: 0, y: 0 })
  const [isResizing, setIsResizing] = useState(false)
  const [resizeDirection, setResizeDirection] = useState<string>('')
  const [resizeStartPos, setResizeStartPos] = useState({ x: 0, y: 0 })
  const [resizeStartSize, setResizeStartSize] = useState({ width: 0, height: 0 })
  const [resizeStartWindowPos, setResizeStartWindowPos] = useState({ x: 0, y: 0 })
  const windowRef = useRef<HTMLDivElement>(null)

  // Use refs to keep track of latest props to avoid unnecessary re-renders of handlers
  const propsRef = useRef({ position, size, minimized })
  React.useEffect(() => {
    propsRef.current = { position, size, minimized }
  }, [position, size, minimized])

  const handleMouseDown = useCallback((e: React.MouseEvent) => {
    if (e.button !== 0) return // Only handle left mouse button

    const rect = windowRef.current?.getBoundingClientRect()
    if (!rect) return

    setIsDragging(true)
    setDragOffset({
      x: e.clientX - rect.left,
      y: e.clientY - rect.top,
    })
    e.preventDefault()
  }, [])

  const handleMouseMove = useCallback(
    (e: MouseEvent) => {
      const { position: currentPos, size: currentSize, minimized: isMinimized } = propsRef.current

      if (isDragging) {
        const newX = e.clientX - dragOffset.x
        const newY = e.clientY - dragOffset.y

        // Keep window within viewport bounds
        const maxX = window.innerWidth - currentSize.width
        const maxY = window.innerHeight - (isMinimized ? 60 : currentSize.height)

        onPositionChange({
          x: Math.max(0, Math.min(newX, maxX)),
          y: Math.max(0, Math.min(newY, maxY)),
        })
      } else if (isResizing) {
        const deltaX = e.clientX - resizeStartPos.x
        const deltaY = e.clientY - resizeStartPos.y

        let newWidth = resizeStartSize.width
        let newHeight = resizeStartSize.height
        let newX = resizeStartWindowPos.x
        let newY = resizeStartWindowPos.y

        // Handle different resize directions
        if (resizeDirection.includes('right')) {
          newWidth = Math.max(300, resizeStartSize.width + deltaX)
        }
        if (resizeDirection.includes('left')) {
          newWidth = Math.max(300, resizeStartSize.width - deltaX)
          newX = resizeStartWindowPos.x + (resizeStartSize.width - newWidth)
        }
        if (resizeDirection.includes('bottom')) {
          newHeight = Math.max(200, resizeStartSize.height + deltaY)
        }
        if (resizeDirection.includes('top')) {
          newHeight = Math.max(200, resizeStartSize.height - deltaY)
          newY = resizeStartWindowPos.y + (resizeStartSize.height - newHeight)
        }

        // Keep within viewport bounds
        // Constrain right/bottom
        newWidth = Math.min(newWidth, window.innerWidth - newX)
        newHeight = Math.min(newHeight, window.innerHeight - newY)

        // Constrain left/top
        if (newX < 0) {
          newWidth += newX // Reduce width by the amount we're over
          newX = 0
          if (newWidth < 300) {
            newX = resizeStartWindowPos.x + (resizeStartSize.width - 300)
            newWidth = 300
          }
        }
        if (newY < 0) {
          newHeight += newY // Reduce height by the amount we're over
          newY = 0
          if (newHeight < 200) {
            newY = resizeStartWindowPos.y + (resizeStartSize.height - 200)
            newHeight = 200
          }
        }

        onSizeChange({ width: newWidth, height: newHeight })
        if (newX !== currentPos.x || newY !== currentPos.y) {
          onPositionChange({ x: newX, y: newY })
        }
      }
    },
    [
      isDragging,
      dragOffset,
      isResizing,
      resizeDirection,
      resizeStartPos,
      resizeStartSize,
      resizeStartWindowPos,
      onPositionChange,
      onSizeChange,
    ]
  )

  const handleMouseUp = useCallback(() => {
    setIsDragging(false)
    setIsResizing(false)
    setResizeDirection('')
  }, [])

  const handleResizeStart = useCallback(
    (e: React.MouseEvent, direction: string) => {
      e.preventDefault()
      e.stopPropagation()

      setIsResizing(true)
      setResizeDirection(direction)
      setResizeStartPos({ x: e.clientX, y: e.clientY })
      setResizeStartSize({ width: size.width, height: size.height })
      setResizeStartWindowPos({ x: position.x, y: position.y })
    },
    [size, position]
  )

  // Attach global mouse events for dragging and resizing
  React.useEffect(() => {
    if (isDragging || isResizing) {
      document.addEventListener('mousemove', handleMouseMove)
      document.addEventListener('mouseup', handleMouseUp)
      return () => {
        document.removeEventListener('mousemove', handleMouseMove)
        document.removeEventListener('mouseup', handleMouseUp)
      }
    }
  }, [isDragging, isResizing, handleMouseMove, handleMouseUp])

  return (
    <div
      ref={windowRef}
      className={`fixed bg-white shadow-2xl rounded-lg border border-slate-200 z-50 ${
        isDragging || isResizing ? 'shadow-3xl' : 'transition-all duration-200'
      }`}
      style={{
        left: position.x,
        top: position.y,
        width: size.width,
        height: minimized ? '60px' : size.height,
        cursor: isDragging ? 'grabbing' : 'default',
        // Disable transitions entirely while dragging or resizing
        transition: isDragging || isResizing ? 'none' : undefined,
      }}
    >
      {/* Title Bar */}
      <div
        className={`flex items-center justify-between px-4 py-3 bg-slate-800 text-white rounded-t-lg border-b ${
          minimized ? 'rounded-b-lg' : ''
        }`}
        onMouseDown={handleMouseDown}
        style={{ cursor: isDragging ? 'grabbing' : 'grab' }}
      >
        <h3 className="text-sm font-medium">Virtual Handset</h3>
        <div className="flex items-center gap-1">
          <button
            onClick={() => onMinimizedChange(!minimized)}
            className="p-1 hover:bg-slate-700 rounded transition-colors"
            title={minimized ? 'Maximize' : 'Minimize'}
          >
            {minimized ? <Maximize2 className="h-4 w-4" /> : <Minus className="h-4 w-4" />}
          </button>
          <button onClick={onClose} className="p-1 hover:bg-red-600 rounded transition-colors" title="Close">
            <X className="h-4 w-4" />
          </button>
        </div>
      </div>

      {/* Content */}
      {!minimized && (
        <div className="h-[calc(100%-60px)] overflow-hidden">
          <HandsetTerminal className="h-full" pendingInstallId={pendingInstallId} onInstallStarted={onInstallStarted} />
        </div>
      )}

      {/* Resize Handles */}
      {!minimized && (
        <>
          {/* Corner handles */}
          <div
            className="absolute bottom-0 right-0 w-3 h-3 cursor-nw-resize"
            onMouseDown={e => handleResizeStart(e, 'bottom-right')}
          />
          <div
            className="absolute bottom-0 left-0 w-3 h-3 cursor-ne-resize"
            onMouseDown={e => handleResizeStart(e, 'bottom-left')}
          />
          <div
            className="absolute top-0 right-0 w-3 h-3 cursor-sw-resize"
            onMouseDown={e => handleResizeStart(e, 'top-right')}
          />
          <div
            className="absolute top-0 left-0 w-3 h-3 cursor-se-resize"
            onMouseDown={e => handleResizeStart(e, 'top-left')}
          />

          {/* Edge handles */}
          <div
            className="absolute bottom-0 left-3 right-3 h-1 cursor-s-resize"
            onMouseDown={e => handleResizeStart(e, 'bottom')}
          />
          <div
            className="absolute top-0 left-3 right-3 h-1 cursor-n-resize"
            onMouseDown={e => handleResizeStart(e, 'top')}
          />
          <div
            className="absolute left-0 top-3 bottom-3 w-1 cursor-w-resize"
            onMouseDown={e => handleResizeStart(e, 'left')}
          />
          <div
            className="absolute right-0 top-3 bottom-3 w-1 cursor-e-resize"
            onMouseDown={e => handleResizeStart(e, 'right')}
          />
        </>
      )}
    </div>
  )
}
