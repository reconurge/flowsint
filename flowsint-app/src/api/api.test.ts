import { describe, it, expect, vi, beforeEach } from 'vitest'

const auth = vi.hoisted(() => ({
  proxyLoginSucceeded: vi.fn(),
  reloadForProxyLogin: vi.fn(() => {
    throw new Error('reload')
  })
}))

vi.mock('@/lib/auth-config', () => ({ isProxyAuth: () => true, ...auth }))
vi.mock('@/stores/auth-store', () => ({
  useAuthStore: { getState: () => ({ token: 'proxy-session', logout: vi.fn() }) }
}))

const { fetchWithAuth } = await import('./api')

const respond = (response: Partial<Response>) => {
  const fetchMock = vi.fn(
    async () =>
      ({ type: 'basic', ok: true, status: 200, json: async () => ({}), ...response }) as Response
  )
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

beforeEach(() => vi.clearAllMocks())

describe('fetchWithAuth in proxy mode', () => {
  it('sends no bearer token and clears the reload guard after a success', async () => {
    const fetchMock = respond({})
    await fetchWithAuth('/api/auth/me')
    const init = fetchMock.mock.calls[0] as unknown as [string, RequestInit]
    expect(init[1].headers).not.toHaveProperty('Authorization')
    expect(auth.proxyLoginSucceeded).toHaveBeenCalledOnce()
  })

  it.each([
    ['a redirect to the proxy login', { type: 'opaqueredirect', ok: false, status: 0 }],
    ['a 401', { ok: false, status: 401 }]
  ] as const)('reloads on %s and keeps the guard', async (_, response) => {
    respond(response as Partial<Response>)
    await expect(fetchWithAuth('/api/sketches')).rejects.toThrow('reload')
    expect(auth.reloadForProxyLogin).toHaveBeenCalledOnce()
    expect(auth.proxyLoginSucceeded).not.toHaveBeenCalled()
  })
})
