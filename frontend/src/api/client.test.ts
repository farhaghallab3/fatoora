import { AxiosError, type AxiosResponse, type InternalAxiosRequestConfig } from 'axios'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { orgStore, tokens } from '../lib/storage'
import { api, setAuthFailureHandler } from './client'

interface Call {
  url: string
  method: string
  authorization?: string
  org?: string
  lang?: string
  body: unknown
}
type Reply = { status: number; data?: unknown }
type Handler = (call: Call) => Reply

const originalAdapter = api.defaults.adapter
let calls: Call[] = []

/** Replace the network with a function; non-2xx replies reject exactly like axios does. */
function mockNetwork(handler: Handler) {
  calls = []
  api.defaults.adapter = async (config: InternalAxiosRequestConfig) => {
    const call: Call = {
      url: String(config.url),
      method: String(config.method),
      authorization: config.headers.get('Authorization') as string | undefined,
      org: config.headers.get('X-Organization-ID') as string | undefined,
      lang: config.headers.get('Accept-Language') as string | undefined,
      body: typeof config.data === 'string' ? JSON.parse(config.data) : config.data,
    }
    calls.push(call)
    const reply = handler(call)
    const response = { data: reply.data ?? {}, status: reply.status, statusText: '', headers: {}, config } as AxiosResponse
    if (reply.status >= 200 && reply.status < 300) return response
    throw new AxiosError(`HTTP ${reply.status}`, 'ERR_BAD_REQUEST', config, {}, response)
  }
}

beforeEach(() => {
  tokens.set('old-access', 'refresh-1')
})
afterEach(() => {
  api.defaults.adapter = originalAdapter
  setAuthFailureHandler(null)
})

describe('request headers', () => {
  it('sends the JWT, the organization and the language', async () => {
    orgStore.set(7)
    localStorage.setItem('fc_lang', 'en')
    mockNetwork(() => ({ status: 200, data: { ok: true } }))
    await api.get('/invoices/')
    expect(calls[0]).toMatchObject({ authorization: 'Bearer old-access', org: '7', lang: 'en' })
  })

  it('defaults to Arabic and omits the organization when none is chosen', async () => {
    mockNetwork(() => ({ status: 200 }))
    await api.get('/invoices/')
    expect(calls[0].lang).toBe('ar')
    expect(calls[0].org).toBeUndefined()
  })
})

describe('automatic token refresh', () => {
  it('refreshes on 401 and retries the original request once with the new token', async () => {
    mockNetwork((call) => {
      if (call.url === '/auth/refresh/') return { status: 200, data: { access: 'new-access' } }
      return call.authorization === 'Bearer new-access' ? { status: 200, data: { invoices: 3 } } : { status: 401 }
    })
    const response = await api.get('/invoices/')
    expect(response.data).toEqual({ invoices: 3 })
    expect(calls.map((c) => c.url)).toEqual(['/invoices/', '/auth/refresh/', '/invoices/'])
    expect(calls[1].body).toEqual({ refresh: 'refresh-1' })
    expect(tokens.getAccess()).toBe('new-access')
    expect(tokens.getRefresh()).toBe('refresh-1') // not rotated unless the backend returns a new one
  })

  it('stores a rotated refresh token when the backend sends one', async () => {
    mockNetwork((call) => {
      if (call.url === '/auth/refresh/') return { status: 200, data: { access: 'a2', refresh: 'refresh-2' } }
      return call.authorization === 'Bearer a2' ? { status: 200 } : { status: 401 }
    })
    await api.get('/x/')
    expect(tokens.getRefresh()).toBe('refresh-2')
  })

  it('shares ONE refresh between simultaneous 401s', async () => {
    mockNetwork((call) => {
      if (call.url === '/auth/refresh/') return { status: 200, data: { access: 'new-access' } }
      return call.authorization === 'Bearer new-access' ? { status: 200, data: { path: call.url } } : { status: 401 }
    })
    const results = await Promise.all([api.get('/a/'), api.get('/b/'), api.get('/c/')])
    expect(results.map((r) => r.data.path).sort()).toEqual(['/a/', '/b/', '/c/'])
    expect(calls.filter((c) => c.url === '/auth/refresh/')).toHaveLength(1)
  })

  it('logs out when the refresh token is refused: tokens cleared, handler called, original error surfaces', async () => {
    const onFailure = vi.fn()
    setAuthFailureHandler(onFailure)
    mockNetwork(() => ({ status: 401 }))
    await expect(api.get('/invoices/')).rejects.toMatchObject({ response: { status: 401 } })
    expect(onFailure).toHaveBeenCalledTimes(1)
    expect(tokens.getAccess()).toBeNull()
    expect(tokens.getRefresh()).toBeNull()
  })

  it('does not try to refresh without a refresh token', async () => {
    tokens.clear()
    tokens.set('only-access')
    mockNetwork(() => ({ status: 401 }))
    await expect(api.get('/invoices/')).rejects.toBeDefined()
    expect(calls).toHaveLength(1)
  })

  it('never refreshes for login / refresh calls themselves (no loops)', async () => {
    mockNetwork(() => ({ status: 401, data: { code: 'no_active_account' } }))
    await expect(api.post('/auth/login/', {}, { _skipRefresh: true })).rejects.toBeDefined()
    expect(calls).toHaveLength(1)
  })

  it('retries only once: a second 401 after refreshing is returned to the caller', async () => {
    mockNetwork((call) => (call.url === '/auth/refresh/' ? { status: 200, data: { access: 'new-access' } } : { status: 401 }))
    await expect(api.get('/invoices/')).rejects.toMatchObject({ response: { status: 401 } })
    expect(calls.map((c) => c.url)).toEqual(['/invoices/', '/auth/refresh/', '/invoices/'])
  })

  it('leaves other errors alone (no refresh on 400 / 403 / 500)', async () => {
    for (const status of [400, 403, 500]) {
      mockNetwork(() => ({ status }))
      await expect(api.get('/x/')).rejects.toMatchObject({ response: { status } })
      expect(calls).toHaveLength(1)
    }
  })
})
