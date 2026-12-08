/**
 * Typed API client (openapi-fetch) generated from the backend OpenAPI schema (`pnpm gen:api`).
 *
 *   const persons = await unwrap(api.GET('/api/v1/persons'))
 *   const doc = await unwrap(api.GET('/api/v1/documents/{document_id}', { params: { path: { document_id } } }))
 *
 * JSON bodies are camelCase; path, query and form fields are snake_case (docs/architecture.md).
 * Errors are thrown as {@link ApiError} with the backend's stable `code`.
 */
import createClient, { type Middleware } from 'openapi-fetch'
import type { components, paths } from './schema'

export type Schemas = components['schemas']

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly detail: Record<string, unknown>

  constructor(status: number, code: string, message: string, detail: Record<string, unknown> = {}) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.detail = detail
  }

  static from(status: number, body: unknown): ApiError {
    const detail = (body as { detail?: unknown } | undefined)?.detail
    if (detail && typeof detail === 'object' && 'code' in detail) {
      const d = detail as Record<string, unknown>
      return new ApiError(status, String(d.code), String(d.message ?? ''), d)
    }
    return new ApiError(status, status === 0 ? 'network_error' : `http_${status}`, typeof detail === 'string' ? detail : '')
  }
}

export const UNAUTHORIZED_EVENT = 'ga:unauthorized'

const authWatcher: Middleware = {
  onResponse({ request, response }) {
    if (response.status === 401 && !new URL(request.url, location.origin).pathname.startsWith('/api/v1/auth/')) {
      window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT))
    }
    return response
  },
}

export const api = createClient<paths>({
  // absolute origin + late-bound fetch: works in browsers and in vitest/jsdom (tests stub globalThis.fetch)
  baseUrl: typeof location === 'undefined' ? '' : location.origin,
  credentials: 'same-origin',
  fetch: (request: Request) => globalThis.fetch(request),
})
api.use(authWatcher)

/** Resolve an openapi-fetch call to its data or throw {@link ApiError}. */
export async function unwrap<T>(promise: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  let result: { data?: T; error?: unknown; response: Response }
  try {
    result = await promise
  } catch (cause) {
    throw new ApiError(0, 'network_error', cause instanceof Error ? cause.message : 'network error')
  }
  if (result.error !== undefined || !result.response.ok) throw ApiError.from(result.response.status, result.error)
  return result.data as T
}

/** Plain fetch for FormData uploads and binary responses, with the same error handling. */
export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  let response: Response
  try {
    response = await fetch(path, { credentials: 'same-origin', ...init })
  } catch (cause) {
    throw new ApiError(0, 'network_error', cause instanceof Error ? cause.message : 'network error')
  }
  if (!response.ok) {
    if (response.status === 401) window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT))
    let body: unknown
    try {
      body = await response.json()
    } catch {
      body = undefined
    }
    throw ApiError.from(response.status, body)
  }
  return response
}
