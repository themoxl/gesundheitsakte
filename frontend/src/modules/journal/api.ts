import type { QueryClient } from '@tanstack/react-query'
import { api, apiFetch, unwrap, type Schemas } from '@/core/api'

export const KINDS = ['sport', 'sleep', 'stress', 'coffee', 'meal', 'medication', 'illness', 'observation', 'other'] as const
export type JournalKind = Schemas['JournalEventRead']['kind']
export type JournalSource = Schemas['JournalEventRead']['source']
export type ImportFormat = 'apple-health' | 'health-connect'
export type JournalEvent = Schemas['JournalEventRead']
export type JournalEventCreate = Schemas['JournalEventCreate']
export type JournalEventUpdate = Schemas['JournalEventUpdate']
export type JournalImportPreview = Schemas['JournalImportPreview']
export type JournalImportResult = Schemas['JournalImportResult']
export type JournalContext = Schemas['JournalContextRead']
export const sourceLabelKey = (source: JournalSource) => `sources.${source.replace(':', '-')}`
interface JournalFilters { personId: string; start?: string; end?: string; kind?: JournalKind; limit: number; offset: number }
export const journalKeys = {
  all: ['journal'] as const,
  events: (filters: JournalFilters) => ['journal', 'events', filters] as const,
  event: (personId: string, eventId: string) => ['journal', 'event', personId, eventId] as const,
  context: (eventId: string) => ['journal', 'context', eventId] as const,
}

export const listEvents = (filters: JournalFilters) => unwrap(api.GET('/api/v1/journal/events', { params: { query: {
  person_id: filters.personId, limit: filters.limit, offset: filters.offset, start: filters.start, end: filters.end, kind: filters.kind,
} } }))
export const getEvent = (id: string) => unwrap(api.GET('/api/v1/journal/events/{event_id}', { params: { path: { event_id: id } } }))
export const createEvent = (body: JournalEventCreate) => unwrap(api.POST('/api/v1/journal/events', { body }))
export const updateEvent = (id: string, body: JournalEventUpdate) => unwrap(api.PATCH('/api/v1/journal/events/{event_id}', { params: { path: { event_id: id } }, body }))
export const removeEvent = (id: string) => unwrap(api.DELETE('/api/v1/journal/events/{event_id}', { params: { path: { event_id: id } } }))
export const eventContext = (id: string) => unwrap(api.GET('/api/v1/journal/events/{event_id}/context', { params: { path: { event_id: id } } }))
export const attachDocument = (id: string, documentId: string) => unwrap(api.POST('/api/v1/journal/events/{event_id}/documents', { params: { path: { event_id: id } }, body: { documentId } }))
export const detachDocument = (id: string, documentId: string) => unwrap(api.DELETE('/api/v1/journal/events/{event_id}/documents/{document_id}', { params: { path: { event_id: id, document_id: documentId } } }))

export const listDocuments = (personId: string) => unwrap(api.GET('/api/v1/documents', { params: { query: { person_id: personId, limit: 500 } } }))

async function importUpload<T>(path: 'preview' | 'commit', file: File, personId: string, format: ImportFormat): Promise<T> {
  const form = new FormData()
  form.append('file', file, file.name)
  form.append('person_id', personId)
  form.append('format', format)
  const response = await apiFetch(`/api/v1/journal/import/${path}`, { method: 'POST', body: form })
  return (await response.json()) as T
}
export const previewImport = (file: File, personId: string, format: ImportFormat) => importUpload<JournalImportPreview>('preview', file, personId, format)
export const commitImport = (file: File, personId: string, format: ImportFormat) => importUpload<JournalImportResult>('commit', file, personId, format)

export async function invalidateJournal(client: QueryClient) {
  await Promise.all([journalKeys.all, ['timeline'], ['thea'], ['notes']].map((queryKey) => client.invalidateQueries({ queryKey })))
}
