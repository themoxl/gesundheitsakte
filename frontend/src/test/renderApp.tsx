/** Render the full app (providers + shell + registry routes) at a path with a memory router. */
import { render } from '@testing-library/react'
import { createMemoryRouter, RouterProvider, type RouteObject } from 'react-router-dom'
import { AppProviders, appRoutes } from '@/App'
import { createQueryClient } from '@/core/api'

/** `extraRoutes`: shell children not in the registry (only needed for the ignored `_template`). */
export function renderApp(path = '/', extraRoutes: RouteObject[] = []) {
  const router = createMemoryRouter(appRoutes(extraRoutes), { initialEntries: [path] })
  const result = render(
    <AppProviders client={createQueryClient()}>
      <RouterProvider router={router} />
    </AppProviders>,
  )
  return { ...result, router }
}
