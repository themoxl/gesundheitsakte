/**
 * React Query setup + error text helper.
 *
 * Query key convention: first element = owning module/core area (`['persons']`, `['documents', personId, filters]`,
 * `['labs', 'matrix', personId]`). Mutations that change person data also invalidate `['thea']` (thea.md §8).
 */
import { QueryClient } from '@tanstack/react-query'
import type { TFunction } from 'i18next'
import { ApiError } from './client'

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        refetchOnWindowFocus: false,
        retry: (count, error) => !(error instanceof ApiError && error.status >= 400 && error.status < 500) && count < 1,
      },
      mutations: { retry: false },
    },
  })
}

export const queryClient = createQueryClient()

/**
 * Human text for an error: `<ns>:errors.<code>` first (when a module namespace is given), then
 * `common:errors.<code>`, with the backend message as fallback.
 */
export function errorMessage(error: unknown, t: TFunction, ns?: string): string {
  if (error instanceof ApiError) {
    if (ns && ns !== 'common') {
      const own = t(`${ns}:errors.${error.code}`, { defaultValue: '' })
      if (own) return own
    }
    return t(`common:errors.${error.code}`, { defaultValue: error.message || t('common:errors.unknown') })
  }
  return t('common:errors.unknown')
}

/** True when the server could not be reached at all (no HTTP response). */
export function isNetworkError(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 0 || error.code === 'network_error')
}
