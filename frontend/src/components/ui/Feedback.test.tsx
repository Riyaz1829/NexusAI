import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { Status } from './Feedback'

describe('Status', () => {
  it('pairs a known state with a label and an icon, never colour alone', () => {
    const { container } = render(<Status value="awaiting_approval" />)
    expect(screen.getByText('Awaiting approval')).toBeInTheDocument()
    expect(container.querySelector('svg')).not.toBeNull()
  })
  it('humanises unknown states', () => {
    render(<Status value="some_new_state" />)
    expect(screen.getByText('some new state')).toBeInTheDocument()
  })
})
