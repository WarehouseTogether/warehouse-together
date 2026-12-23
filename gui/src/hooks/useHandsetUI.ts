import { useState, useCallback, useEffect, useRef } from 'react'
import { HandsetHtmlInputType, HandsetInputMode, HandsetInputRequest, HandsetInputType } from './useHandsetSocket'

export type HandsetUIState = {
  requestId?: string
  showInput: boolean
  showSubmit: boolean
  showButtons: boolean
  showBack: boolean
  inputValue: string
  inputSuffix: string
  inputType: HandsetHtmlInputType
  inputMode: HandsetInputMode
  buttonOptions: string[]
}

export type UseHandsetUIReturn = {
  uiState: HandsetUIState
  updateFromRequest: (request: HandsetInputRequest | null) => void
  setInputValue: (value: string) => void
  clearInput: () => void
  focusInput: () => void
  inputRef: React.RefObject<HTMLInputElement>
}

/**
 * Custom hook for managing handset UI state and interactions
 * Handles input visibility, button states, and user interactions
 */
export const useHandsetUI = (): UseHandsetUIReturn => {
  const [uiState, setUIState] = useState<HandsetUIState>({
    showInput: false,
    showSubmit: false,
    showButtons: false,
    showBack: false,
    inputValue: '',
    inputSuffix: '',
    inputType: 'text',
    inputMode: 'text',
    buttonOptions: [],
  })

  const inputRef = useRef<HTMLInputElement>(null)

  const updateFromRequest = useCallback((request: HandsetInputRequest | null) => {
    if (!request) {
      setUIState(prev => ({
        ...prev,
        requestId: undefined,
        showInput: false,
        showSubmit: false,
        showButtons: false,
        showBack: false,
        inputSuffix: '',
        inputType: 'text',
        inputMode: 'text',
        buttonOptions: [],
      }))
      return
    }

    const { type, options = [] } = request
    const inputSuffix = request.input_suffix ?? request.inputSuffix ?? ''
    const inputType = request.input_type ?? request.inputType ?? 'text'
    const inputMode = request.input_mode ?? request.inputMode ?? 'text'
    const hasBackOption = options.some(opt => opt.toLowerCase() === 'back')
    const buttonOptionsWithoutBack = options.filter(opt => opt.toLowerCase() !== 'back')

    setUIState(prev => ({
      ...prev,
      requestId: request.request_id,
      showInput: type === 'input',
      showSubmit: type === 'input' || (type === 'alert' && options.length === 0),
      showButtons: type === 'buttons' || options.length > 0,
      showBack: hasBackOption,
      buttonOptions: buttonOptionsWithoutBack,
      inputSuffix: type === 'input' ? inputSuffix : '',
      inputType: type === 'input' ? inputType : 'text',
      inputMode: type === 'input' ? inputMode : 'text',
      inputValue: '', // Clear input on new request
    }))

    // Auto-focus input when it becomes visible
    if (type === 'input') {
      setTimeout(() => {
        inputRef.current?.focus()
      }, 100)
    }
  }, [])

  const setInputValue = useCallback((value: string) => {
    setUIState(prev => ({ ...prev, inputValue: value }))
  }, [])

  const clearInput = useCallback(() => {
    setUIState(prev => ({ ...prev, inputValue: '' }))
  }, [])

  const focusInput = useCallback(() => {
    inputRef.current?.focus()
  }, [])

  return {
    uiState,
    updateFromRequest,
    setInputValue,
    clearInput,
    focusInput,
    inputRef,
  }
}
