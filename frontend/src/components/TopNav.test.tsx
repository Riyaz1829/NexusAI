import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { TopNav } from './TopNav'
import { analyst, mockApi, renderApp } from '../test/utils'
import type { User } from '../lib/types'

function setup(user: User = analyst, route = '/') {
  mockApi((p) => (p === '/auth/me' ? { body: user } : p === '/notifications' ? { body: [] } : undefined))
  return renderApp(<TopNav />, { user, route })
}

afterEach(() => vi.unstubAllGlobals())

describe('TopNav', () => {
  it('is a top header with the six primary sections in order', async () => {
    setup()
    const header = screen.getByRole('banner')
    const nav = within(header).getByRole('navigation', { name: 'Primary' })
    const labels = within(nav).getAllByRole('link').map((a) => a.textContent)
    expect(labels).toEqual(['Overview', 'Data Intelligence', 'Documents', 'ML Studio', 'AI Agents', 'Reports'])
    expect(screen.queryByRole('complementary')).toBeNull() // no sidebar
  })

  it('marks the current section and places About Us on the right', async () => {
    setup(analyst, '/ml')
    const nav = screen.getByRole('navigation', { name: 'Primary' })
    expect(within(nav).getByRole('link', { name: 'ML Studio' })).toHaveAttribute('aria-current', 'page')
    expect(within(nav).queryByRole('link', { name: 'About Us' })).toBeNull()
    expect(screen.getByRole('link', { name: 'About Us' })).toHaveAttribute('href', '/about')
  })

  it('opens the mobile menu, which also lists About Us, and closes it again', async () => {
    const u = userEvent.setup()
    setup()
    await u.click(screen.getByRole('button', { name: 'Open menu' }))
    const mobile = screen.getByRole('navigation', { name: 'Primary mobile' })
    expect(within(mobile).getAllByRole('link')).toHaveLength(7)
    expect(within(mobile).getByRole('link', { name: 'About Us' })).toBeInTheDocument()
    const toggle = screen.getByRole('button', { name: 'Close menu' })
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    await u.click(toggle)
    expect(screen.queryByRole('navigation', { name: 'Primary mobile' })).toBeNull()
  })

  it('shows Administration in the account menu only for admins', async () => {
    const u = userEvent.setup()
    setup()
    await u.click(await screen.findByRole('button', { name: /account menu/i }))
    expect(await screen.findByRole('button', { name: /profile/i })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /administration/i })).toBeNull()
  })

  it('offers Administration to an admin', async () => {
    const u = userEvent.setup()
    setup({ ...analyst, role: 'admin' })
    await u.click(await screen.findByRole('button', { name: /account menu/i }))
    expect(await screen.findByRole('button', { name: /administration/i })).toBeInTheDocument()
  })
})
