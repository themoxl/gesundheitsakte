/**
 * Capture API ("Erfassen und Prüfen", backend `app/core/capture`). Query keys start with `['capture']`;
 * mutations that change person data also invalidate `['thea']` (thea.md §8).
 */
import { api, unwrap, type Schemas } from '@/core/api'

export type Capture = Schemas['CaptureRead']
export type CaptureCheck = Schemas['CaptureCheck']
export type CaptureSchemaInfo = Schemas['CaptureSchemaInfo']
export type CaptureStatus = Capture['status']
export type CaptureDocument = Schemas['DocumentRead']
export type CaptureDocumentDetail = Schemas['DocumentDetail']
export type CaptureDocumentText = Schemas['DocumentText']

export const CAPTURE_STATUSES: CaptureStatus[] = ['review', 'extracting', 'error', 'applied', 'discarded']

export const captureKeys = {
  all: ['capture'] as const,
  counts: (personId?: string | null) => ['capture', 'counts', personId ?? null] as const,
  schemas: ['capture', 'schemas'] as const,
  list: (personId: string | null, status: string | null) => ['capture', 'list', personId, status] as const,
  queue: (personId: string | null) => ['capture', 'queue', personId] as const,
  detail: (id: string) => ['capture', 'detail', id] as const,
  documents: (personId: string | null) => ['capture', 'documents', personId] as const,
  document: (id: string) => ['capture', 'document', id] as const,
  text: (id: string) => ['capture', 'text', id] as const,
}

export const getCounts = (personId?: string | null) =>
  unwrap(api.GET('/api/v1/capture/counts', { params: { query: { person_id: personId ?? undefined } } }))

export const listSchemas = () => unwrap(api.GET('/api/v1/capture/schemas'))

export const listCaptures = (query: { personId?: string | null; status?: CaptureStatus | null; limit?: number }) =>
  unwrap(
    api.GET('/api/v1/capture', {
      params: {
        query: { person_id: query.personId ?? undefined, status: query.status ?? undefined, limit: query.limit ?? 200 },
      },
    }),
  )

export const getCapture = (id: string) =>
  unwrap(api.GET('/api/v1/capture/{capture_id}', { params: { path: { capture_id: id } } }))

export const savePayload = (id: string, payload: Record<string, unknown>) =>
  unwrap(api.PUT('/api/v1/capture/{capture_id}/payload', { params: { path: { capture_id: id } }, body: { payload } }))

export const saveReview = (id: string, confirmed: string[]) =>
  unwrap(api.PUT('/api/v1/capture/{capture_id}/review', { params: { path: { capture_id: id } }, body: { confirmed } }))

export const applyCapture = (id: string) =>
  unwrap(api.POST('/api/v1/capture/{capture_id}/apply', { params: { path: { capture_id: id } } }))

export const discardCapture = (id: string) =>
  unwrap(api.POST('/api/v1/capture/{capture_id}/discard', { params: { path: { capture_id: id } } }))

export const retryCapture = (id: string) =>
  unwrap(api.POST('/api/v1/capture/{capture_id}/retry', { params: { path: { capture_id: id } } }))

export const startExtraction = (body: { documentId: string; kind: string; previewId?: string; previewSha256?: string }) =>
  unwrap(api.POST('/api/v1/capture/extract', { body }))

export const extractionPreview = (body: { documentId: string; kind: string }) =>
  unwrap(api.POST('/api/v1/capture/extract/preview', { body }))

export const listDocuments = (personId: string | null) =>
  unwrap(api.GET('/api/v1/documents', { params: { query: { person_id: personId ?? undefined, limit: 500 } } }))

export const getDocument = (id: string) =>
  unwrap(api.GET('/api/v1/documents/{document_id}', { params: { path: { document_id: id } } }))

export const getDocumentText = (id: string) =>
  unwrap(api.GET('/api/v1/documents/{document_id}/text', { params: { path: { document_id: id } } }))

/** Label of a capture kind in the UI language (falls back to German, then the kind id). */
export function kindLabel(schemas: CaptureSchemaInfo[] | undefined, kind: string, lang: string): string {
  const schema = schemas?.find((s) => s.kind === kind)
  return schema?.label?.[lang] || schema?.label?.de || kind
}
