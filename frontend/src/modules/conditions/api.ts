/**
 * Data access of the conditions module (typed client generated from the backend, `pnpm gen:api`).
 * Query keys start with the module id; mutations also invalidate ['thea'] (thea.md §8).
 */
import { api, unwrap, type Schemas } from '@/core/api'
import { formatDate } from '@/core/format'

export type Condition = Schemas['ConditionRead']
export type ConditionCreate = Schemas['ConditionCreate']
export type ConditionUpdate = Schemas['ConditionUpdate']
export type ConditionStatus = Condition['status']
export type IcdCode = Schemas['IcdCodeRead']
export type IcdStatus = Schemas['IcdStatus']
export type Provider = Schemas['ProviderRead']
export type DocumentItem = Schemas['DocumentRead']

/** Display order of the status filters and the select. */
export const STATUSES: ConditionStatus[] = ['active', 'suspected', 'resolved', 'excluded']

export const conditionKeys = {
  all: ['conditions'] as const,
  list: (personId: string) => ['conditions', 'list', personId] as const,
  icd: (q: string) => ['conditions', 'icd', q] as const,
  icdStatus: ['conditions', 'icd-status'] as const,
  providers: ['conditions', 'providers'] as const,
  documents: (personId: string) => ['conditions', 'documents', personId] as const,
}

export const listConditions = (personId: string) =>
  unwrap(api.GET('/api/v1/conditions', { params: { query: { person_id: personId, limit: 1000 } } }))

export const createCondition = (body: ConditionCreate) => unwrap(api.POST('/api/v1/conditions', { body }))

export const updateCondition = (id: string, body: ConditionUpdate) =>
  unwrap(api.PATCH('/api/v1/conditions/{condition_id}', { params: { path: { condition_id: id } }, body }))

export const deleteCondition = (id: string) =>
  unwrap(api.DELETE('/api/v1/conditions/{condition_id}', { params: { path: { condition_id: id } } }))

export const addSource = (id: string, documentId: string) =>
  unwrap(
    api.POST('/api/v1/conditions/{condition_id}/sources', {
      params: { path: { condition_id: id } },
      body: { documentId },
    }),
  )

export const removeSource = (id: string, documentId: string) =>
  unwrap(
    api.DELETE('/api/v1/conditions/{condition_id}/sources/{document_id}', {
      params: { path: { condition_id: id, document_id: documentId } },
    }),
  )

export const searchIcd = (q: string) =>
  unwrap(api.GET('/api/v1/conditions/icd10gm', { params: { query: { q, limit: 12 } } }))

export const icdStatus = () => unwrap(api.GET('/api/v1/conditions/icd10gm/status'))

export const listProviders = () => unwrap(api.GET('/api/v1/providers'))

export const listDocuments = (personId: string) =>
  unwrap(api.GET('/api/v1/documents', { params: { query: { person_id: personId, limit: 500 } } }))

/**
 * Partial dates as printed: "2019" -> "2019", "2019-03" -> "03/2019", full dates in the UI locale.
 * Anything unexpected is shown unchanged (never guessed).
 */
export function formatPartial(value: string | null | undefined): string {
  if (!value) return ''
  const parts = value.split('-')
  if (parts.length === 1) return parts[0]
  if (parts.length === 2) return `${parts[1]}/${parts[0]}`
  return formatDate(value)
}

/** Field name -> true for 422 validation errors (`loc: ["body", "<field>"]`), camelCase or snake_case. */
export function invalidFields(error: unknown): Set<string> {
  const out = new Set<string>()
  const errors = (error as { detail?: { errors?: Array<{ loc?: unknown[] }> } } | null)?.detail?.errors
  for (const entry of errors ?? []) {
    const name = entry.loc?.[1]
    if (typeof name === 'string') out.add(name.replace(/_([a-z0-9])/g, (_m, c: string) => c.toUpperCase()))
  }
  return out
}
