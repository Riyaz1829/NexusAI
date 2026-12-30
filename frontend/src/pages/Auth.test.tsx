import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ForgotPasswordPage, LoginPage, RegisterPage, ResetPasswordPage } from './Auth'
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

describe('password fields', () => {
  it('show and hide the typed password with a keyboard-reachable toggle', async () => {
    const u = userEvent.setup()
    mockApi(() => undefined)
    renderApp(<LoginPage />, { route: '/signin' })
    const input = screen.getByLabelText('Password')
    await u.type(input, 'secret-value')
    expect(input).toHaveAttribute('type', 'password')
    const toggle = screen.getByRole('button', { name: 'Show password' })
    expect(toggle).toHaveAttribute('aria-pressed', 'false')
    await u.click(toggle)
    expect(input).toHaveAttribute('type', 'text')
    expect(input).toHaveValue('secret-value')
    const hide = screen.getByRole('button', { name: 'Hide password' })
    expect(hide).toHaveAttribute('aria-pressed', 'true')
    hide.focus()
    await u.keyboard('{Enter}')
    expect(input).toHaveAttribute('type', 'password')
  })

  it('links to password reset from the sign-in form', () => {
    mockApi(() => undefined)
    renderApp(<LoginPage />, { route: '/signin' })
    expect(screen.getByRole('link', { name: 'Forgot password?' })).toHaveAttribute('href', '/forgot-password')
  })
})

describe('ForgotPasswordPage', () => {
  it('sends the address and shows the neutral confirmation', async () => {
    const u = userEvent.setup()
    const detail = 'If an account uses that address, we have sent it a link to reset the password.'
    const fetch = mockApi((p) => (p === '/auth/forgot-password' ? { status: 202, body: { detail } } : undefined))
    renderApp(<ForgotPasswordPage />, { route: '/forgot-password' })
    await u.click(screen.getByRole('button', { name: 'Send reset link' }))
    expect(screen.getByText('Enter a valid email address')).toBeInTheDocument()
    await u.type(screen.getByLabelText('Email'), 'someone@nexus.example')
    await u.click(screen.getByRole('button', { name: 'Send reset link' }))
    expect(await screen.findByText(detail)).toBeInTheDocument()
    const call = fetch.mock.calls.find(([url]) => String(url).endsWith('/auth/forgot-password'))
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({ email: 'someone@nexus.example' })
  })
})

describe('ResetPasswordPage', () => {
  afterEach(() => window.history.replaceState(null, '', '/'))

  it('reads the token from the link, removes it from the address bar and saves the new password', async () => {
    const u = userEvent.setup()
    window.history.replaceState(null, '', '/reset-password#token=tok_abcdefghijklmnopqrstuvwxyz')
    const fetch = mockApi((p) => (p === '/auth/reset-password' ? { status: 204 } : undefined))
    renderApp(<ResetPasswordPage />, { route: '/reset-password' })
    expect(window.location.hash).toBe('')
    await u.type(screen.getByLabelText('New password'), 'a-new-password-1')
    await u.type(screen.getByLabelText('Confirm new password'), 'a-new-password-1')
    await u.click(screen.getByRole('button', { name: 'Save new password' }))
    expect(await screen.findByRole('heading', { name: 'Password changed' })).toBeInTheDocument()
    const call = fetch.mock.calls.find(([url]) => String(url).endsWith('/auth/reset-password'))
    expect(JSON.parse(String(call?.[1]?.body))).toEqual({ token: 'tok_abcdefghijklmnopqrstuvwxyz', new_password: 'a-new-password-1' })
  })

  it('explains an expired link', async () => {
    const u = userEvent.setup()
    window.history.replaceState(null, '', '/reset-password#token=tok_abcdefghijklmnopqrstuvwxyz')
    mockApi((p) => (p === '/auth/reset-password'
      ? { status: 422, body: { error: { code: 'invalid_reset_token', message: 'this reset link is invalid or has expired; request a new one' } } }
      : undefined))
    renderApp(<ResetPasswordPage />, { route: '/reset-password' })
    await u.type(screen.getByLabelText('New password'), 'a-new-password-1')
    await u.type(screen.getByLabelText('Confirm new password'), 'a-new-password-1')
    await u.click(screen.getByRole('button', { name: 'Save new password' }))
    expect(await screen.findByText(/invalid or has expired/)).toBeInTheDocument()
  })

  it('asks for a new link when opened without a token', () => {
    mockApi(() => undefined)
    renderApp(<ResetPasswordPage />, { route: '/reset-password' })
    expect(screen.getByRole('heading', { name: 'Reset link missing' })).toBeInTheDocument()
  })
})
