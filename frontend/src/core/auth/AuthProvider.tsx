/**
 * Session state: `useAuth()` -> { loading, offline, needsSetup, authenticated, me, isAdmin, refresh, logout }.
 * The session is an HttpOnly cookie; the browser never sees a token.
 *
 * `offline` is true when `/auth/status` could not reach the server at all (network error, not 401) - the shell then
 * renders the offline frame in which only the emergency summary (offline copy of this device) is available.
 */
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { createContext, useCallback, useContext, useEffect, useMemo, type ReactNode } from 'react'
import { api, isNetworkError, unwrap, UNAUTHORIZED_EVENT, type Schemas } from '@/core/api'

export type Me = Schemas['MeRead']

interface AuthState {
  loading: boolean
  /** The server is unreachable (PWA started without connection) */
  offline: boolean
  needsSetup: boolean
  authenticated: boolean
  me: Me | null
  isAdmin: boolean
  refresh: () => Promise<void>
  logout: () => Promise<void>
}

const AuthContext = createContext<AuthState | null>(null)

export const authKeys = { status: ['auth', 'status'] as const, me: ['auth', 'me'] as const }

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const status = useQuery({ queryKey: authKeys.status, queryFn: () => unwrap(api.GET('/api/v1/auth/status')) })
  const offline = status.isError && isNetworkError(status.error) && status.data === undefined
  const authenticated = status.data?.authenticated ?? false
  const me = useQuery({
    queryKey: authKeys.me,
    queryFn: () => unwrap(api.GET('/api/v1/auth/me')),
    enabled: authenticated,
  })

  const refresh = useCallback(async () => {
    await queryClient.invalidateQueries({ queryKey: ['auth'] })
  }, [queryClient])

  const logout = useCallback(async () => {
    await api.POST('/api/v1/auth/logout')
    queryClient.clear()
    await queryClient.invalidateQueries({ queryKey: authKeys.status })
  }, [queryClient])

  useEffect(() => {
    const onUnauthorized = () => void queryClient.invalidateQueries({ queryKey: authKeys.status })
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized)
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized)
  }, [queryClient])

  const value = useMemo<AuthState>(
    () => ({
      loading: status.isPending || (authenticated && me.isPending),
      offline,
      needsSetup: status.data?.needsSetup ?? false,
      authenticated,
      me: me.data ?? null,
      isAdmin: me.data?.role === 'admin',
      refresh,
      logout,
    }),
    [status.isPending, status.data, offline, authenticated, me.isPending, me.data, refresh, logout],
  )
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthState {
  const value = useContext(AuthContext)
  if (!value) throw new Error('useAuth outside AuthProvider')
  return value
}
