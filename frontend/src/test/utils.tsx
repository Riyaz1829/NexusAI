import type { ReactElement } from 'react'
import { render } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router'
import { vi } from 'vitest'
import { setToken } from '../lib/api'
import { AuthProvider } from '../lib/auth'
import type { User } from '../lib/types'

export const analyst: User = { id: 1, email: 'analyst@nexus.example', full_name: 'Test Analyst', role: 'analyst', is_active: true, viewer_of_id: null, created_at: '2026-12-01T10:00:00' }

type Handler = (path: string, init?: RequestInit) => { status?: number; body?: unknown } | undefined

/** Replace fetch with a router over /api/v1 paths. Unknown paths answer 404 with the API's error envelope. */
export function mockApi(handler: Handler) {
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input).replace('/api/v1', '')
    const r = handler(path, init) ?? { status: 404, body: { error: { code: 'not_found', message: `no mock for ${path}` } } }
    return new Response(r.body === undefined ? null : JSON.stringify(r.body), { status: r.status ?? 200, headers: { 'Content-Type': 'application/json' } })
  })
  vi.stubGlobal('fetch', fn)
  return fn
}

export function renderApp(ui: ReactElement, { route = '/', user = null as User | null, path = '*' } = {}) {
  setToken(user ? 'test-token' : null)
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[route]}>
        <AuthProvider>
          <Routes>
            <Route path={path} element={ui} />
            <Route path="/login" element={<div>login screen</div>} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}
