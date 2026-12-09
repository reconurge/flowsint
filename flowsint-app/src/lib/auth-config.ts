const API_URL = import.meta.env.VITE_API_URL ?? ''
const RELOAD_KEY = 'auth-proxy-reload'

// Proxy mode keeps this placeholder in the auth store so the token-gated hooks run.
// It is never sent: the proxy authenticates each request.
export const PROXY_SESSION = 'proxy-session'

interface AuthConfig {
  mode: 'password' | 'proxy'
  logout_url: string | null
}

let config: AuthConfig = { mode: 'password', logout_url: null }

export async function loadAuthConfig(): Promise<void> {
  const response = await fetch(`${API_URL}/api/auth/config`, { redirect: 'manual' })
  if (response.type === 'opaqueredirect') reloadForProxyLogin()
  if (response.ok) config = await response.json()
}

export const isProxyAuth = () => config.mode === 'proxy'

export const proxyLogoutUrl = () => config.logout_url

// The proxy answers an expired session with a redirect to its login page,
// which fetch cannot follow: reload the page so the browser does. Reload once
// only, so that a proxy that never sends the header cannot loop.
export function reloadForProxyLogin(): never {
  if (!sessionStorage.getItem(RELOAD_KEY)) {
    sessionStorage.setItem(RELOAD_KEY, '1')
    window.location.reload()
  }
  throw new Error('The authentication proxy did not sign you in.')
}

export function proxyLoginSucceeded(): void {
  sessionStorage.removeItem(RELOAD_KEY)
}
