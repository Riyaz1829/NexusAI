import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ChartFrame } from './ChartFrame'

describe('ChartFrame', () => {
  it('switches between the chart and a table of the same data', async () => {
    const u = userEvent.setup()
    render(
      <ChartFrame title="Missing values" table={{ columns: ['Column', '% missing'], rows: [['age', 4.5], ['income', 12]] }}>
        <div>chart body</div>
      </ChartFrame>,
    )
    expect(screen.getByText('chart body')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Chart view' })).toHaveAttribute('aria-pressed', 'true')
    await u.click(screen.getByRole('button', { name: 'Table view' }))
    expect(screen.queryByText('chart body')).toBeNull()
    expect(screen.getByRole('columnheader', { name: '% missing' })).toBeInTheDocument()
    expect(screen.getByRole('cell', { name: 'income' })).toBeInTheDocument()
  })
})
