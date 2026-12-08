/**
 * Data access of the profile module (Persönliche Übersicht).
 *   - own data: /api/v1/profile/{insurances,care-team,passes}
 *   - base data: PATCH /api/v1/persons/{person_id} (nothing duplicated)
 *   - providers: /api/v1/providers (shared core table), documents of the person: /api/v1/documents
 *   - "Notfall auf einen Blick": GET /api/v1/summary/{person_id}?purpose=emergency (summary contract)
 */
import type { QueryClient } from '@tanstack/react-query'
import { api, ApiError, unwrap, type Schemas } from '@/core/api'

export type Insurance = Schemas['ProfileInsuranceRead']
export type InsuranceCreate = Schemas['ProfileInsuranceCreate']
export type InsuranceUpdate = Schemas['ProfileInsuranceUpdate']
export type CareMember = Schemas['ProfileCareMemberRead']
export type CareMemberCreate = Schemas['ProfileCareMemberCreate']
export type CareMemberUpdate = Schemas['ProfileCareMemberUpdate']
export type Pass = Schemas['ProfilePassRead']
export type PassCreate = Schemas['ProfilePassCreate']
export type PassUpdate = Schemas['ProfilePassUpdate']
export type DocumentRef = Schemas['ProfileDocumentRef']
export type InsuranceKind = Insurance['kind']
export type CareRole = CareMember['role']
export type PassKind = Pass['kind']
export type Provider = Schemas['ProviderRead']
export type ProviderCreate = Schemas['ProviderCreate']
export type ProviderKind = NonNullable<ProviderCreate['kind']>
export type Summary = Schemas['SummaryResponse']
export type SummarySection = Schemas['SummarySection']
export type SummaryItem = Schemas['SummaryItem']
export type PersonUpdate = Schemas['PersonUpdate']

export const INSURANCE_KINDS: InsuranceKind[] = ['gkv', 'pkv', 'zusatz', 'pflege', 'beihilfe', 'reise', 'other']
export const CARE_ROLES: CareRole[] = [
  'hausarzt',
  'zahnarzt',
  'facharzt',
  'augenarzt',
  'frauenarzt',
  'kinderarzt',
  'psychotherapeut',
  'physiotherapie',
  'apotheke',
  'klinik',
  'other',
]
export const PASS_KINDS: PassKind[] = [
  'impfpass',
  'allergiepass',
  'organspendeausweis',
  'implantatpass',
  'roentgenpass',
  'blutspendeausweis',
  'mutterpass',
  'patientenverfuegung',
  'vorsorgevollmacht',
  'medikationsplan',
  'brillenpass',
  'other',
]
export const PROVIDER_KINDS: ProviderKind[] = ['praxis', 'klinik', 'labor', 'radiologie', 'apotheke', 'sonstige']

/** Query keys: first element = module id. Mutations also invalidate ['thea'], ['summary'], ['emergency']. */
export const profileKeys = {
  all: ['profile'] as const,
  insurances: (personId: string) => ['profile', 'insurances', personId] as const,
  care: (personId: string) => ['profile', 'care', personId] as const,
  passes: (personId: string) => ['profile', 'passes', personId] as const,
  /** Core summary (shared with the home page; the emergency module invalidates ['summary']) */
  summary: (personId: string) => ['summary', personId, 'emergency'] as const,
  documents: (personId: string) => ['profile', 'documents', personId] as const,
  providers: ['profile', 'providers'] as const,
}

/** After every write: own lists, Thea statements, and the summaries that show the primary insurance. */
export async function invalidateProfile(queryClient: QueryClient, persons = false): Promise<void> {
  const keys: ReadonlyArray<readonly string[]> = [profileKeys.all, ['thea'], ['summary'], ['emergency'], ...(persons ? [['persons']] : [])]
  await Promise.all(keys.map((queryKey) => queryClient.invalidateQueries({ queryKey })))
}

async function remove(response: Promise<{ response: Response; error?: unknown }>): Promise<void> {
  const { response: res, error } = await response
  if (!res.ok) throw ApiError.from(res.status, error)
}

// --- insurances ---
export const listInsurances = (personId: string) =>
  unwrap(api.GET('/api/v1/profile/insurances', { params: { query: { person_id: personId } } }))
