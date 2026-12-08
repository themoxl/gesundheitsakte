/**
 * Data access of the immunizations module (typed client generated from the backend, `pnpm gen:api`).
 * Query keys start with the module id; mutations also invalidate ['thea'] (thea.md §8).
 */
import { api, unwrap, type Schemas } from '@/core/api'

export type Immunization = Schemas['ImmunizationRead']
export type ImmunizationCreate = Schemas['ImmunizationCreate']
export type ImmunizationUpdate = Schemas['ImmunizationUpdate']
export type Overview = Schemas['ImmunizationOverview']
export type TargetStatus = Schemas['TargetStatusRead']
export type RuleStatus = Schemas['ImmunizationRuleStatusRead']
export type Catalog = Schemas['CatalogRead']
export type CatalogProduct = Schemas['CatalogProductRead']
export type LocalizedName = Schemas['LocalizedName']

/** Group of doses without any target disease (backend rules.UNASSIGNED). */
export const UNASSIGNED = '_unassigned'

export const immunizationKeys = {
  all: ['immunizations'] as const,
  list: (personId: string) => ['immunizations', 'list', personId] as const,
  overview: (personId: string) => ['immunizations', 'overview', personId] as const,
  catalog: ['immunizations', 'catalog'] as const,
  providers: ['immunizations', 'providers'] as const,
  documents: (personId: string) => ['immunizations', 'documents', personId] as const,
}

export async function listImmunizations(personId: string, signal?: AbortSignal) {
  const limit = 2000
  const fetchPage = (offset: number) => unwrap(api.GET('/api/v1/immunizations', {
    params: { query: { person_id: personId, limit, offset } },
    signal,
  }))
  let page = await fetchPage(0)
  const items = [...page.items]
  let offset = page.items.length
  while (offset < page.total && page.items.length > 0) {
    page = await fetchPage(offset)
    items.push(...page.items)
    offset += page.items.length
  }
  return { items, total: page.total }
}

export const getOverview = (personId: string) =>
  unwrap(api.GET('/api/v1/immunizations/overview', { params: { query: { person_id: personId } } }))

export const getCatalog = () => unwrap(api.GET('/api/v1/immunizations/catalog'))

export const createImmunization = (body: ImmunizationCreate) => unwrap(api.POST('/api/v1/immunizations', { body }))

export const updateImmunization = (id: string, body: ImmunizationUpdate) =>
  unwrap(api.PATCH('/api/v1/immunizations/{immunization_id}', { params: { path: { immunization_id: id } }, body }))

export const deleteImmunization = (id: string) =>
  unwrap(api.DELETE('/api/v1/immunizations/{immunization_id}', { params: { path: { immunization_id: id } } }))

export const addSource = (id: string, documentId: string) =>
  unwrap(
    api.POST('/api/v1/immunizations/{immunization_id}/sources', {
      params: { path: { immunization_id: id } },
      body: { documentId },
    }),
  )

export const removeSource = (id: string, documentId: string) =>
  unwrap(
    api.DELETE('/api/v1/immunizations/{immunization_id}/sources/{document_id}', {
      params: { path: { immunization_id: id, document_id: documentId } },
    }),
  )

export const listProviders = () => unwrap(api.GET('/api/v1/providers'))

export const listDocuments = (personId: string) =>
  unwrap(api.GET('/api/v1/documents', { params: { query: { person_id: personId, limit: 500 } } }))

/** Catalog names in the UI language (German first). */
export function localName(names: LocalizedName | null | undefined, lang: string): string {
  if (!names) return ''
  return lang.startsWith('en') ? names.en : names.de
}

/** `2025-03-12` -> `03/2025` (booster due dates are shown to the month, like the Thea statements). */
export function formatMonth(value: string | null | undefined): string {
  if (!value) return ''
  const [year, month] = value.split('-')
  return month ? `${month}/${year}` : year
}

/** Same normalisation as the backend alias lookup: casefold, collapsed whitespace, trimmed punctuation. */
export function normalizeKey(text: string): string {
  return text
    .normalize('NFKC')
    .toLocaleLowerCase()
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/^[ .:;,*]+|[ .:;,*]+$/g, '')
}

/** Trade name as typed -> catalog product (exact match on names and aliases, case-insensitive). */
export function matchProduct(catalog: Catalog | undefined, name: string): CatalogProduct | null {
  if (!catalog || !name.trim()) return null
  const key = normalizeKey(name)
  return (
    catalog.products.find((p) => [p.names.de, p.names.en, ...p.aliases].some((alias) => normalizeKey(alias) === key)) ?? null
  )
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
