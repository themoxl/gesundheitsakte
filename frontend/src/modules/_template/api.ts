/**
 * Data access of the module. In a real module use the generated, typed client - the paths exist after
 * `pnpm gen:api` because the backend plugin is discovered:
 *
 *   import { api, unwrap, type Schemas } from '@/core/api'
 *   export type Entry = Schemas['LabResultRead']
 *   export const listEntries = (personId: string) =>
 *     unwrap(api.GET('/api/v1/labs/results', { params: { query: { person_id: personId } } }))
 *
 * The template's backend plugin is NOT discovered (underscore folder), so its paths are missing from the
 * generated schema; this file therefore uses `apiFetch` with local types.
 */
import { apiFetch } from '@/core/api'

export interface TemplateEntry {
  id: string
  personId: string
  title: string
  entryDate: string
  value: number | null
  note: string | null
  dueDate: string | null
  createdAt: string
  updatedAt: string
}

export interface Page<T> {
  items: T[]
  total: number
}

/** Query keys: first element = module id. Mutations also invalidate ['thea'] (thea.md §8). */
export const templateKeys = {
  all: ['template'] as const,
  list: (personId: string) => ['template', 'entries', personId] as const,
}

export async function listEntries(personId: string): Promise<Page<TemplateEntry>> {
  const response = await apiFetch(`/api/v1/template/entries?person_id=${encodeURIComponent(personId)}`)
  return (await response.json()) as Page<TemplateEntry>
}

export async function createEntry(body: { personId: string; title: string; entryDate: string; value?: number | null }) {
  const response = await apiFetch('/api/v1/template/entries', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body), // JSON bodies are camelCase
  })
  return (await response.json()) as TemplateEntry
}
