/** Data access of the allergies module (typed client generated from the backend, `pnpm gen:api`). */
import { api, ApiError, unwrap, type Schemas } from '@/core/api'

export type Allergy = Schemas['AllergyRead']
export type AllergyCreate = Schemas['AllergyCreate']
export type AllergyUpdate = Schemas['AllergyUpdate']
export type AllergyCategory = Allergy['category']
export type AllergyVerification = Allergy['verification']
export type AllergyStatus = Allergy['status']

export const CATEGORIES: AllergyCategory[] = ['medication', 'food', 'environment', 'other']
export const VERIFICATIONS: AllergyVerification[] = ['self_observed', 'physician_confirmed', 'allergy_pass']
export const STATUSES: AllergyStatus[] = ['active', 'inactive']

/** Query keys: first element = module id. Mutations also invalidate ['thea'] (thea.md §8). */
export const allergyKeys = {
  all: ['allergies'] as const,
  list: (personId: string) => ['allergies', 'list', personId] as const,
  documents: (personId: string) => ['allergies', 'documents', personId] as const,
  providers: ['allergies', 'providers'] as const,
}

export const listAllergies = (personId: string) =>
  unwrap(api.GET('/api/v1/allergies', { params: { query: { person_id: personId, limit: 1000 } } }))

export const createAllergy = (body: AllergyCreate) => unwrap(api.POST('/api/v1/allergies', { body }))

export const updateAllergy = (allergyId: string, body: AllergyUpdate) =>
  unwrap(api.PATCH('/api/v1/allergies/{allergy_id}', { params: { path: { allergy_id: allergyId } }, body }))

export async function deleteAllergy(allergyId: string): Promise<void> {
  const { response, error } = await api.DELETE('/api/v1/allergies/{allergy_id}', {
    params: { path: { allergy_id: allergyId } },
  })
  if (!response.ok) throw ApiError.from(response.status, error)
}

export const addSource = (allergyId: string, documentId: string) =>
  unwrap(
    api.POST('/api/v1/allergies/{allergy_id}/sources', {
      params: { path: { allergy_id: allergyId } },
      body: { documentId },
    }),
  )

export const removeSource = (allergyId: string, documentId: string) =>
  unwrap(
    api.DELETE('/api/v1/allergies/{allergy_id}/sources/{document_id}', {
      params: { path: { allergy_id: allergyId, document_id: documentId } },
    }),
  )

export const listDocuments = (personId: string) =>
  unwrap(api.GET('/api/v1/documents', { params: { query: { person_id: personId, limit: 500 } } }))

export const listProviders = () => unwrap(api.GET('/api/v1/providers'))

/** "2019-03" -> "03/2019" (de) / "2019-03" (en); full dates as 12.03.2019. */
export function formatPartial(value: string | null | undefined, lang: string): string {
  if (!value) return ''
  const parts = value.split('-')
  if (!lang.startsWith('de') || parts.length === 1) return value
  if (parts.length === 2) return `${parts[1]}/${parts[0]}`
  return `${parts[2]}.${parts[1]}.${parts[0]}`
}

/** Field names of a 422 validation error (`loc: ['body', 'since']`), to mark the matching inputs. */
export function invalidFields(error: unknown): Set<string> {
  const fields = new Set<string>()
  if (error instanceof ApiError && error.code === 'validation_error') {
    const errors = (error.detail.errors as Array<{ loc?: unknown[] }> | undefined) ?? []
    for (const entry of errors) {
      const last = entry.loc?.[entry.loc.length - 1]
      if (typeof last === 'string') fields.add(last)
    }
  }
  return fields
}
