/**
 * Fake backend for vitest: stubs `globalThis.fetch` (the API client binds fetch late) and records calls.
 *
 *   const api = installFakeApi({ 'GET /api/v1/labs/matrix': () => ({ rows: [] }) })
 *   ...render...
 *   expect(api.calls.find((c) => c.path === '/api/v1/thea/statements')?.body).toMatchObject({ module: 'labs' })
 *
 * Keys are `METHOD /path`, a trailing `*` matches a prefix. Synthetic data only.
 * Unknown routes answer `{ items: [], total: 0 }`.
 */
import { vi } from 'vitest'

export interface FakeCall {
  method: string
  path: string
  query: URLSearchParams
  body: unknown
}

export type FakeHandler = (call: FakeCall) => unknown | Response

export const demoPerson = {
  id: 'p1',
  displayName: 'Demo Kind',
  slug: 'demo-kind',
  birthDate: '2018-05-01',
  sexForReference: null,
  bloodGroup: null,
  color: 'person-2',
  emergencyContacts: [],
  notes: null,
  localOnly: false,
  sortOrder: 0,
  dataVersion: 3,
  createdAt: '2026-01-01T00:00:00Z',
  updatedAt: '2026-01-01T00:00:00Z',
  canWrite: true,
}

export const demoAdmin = {
  id: 'u1',
  username: 'admin',
  displayName: 'Admin',
  role: 'admin',
  isActive: true,
  createdAt: '2026-01-01T00:00:00Z',
  lastLoginAt: null,
  personAccess: [],
}

const DEFAULTS: Record<string, FakeHandler> = {
  'GET /api/v1/auth/status': () => ({ needsSetup: false, authenticated: true }),
  'GET /api/v1/auth/me': () => demoAdmin,
  'GET /api/v1/persons': () => ({ items: [demoPerson], total: 1 }),
  'GET /api/v1/settings': () => ({ values: {}, globalValues: {}, userValues: {} }),
  'PUT /api/v1/settings/user': () => ({ values: {}, globalValues: {}, userValues: {} }),
  'GET /api/v1/thea/status': () => ({ enabled: true, ai: 'aus', provider: null, model: null, localOnly: { global: true, person: false } }),
  'POST /api/v1/thea/statements': () => ({ statements: [], dataVersion: 0, ai: { state: 'off', jobId: null } }),
  'GET /api/v1/summary/*': (call) => ({
    person: { ...demoPerson, id: call.path.split('/').pop() },
    purpose: call.query.get('purpose') ?? 'emergency',
    generatedAt: '2026-01-01T00:00:00Z',
    sections: [],
  }),
}

function findHandler(handlers: Record<string, FakeHandler>, key: string): FakeHandler | undefined {
  if (handlers[key]) return handlers[key]
  const prefix = Object.keys(handlers)
    .filter((k) => k.endsWith('*') && key.startsWith(k.slice(0, -1)))
    .sort((a, b) => b.length - a.length)[0]
  return prefix ? handlers[prefix] : undefined
}

export function installFakeApi(overrides: Record<string, FakeHandler> = {}) {
  const handlers = { ...DEFAULTS, ...overrides }
  const calls: FakeCall[] = []
  const spy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
    const request = input instanceof Request ? input : new Request(new URL(String(input), location.origin), init)
    const url = new URL(request.url)
    const text = request.method === 'GET' || request.method === 'HEAD' ? '' : await request.clone().text()
    let body: unknown = text
    try {
      body = text ? JSON.parse(text) : undefined
    } catch {
      /* not JSON (FormData) */
    }
    const call: FakeCall = { method: request.method, path: url.pathname, query: url.searchParams, body }
    calls.push(call)
    const handler = findHandler(handlers, `${call.method} ${call.path}`)
    const result = handler ? handler(call) : { items: [], total: 0 }
    if (result instanceof Response) return result
    return new Response(JSON.stringify(result ?? null), { status: 200, headers: { 'Content-Type': 'application/json' } })
  })
  return { calls, spy }
}
