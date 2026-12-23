import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { LoginPage, RegisterPage } from './Auth'
import { mockApi, renderApp } from '../test/utils'

afterEach(() => vi.unstubAllGlobals())

describe('LoginPage', () => {
  it('validates fields before calling the API', async () => {
    const u = userEvent.setup()
    const fetch = mockApi(() => undefined)
    renderApp(<LoginPage />, { route: '/signin' })
    await u.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(screen.getByText('Enter a valid email address')).toBeInTheDocument()
    expect(screen.getByText('Enter your password')).toBeInTheDocument()
    expect(screen.getByLabelText('Email')).toHaveAttribute('aria-invalid', 'true')
    expect(fetch).not.toHaveBeenCalled()
  })

  it('shows the server message when sign-in is refused', async () => {
    const u = userEvent.setup()
    mockApi((p) => (p === '/auth/login' ? { status: 401, body: { error: { code: 'unauthorized', message: 'Invalid email or password' } } } : undefined))
    renderApp(<LoginPage />, { route: '/signin' })
    await u.type(screen.getByLabelText('Email'), 'someone@nexus.example')
    await u.type(screen.getByLabelText('Password'), 'wrong-password')
    await u.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByText('Invalid email or password')).toBeInTheDocument()
    expect(screen.getByText('Sign-in failed')).toBeInTheDocument()
  })
})

describe('RegisterPage', () => {
  it('requires a 10-character password and a matching confirmation', async () => {
    const u = userEvent.setup()
    const fetch = mockApi(() => undefined)
    renderApp(<RegisterPage />, { route: '/signup' })
    await u.type(screen.getByLabelText(/^Email/), 'new@nexus.example')
    await u.type(screen.getByLabelText(/^Password/), 'short')
    await u.type(screen.getByLabelText(/^Confirm password/), 'different')
    await u.click(screen.getByRole('button', { name: 'Create account' }))
    expect(screen.getByText('Use at least 10 characters')).toBeInTheDocument()
    expect(screen.getByText('Passwords do not match')).toBeInTheDocument()
    expect(fetch).not.toHaveBeenCalled()
  })
})
