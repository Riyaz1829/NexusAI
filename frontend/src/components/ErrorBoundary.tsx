import { Component, type ErrorInfo, type ReactNode } from 'react'
import { Button } from './ui/Button'

/** Keeps a rendering failure inside the page area: the top navigation stays usable and the page can be retried. */
export class ErrorBoundary extends Component<{ children: ReactNode; resetKey?: string }, { error: Error | null }> {
  state: { error: Error | null } = { error: null }

  static getDerivedStateFromError(error: Error) {
    return { error }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('page crashed', error, info.componentStack)
  }

  componentDidUpdate(prev: { resetKey?: string }) {
    if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null })
  }

  render() {
    if (!this.state.error) return this.props.children
    return (
      <div role="alert" className="max-w-xl border-l-2 border-bad py-2 pl-4">
        <h2 className="display text-[22px] text-ink">This page stopped working</h2>
        <p className="mt-2 text-[14px] text-ink-2">
          Something went wrong while showing this page. Your data is safe; the error has been logged in the browser console.
        </p>
        <p className="mt-1 font-mono text-[12px] text-ink-3">{this.state.error.message}</p>
        <Button className="mt-4" onClick={() => this.setState({ error: null })}>Try again</Button>
      </div>
    )
  }
}
