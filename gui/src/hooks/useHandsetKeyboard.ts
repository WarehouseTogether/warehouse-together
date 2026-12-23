import { useEffect, useCallback } from 'react'
import { HandsetUIState } from './useHandsetUI'

export type UseHandsetKeyboardProps = {
  enabled?: boolean
  uiState: HandsetUIState
  onSubmit: () => void
  onBack: () => void
  onButtonSelect: (option: string) => void
}

/**
 * Custom hook for managing handset keyboard shortcuts and interactions
 * Handles Enter, Backspace, and number key shortcuts for buttons
 */
export const useHandsetKeyboard = ({
  uiState,
  onSubmit,
  onBack,
  onButtonSelect,
  enabled = true,
}: UseHandsetKeyboardProps) => {
  const handleKeyDown = useCallback(
    (event: KeyboardEvent) => {
      if (!enabled || event.defaultPrevented || event.isComposing || event.ctrlKey || event.metaKey || event.altKey)
        return
      // Let focused controls activate normally; scanner input must never select a numbered option.
      const target = event.target as HTMLElement | null
      if (target?.closest('button, a, summary, select, textarea, [contenteditable="true"]')) return
      const editingInput = target?.tagName === 'INPUT'
      // Handle Enter key
      if (event.key === 'Enter') {
        event.preventDefault()

        if (uiState.showSubmit) {
          // Submit takes priority over option buttons when an input/submit prompt is active.
          onSubmit()
        } else if (uiState.buttonOptions.length === 1) {
          // If there's only one button, select it
          onButtonSelect(uiState.buttonOptions[0])
        }
        return
      }

      // Handle single-digit presses (0-9) for button selection
      if (/^\d$/.test(event.key) && uiState.showButtons && !editingInput && !uiState.showInput) {
        const digit = event.key
        const matchedOption = uiState.buttonOptions.find(option => option.trim().startsWith(`${digit}.`))

        if (matchedOption) {
          event.preventDefault()
          onButtonSelect(matchedOption)
        }
        return
      }

      // Handle backspace when text input is NOT visible (only buttons are showing)
      if (event.key === 'Backspace' && !uiState.showInput && uiState.showBack) {
        // Prevent default to avoid navigating back in the browser
        event.preventDefault()
        onBack()
        return
      }
    },
    [uiState, onSubmit, onBack, onButtonSelect, enabled]
  )

  useEffect(() => {
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [handleKeyDown])
}
