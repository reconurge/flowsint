import { useAuthStore } from '@/stores/auth-store'
import { redirect } from '@tanstack/react-router'
import type { User } from '@/stores/auth-store'
import { authService } from '@/api/auth-service'
import { isProxyAuth, PROXY_SESSION, proxyLoginSucceeded } from '@/lib/auth-config'

export async function requireAuth(locationHref: string) {
  if (isProxyAuth()) {
    if (!useAuthStore.getState().user) {
      useAuthStore.getState().setAuth(PROXY_SESSION, await authService.getCurrentUser())
      proxyLoginSucceeded()
    }
    return
  }

  const isAuth = useAuthStore.getState().isAuthenticated
  const token = useAuthStore.getState().token

  if (!isAuth || !token) {
    throw redirect({
      to: '/login',
      search: {
        redirect: locationHref
      }
    })
  }
}

export function isAuthenticated(): boolean {
  const isAuth = useAuthStore.getState().isAuthenticated
  const token = useAuthStore.getState().token
  return Boolean(isAuth && token)
}

export function getAuthToken(): string | null {
  return useAuthStore.getState().token
}

export function getUser(): User | null {
  return useAuthStore.getState().user
}
