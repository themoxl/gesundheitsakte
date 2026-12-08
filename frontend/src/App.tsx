/**
 * Providers + routes. Module routes come from the registry (src/core/registry); this file never needs edits
 * when a module is added.
 */
import { QueryClientProvider, useQuery, type QueryClient } from '@tanstack/react-query'
import { useEffect, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { createBrowserRouter, Link, RouterProvider, useRouteError, type RouteObject } from 'react-router-dom'
import { api, queryClient as defaultQueryClient, unwrap } from '@/core/api'
import { LoginPage, SetupPage } from '@/core/auth/AuthPages'
import { AuthProvider, useAuth } from '@/core/auth/AuthProvider'
import { getDesign, isDesignId, setDesign } from '@/core/design'
import { setLanguage } from '@/core/i18n'
import { AppShell } from '@/core/layout/AppShell'
import { LayoutProvider } from '@/core/layout/LayoutProvider'
import { PersonProvider } from '@/core/persons/PersonProvider'
import { allRoutes } from '@/core/registry'
import { TheaRoot } from '@/core/thea'
import { EmptyState, ToastProvider } from '@/core/ui'

/** Applies the server-side user settings (theme, language) after login. */
function SettingsSync() {
  const { authenticated } = useAuth()
  const { i18n } = useTranslation()
  const settings = useQuery({
    queryKey: ['settings'],
    queryFn: () => unwrap(api.GET('/api/v1/settings')),
    enabled: authenticated,
    staleTime: 300_000,
  })
  useEffect(() => {
    const values = settings.data?.userValues ?? {}
    if (isDesignId(values.theme) && values.theme !== getDesign()) setDesign(values.theme)
    if ((values.language === 'de' || values.language === 'en') && values.language !== i18n.language) setLanguage(values.language)
  }, [settings.data, i18n.language])
  return null
}

export function AppProviders({ children, client = defaultQueryClient }: { children: ReactNode; client?: QueryClient }) {
  return (
    <QueryClientProvider client={client}>
      <AuthProvider>
        <PersonProvider>
          <LayoutProvider>
            <TheaRoot>
              <ToastProvider>
                <SettingsSync />
                {children}
              </ToastProvider>
            </TheaRoot>
          </LayoutProvider>
        </PersonProvider>
      </AuthProvider>
    </QueryClientProvider>
  )
}

function RouteError() {
  const error = useRouteError()
  const { t } = useTranslation()
  console.error(error)
  return (
    <div className="page-body">
      <EmptyState error icon="alert" title={t('common:errors.unknown')} action={<Link to="/">{t('common:actions.back')}</Link>} />
    </div>
  )
}

function NotFound() {
  const { t } = useTranslation()
  return (
    <div className="page-body">
      <EmptyState icon="search" title={t('common:errors.not_found')} action={<Link to="/">{t('common:actions.back')}</Link>} />
    </div>
  )
}

/** All routes. `extraChildren` lets tests mount routes that are not in the registry (e.g. the template). */
export function appRoutes(extraChildren: RouteObject[] = []): RouteObject[] {
  return [
    { path: '/setup', element: <SetupPage /> },
    { path: '/login', element: <LoginPage /> },
    {
      path: '/',
      element: <AppShell />,
      errorElement: <RouteError />,
      children: [...allRoutes(), ...extraChildren, { path: '*', element: <NotFound /> }],
    },
  ]
}

export default function App() {
  const [router] = useState(() => createBrowserRouter(appRoutes()))
  return (
    <AppProviders>
      <RouterProvider router={router} />
    </AppProviders>
  )
}