export const createInsurance = (body: InsuranceCreate) => unwrap(api.POST('/api/v1/profile/insurances', { body }))
export const updateInsurance = (id: string, body: InsuranceUpdate) =>
  unwrap(api.PATCH('/api/v1/profile/insurances/{insurance_id}', { params: { path: { insurance_id: id } }, body }))
export const deleteInsurance = (id: string) =>
  remove(api.DELETE('/api/v1/profile/insurances/{insurance_id}', { params: { path: { insurance_id: id } } }))

// --- care team ---
export const listCareTeam = (personId: string) =>
  unwrap(api.GET('/api/v1/profile/care-team', { params: { query: { person_id: personId } } }))
export const createCareMember = (body: CareMemberCreate) => unwrap(api.POST('/api/v1/profile/care-team', { body }))
export const updateCareMember = (id: string, body: CareMemberUpdate) =>
  unwrap(api.PATCH('/api/v1/profile/care-team/{member_id}', { params: { path: { member_id: id } }, body }))
export const deleteCareMember = (id: string) =>
  remove(api.DELETE('/api/v1/profile/care-team/{member_id}', { params: { path: { member_id: id } } }))

// --- passes ---
export const listPasses = (personId: string) =>
  unwrap(api.GET('/api/v1/profile/passes', { params: { query: { person_id: personId } } }))
export const createPass = (body: PassCreate) => unwrap(api.POST('/api/v1/profile/passes', { body }))
export const updatePass = (id: string, body: PassUpdate) =>
  unwrap(api.PATCH('/api/v1/profile/passes/{pass_id}', { params: { path: { pass_id: id } }, body }))
export const deletePass = (id: string) =>
  remove(api.DELETE('/api/v1/profile/passes/{pass_id}', { params: { path: { pass_id: id } } }))

// --- core APIs used by the page ---
export const updatePerson = (personId: string, body: PersonUpdate) =>
  unwrap(api.PATCH('/api/v1/persons/{person_id}', { params: { path: { person_id: personId } }, body }))
export const listProviders = () => unwrap(api.GET('/api/v1/providers', { params: { query: { limit: 1000 } } }))
export const createProvider = (body: ProviderCreate) => unwrap(api.POST('/api/v1/providers', { body }))
export const listDocuments = (personId: string) =>
  unwrap(api.GET('/api/v1/documents', { params: { query: { person_id: personId, limit: 500 } } }))
export const fetchEmergencySummary = (personId: string) =>
  unwrap(api.GET('/api/v1/summary/{person_id}', { params: { path: { person_id: personId }, query: { purpose: 'emergency' } } }))

// --- helpers ---
/** "2019-03" -> "03/2019" (de) / "2019-03" (en); full dates as 12.03.2019. */
export function formatPartial(value: string | null | undefined, lang: string): string {
  if (!value) return ''
  const parts = value.split('-')
  if (!lang.startsWith('de') || parts.length === 1) return value
  if (parts.length === 2) return `${parts[1]}/${parts[0]}`
  return `${parts[2]}.${parts[1]}.${parts[0]}`
}

/** Only http(s) links; a bare domain gets https://. Anything else (javascript:, mailto: …) is not linked. */
export function safeWebsite(value: string | null | undefined): string | null {
  if (!value) return null
  const text = value.trim()
  if (/^https?:\/\/[^\s]+$/i.test(text)) return text
  if (/^[\w-]+(\.[\w-]+)+(\/[^\s]*)?$/i.test(text)) return `https://${text}`
  return null
}

export function telHref(phone: string | null | undefined): string | null {
  const digits = (phone ?? '').replace(/[^\d+]/g, '')
  return digits.length >= 3 ? `tel:${digits}` : null
}

/** `ns:key` stays; dotted `ns.key` (persons core) becomes `ns:key`. */
export function i18nKey(key: string | null | undefined): string | null {
  if (!key) return null
  if (key.includes(':')) return key
  const dot = key.indexOf('.')
  return dot > 0 ? `${key.slice(0, dot)}:${key.slice(dot + 1)}` : key
}

/** Field names of a 422 validation error (`loc: ['body', 'company']`), to mark the matching inputs. */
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

export const orNull = (value: string): string | null => (value.trim() ? value.trim() : null)
