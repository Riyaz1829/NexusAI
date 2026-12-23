import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api, getToken, setToken, setUnauthorizedHandler } from './api'
import type { Role, TokenOut, User } from './types'

interface AuthState {
  user: User | null
  loading: boolean
  login: (email: string, password: string) => Promise<void>
  register: (email: string, password: string, fullName: string) => Promise<void>
  logout: () => void
  refresh: () => Promise<void>
  can: (what: 'write' | 'admin') => boolean
}

const Ctx = createContext<AuthState | null>(null)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(!!getToken())
  const qc = useQueryClient()

  const logout = useCallback(() => {
    setToken(null)
    setUser(null)
    qc.clear()
  }, [qc])

  const refresh = useCallback(async () => {
    if (!getToken()) return
    try {
      setUser(await api<User>('/auth/me'))
    } catch {
      logout()
    } finally {
      setLoading(false)
    }
  }, [logout])

  useEffect(() => {
    setUnauthorizedHandler(logout)
    void refresh()
    return () => setUnauthorizedHandler(null)
  }, [logout, refresh])

  const accept = (t: TokenOut) => {
    setToken(t.access_token)
    setUser(t.user)
  }
  const value = useMemo<AuthState>(
    () => ({
      user,
      loading,
      login: async (email, password) => accept(await api<TokenOut>('/auth/login', { body: { email, password } })),
      register: async (email, password, full_name) =>
        accept(await api<TokenOut>('/auth/register', { body: { email, password, full_name } })),
      logout,
      refresh,
      can: (what) => {
        const r: Role | undefined = user?.role
        return what === 'admin' ? r === 'admin' : r === 'admin' || r === 'analyst'
      },
    }),
    [user, loading, logout, refresh],
  )
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useAuth(): AuthState {
  const v = useContext(Ctx)
  if (!v) throw new Error('useAuth outside AuthProvider')
  return v
}
