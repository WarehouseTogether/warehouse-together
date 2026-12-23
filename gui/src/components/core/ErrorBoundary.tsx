import React from 'react'

type Props = { children: React.ReactNode; resetKey?: string }
type State = { hasError: boolean; message?: string }

export class ErrorBoundary extends React.Component<Props, State> {
  constructor(props: Props) {
    super(props)
    this.state = { hasError: false }
  }
  static getDerivedStateFromError(error: any) {
    return { hasError: true, message: error?.message || 'Something went wrong' }
  }
  componentDidCatch(error: any) {
    // eslint-disable-next-line no-console
    console.error('ErrorBoundary caught:', error)
  }
  componentDidUpdate(previousProps: Props) {
    if (this.state.hasError && previousProps.resetKey !== this.props.resetKey) {
      this.setState({ hasError: false, message: undefined })
    }
  }
  render() {
    if (this.state.hasError) {
      return (
        <div role="alert" data-page-error="Unexpected error" className="p-4">
          <div className="bg-red-50 border border-red-200 rounded-lg p-4">
            <p className="text-red-800 font-medium">Unexpected error</p>
            <p data-error-message className="text-red-600 text-sm mt-1">
              {this.state.message}
            </p>
          </div>
        </div>
      )
    }
    return this.props.children
  }
}
