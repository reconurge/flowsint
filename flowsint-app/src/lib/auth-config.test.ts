import { describe, it, expect, vi, beforeEach } from 'vitest'

const reload = vi.fn()
const storage = new Map<string, string>()

vi.stubGlobal('window', { location: { reload } })
vi.stubGlobal('sessionStorage', {
  getItem: (key: string) => storage.get(key) ?? null,
  setItem: (key: string, value: string) => storage.set(key, value),
  removeItem: (key: string) => storage.delete(key)
})

const { loadAuthConfig, isProxyAuth, proxyLogoutUrl, reloadForProxyLogin, proxyLoginSucceeded } =
  await import('./auth-config')

const respond = (response: Partial<Response>) =>
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => ({ type: 'basic', ok: true, ...response }) as Response)
  )

beforeEach(() => {
  reload.mockClear()
  storage.clear()
})

describe('loadAuthConfig', () => {
  it('switches to proxy mode when the API says so', async () => {
    respond({ json: async () => ({ mode: 'proxy', logout_url: '/logout' }) })
    await loadAuthConfig()
    expect(isProxyAuth()).toBe(true)
    expect(proxyLogoutUrl()).toBe('/logout')
  })

  it('reloads when the proxy redirects to its login page', async () => {
    respond({ type: 'opaqueredirect', ok: false })
    await expect(loadAuthConfig()).rejects.toThrow()
    expect(reload).toHaveBeenCalledOnce()
  })
})

describe('reloadForProxyLogin', () => {
  it('reloads once, then gives up so a misconfigured proxy cannot loop', () => {
    expect(() => reloadForProxyLogin()).toThrow()
    expect(() => reloadForProxyLogin()).toThrow()
    expect(reload).toHaveBeenCalledOnce()
  })

  it('reloads again after a successful sign-in', () => {
    expect(() => reloadForProxyLogin()).toThrow()
    proxyLoginSucceeded()
    expect(() => reloadForProxyLogin()).toThrow()
    expect(reload).toHaveBeenCalledTimes(2)
  })
})
