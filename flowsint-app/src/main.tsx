import React from 'react'
import ReactDOM from 'react-dom/client'
import { RouterProvider, createRouter } from '@tanstack/react-router'
import {
  Provider as TanStackQueryProvider,
  getContext as getQueryContext
} from '@/integrations/tanstack-query/root-provider'
import { routeTree } from './routeTree.gen'
import './styles.css'
import { ThemeProvider } from '@/components/theme-provider'
import { loadAuthConfig } from '@/lib/auth-config'

const router = createRouter({
  routeTree,
  context: {
    ...getQueryContext()
  },
  defaultPreload: false,
  scrollRestoration: true,
  defaultStructuralSharing: true,
  // Keep components mounted but hidden during transitions
  // @ts-expect-error children-only wrapper doesn't match RouteComponent's expected prop signature
  defaultPendingComponent: ({ children }: { children: React.ReactNode }) => children,
  defaultPendingMs: 0
})

declare module '@tanstack/react-router' {
  interface Register {
    router: typeof router
  }
}

const rootElement = document.getElementById('root')!

async function render() {
  await loadAuthConfig().catch((error) => console.error('Failed to load the auth config:', error))
  const root = ReactDOM.createRoot(rootElement)

  root.render(
    <React.StrictMode>
      <ThemeProvider defaultTheme="dark" storageKey="vite-ui-theme">
        <TanStackQueryProvider>
          <RouterProvider router={router} />
        </TanStackQueryProvider>
      </ThemeProvider>
    </React.StrictMode>
  )
}

if (!rootElement.innerHTML) render()
