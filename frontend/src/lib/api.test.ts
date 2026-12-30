import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, api, apiBase, errorMessage, setToken, setUnauthorizedHandler } from './api'
import { mockApi } from '../test/utils'

afterEach(() => {
  vi.unstubAllGlobals()
  setToken(null)
  setUnauthorizedHandler(null)
})

describe('api()', () => {
  it('sends the bearer token and JSON body', async () => {
    const fetch = mockApi(() => ({ body: { ok: true } }))
    setToken('abc')
    await api('/things', { body: { a: 1 } })
    const [url, init] = fetch.mock.calls[0]!
    expect(url).toBe('/api/v1/things')
    expect(init?.method).toBe('POST')
    expect((init?.headers as Record<string, string>).Authorization).toBe('Bearer abc')
    expect(init?.body).toBe('{"a":1}')
  })

  it('parses the error envelope into ApiError', async () => {
    mockApi(() => ({ status: 403, body: { error: { code: 'forbidden', message: 'Not allowed', request_id: 'req-1' } } }))
    const err = await api('/x').catch((e: unknown) => e)
    expect(err).toBeInstanceOf(ApiError)
    expect(err).toMatchObject({ status: 403, code: 'forbidden', message: 'Not allowed', requestId: 'req-1' })
  })

  it('reports an unreachable server as a network error', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('Failed to fetch') }))
    const err = await api('/x').catch((e: unknown) => e)
    expect(err).toMatchObject({ status: 0, code: 'network' })
  })

  it('calls the unauthorized handler on 401 when signed in', async () => {
    mockApi(() => ({ status: 401, body: { error: { code: 'unauthorized', message: 'expired' } } }))
    const handler = vi.fn()
    setUnauthorizedHandler(handler)
    setToken('stale')
    await api('/datasets').catch(() => undefined)
    expect(handler).toHaveBeenCalledOnce()
  })
})

describe('errorMessage()', () => {
  it('names the field of a validation error', () => {
    expect(errorMessage(new ApiError(422, 'validation_error', 'Invalid', [{ loc: ['body', 'target'], msg: 'Field required' }]))).toBe('target: Field required')
  })
  it('explains rate limiting', () => {
    expect(errorMessage(new ApiError(429, 'rate_limited', 'x'))).toMatch(/too many requests/i)
  })
})

describe('apiBase()', () => {
  it('stays same-origin when VITE_API_URL is unset (Vite proxy, Docker nginx)', () => {
    expect(apiBase(undefined)).toBe('/api/v1')
    expect(apiBase('')).toBe('/api/v1')
  })

  it('points at another origin for split hosting and tolerates common variants', () => {
    expect(apiBase('https://nexusai-api.onrender.com')).toBe('https://nexusai-api.onrender.com/api/v1')
    expect(apiBase('https://nexusai-api.onrender.com/')).toBe('https://nexusai-api.onrender.com/api/v1')
    expect(apiBase(' https://nexusai-api.onrender.com/api/v1/ ')).toBe('https://nexusai-api.onrender.com/api/v1')
  })
})
