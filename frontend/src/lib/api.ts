/** Typed fetch wrapper for the NexusAI REST API (/api/v1). The JWT lives in sessionStorage only. */

/**
 * Where the API lives. Unset (local dev with the Vite proxy, Docker with nginx): same origin, `/api/v1`.
 * Set VITE_API_URL at build time when the API is on another origin, e.g. `https://nexusai-api.onrender.com`
 * (a trailing slash or `/api/v1` suffix is tolerated).
 */
export function apiBase(origin: string | undefined = import.meta.env.VITE_API_URL): string {
  const root = (origin ?? '').trim().replace(/\/+$/, '').replace(/\/api\/v1$/, '')
  return `${root}/api/v1`
}
const BASE = apiBase()
const TOKEN_KEY = 'nexus.token'

export class ApiError extends Error {
  status: number
  code: string
  details: unknown
  requestId?: string
  constructor(status: number, code: string, message: string, details?: unknown, requestId?: string) {
    super(message)
    this.status = status
    this.code = code
    this.details = details
    this.requestId = requestId
  }
}

let token: string | null = typeof sessionStorage !== 'undefined' ? sessionStorage.getItem(TOKEN_KEY) : null
let onUnauthorized: (() => void) | null = null

export function setToken(t: string | null) {
  token = t
  if (t) sessionStorage.setItem(TOKEN_KEY, t)
  else sessionStorage.removeItem(TOKEN_KEY)
}
export const getToken = () => token
export function setUnauthorizedHandler(fn: (() => void) | null) {
  onUnauthorized = fn
}

type Opts = { method?: string; body?: unknown; form?: FormData; signal?: AbortSignal; raw?: boolean }

export async function api<T = unknown>(path: string, opts: Opts = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (token) headers.Authorization = `Bearer ${token}`
  let body: BodyInit | undefined
  if (opts.form) body = opts.form
  else if (opts.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(opts.body)
  }
  let res: Response
  try {
    res = await fetch(BASE + path, { method: opts.method ?? (body ? 'POST' : 'GET'), headers, body, signal: opts.signal })
  } catch (e) {
    if ((e as Error).name === 'AbortError') throw e
    throw new ApiError(0, 'network', 'Cannot reach the NexusAI server. Check that the backend is running.')
  }
  if (res.status === 401 && token && !path.startsWith('/auth/login')) onUnauthorized?.()
  if (!res.ok) {
    let code = 'http_' + res.status
    let message = res.statusText || 'Request failed'
    let details: unknown
    let requestId = res.headers.get('X-Request-ID') ?? undefined
    try {
      const j = await res.json()
      const e = j.error ?? j
      code = e.code ?? code
      message = e.message ?? (typeof j.detail === 'string' ? j.detail : message)
      details = e.details
      requestId = e.request_id ?? requestId
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, code, message, details, requestId)
  }
  if (opts.raw) return res as unknown as T
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

/** Download an authenticated file (dataset export, report PDF) without exposing the token in a URL. */
export async function download(path: string, fallbackName: string) {
  const res = await api<Response>(path, { raw: true })
  const blob = await res.blob()
  const cd = res.headers.get('Content-Disposition') ?? ''
  const m = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd)
  const name = m ? decodeURIComponent(m[1]) : fallbackName
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

/** Fetch an authenticated file as an object URL (e.g. a PDF shown in the page viewer). */
export async function objectUrl(path: string): Promise<string> {
  const res = await api<Response>(path, { raw: true })
  return URL.createObjectURL(await res.blob())
}

export function errorMessage(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 422 && Array.isArray(e.details) && e.details.length) {
      const d = e.details[0] as { loc?: unknown[]; msg?: string }
      const field = Array.isArray(d.loc) ? d.loc.filter((x) => x !== 'body').join('.') : ''
      return field ? `${field}: ${d.msg}` : (d.msg ?? e.message)
    }
    if (e.status === 429) return 'Too many requests. Wait a moment and try again.'
    return e.message
  }
  return e instanceof Error ? e.message : 'Something went wrong'
}
