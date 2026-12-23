import React, { ReactNode } from 'react'
import { X } from 'lucide-react'
import { DialogOverlay, DialogPanel } from './DialogOverlay'

interface ModalProps {
  isOpen: boolean
  onClose: () => void
  title?: string
  subtitle?: string
  children: ReactNode
  footer?: ReactNode
  maxWidth?: string // e.g. "max-w-2xl" or "max-w-4xl"
  className?: string
  maxHeight?: string // e.g. "max-h-[90vh]"
  dismissible?: boolean
}

function cls(...a: Array<string | false | null | undefined>) {
  return a.filter(Boolean).join(' ')
}

export function Modal({
  isOpen,
  onClose,
  title,
  subtitle,
  children,
  footer,
  maxWidth = 'max-w-2xl',
  maxHeight = 'max-h-[90vh]',
  className = '',
  dismissible = true,
}: ModalProps) {
  if (!isOpen) return null

  return (
    <DialogOverlay label={title || 'Dialog'} onClose={onClose} dismissible={dismissible}>
      {/* Modal Container */}
      <DialogPanel
        className={cls(
          'bg-white rounded-2xl shadow-2xl w-full overflow-hidden flex flex-col',
          maxWidth,
          maxHeight,
          className
        )}
      >
        {/* Header */}
        <div className="px-6 py-4 border-b flex items-center justify-between bg-white flex-shrink-0">
          <div className="min-w-0">
            {title && <h3 className="text-xl font-bold text-slate-800 truncate">{title}</h3>}
            {subtitle && <p className="text-sm text-slate-500 truncate mt-0.5">{subtitle}</p>}
          </div>
          {dismissible && (
            <button
              onClick={onClose}
              className="p-2 hover:bg-slate-100 rounded-xl transition-colors text-slate-400 hover:text-slate-600 ml-4 flex-shrink-0"
              aria-label="Close modal"
            >
              <X className="h-5 w-5" />
            </button>
          )}
        </div>

        {/* Content */}
        <div className="p-6 overflow-y-auto flex-1 bg-white min-h-0">{children}</div>

        {/* Footer */}
        {footer && (
          <div className="px-6 py-4 border-t bg-slate-50 flex items-center justify-end gap-3 flex-shrink-0">
            {footer}
          </div>
        )}
      </DialogPanel>
    </DialogOverlay>
  )
}
