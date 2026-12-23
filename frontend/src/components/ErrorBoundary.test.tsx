import { afterEach, describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { ErrorBoundary } from './ErrorBoundary'

function Bomb({ explode }: { explode: boolean }) {
  if (explode) throw new Error('boom')
  return <p>page content</p>
}

function Harness() {
  const [explode, setExplode] = useState(true)
  return (
    <>
      <button onClick={() => setExplode(false)}>fix</button>
      <ErrorBoundary><Bomb explode={explode} /></ErrorBoundary>
    </>
  )
}

afterEach(() => vi.restoreAllMocks())

describe('ErrorBoundary', () => {
  it('contains a crash, explains it, and recovers on retry', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    const u = userEvent.setup()
    render(<Harness />)
    expect(screen.getByRole('alert')).toHaveTextContent('This page stopped working')
    expect(screen.getByText('boom')).toBeInTheDocument()
    await u.click(screen.getByRole('button', { name: 'fix' }))
    await u.click(screen.getByRole('button', { name: 'Try again' }))
    expect(screen.getByText('page content')).toBeInTheDocument()
  })
})
