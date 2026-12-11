/** Document API helpers (multipart upload goes through apiFetch; everything else through the typed client). */
import { useQuery } from '@tanstack/react-query'
import { api, apiFetch, unwrap, type Schemas } from '@/core/api'

export type DocumentRead = Schemas['DocumentRead']
export type DocumentDetail = Schemas['DocumentDetail']
export type DocumentKind = DocumentRead['kind']
/** Upload/inbox choice: a kind, or `auto` (decided from the recognised text after processing; unclear stays `other`). */
export type UploadKind = DocumentKind | 'auto'
export type DocumentKindSuggestion = Schemas['DocumentKindSuggestion']
export type DocumentUploadResult = Schemas['DocumentUploadResult']
export type DocumentFacets = Schemas['DocumentFacets']
export type DocumentSettings = Schemas['DocumentSettings']
export type InboxStatus = Schemas['InboxStatus']
export type BackupOverview = Schemas['BackupOverview']

export const DOCUMENT_KINDS: DocumentKind[] = [
  'lab_report',
  'letter',
  'examination_report',
  'imaging_report',
  'vaccination_record',
  'prescription',
  'medication_plan',
  'allergy_pass',
  'sick_note',
  'invoice',
  'photo',
  'other',
]

export const UPLOAD_KINDS: UploadKind[] = ['auto', ...DOCUMENT_KINDS]

export const ACCEPT = 'application/pdf,image/png,image/jpeg,image/webp,image/tiff,.pdf,.png,.jpg,.jpeg,.webp,.tif,.tiff'

export const documentKeys = {
  all: ['documents'] as const,
  list: (personId: string | null, filters: Record<string, unknown>) => ['documents', 'list', personId, filters] as const,
  detail: (id: string) => ['documents', 'detail', id] as const,
  text: (id: string) => ['documents', 'text', id] as const,
  summary: (id: string) => ['documents', 'summary', id] as const,
  facets: (personId: string | null) => ['documents', 'facets', personId] as const,
  settings: ['documents', 'settings'] as const,
  inbox: ['documents', 'inbox'] as const,
  backup: ['documents', 'backup'] as const,
}

/** Text state filter of the list: all / without text / processing error. */
export type TextState = 'all' | 'missing' | 'error'

export interface ListFilters {
  kind: DocumentKind | 'all'
  year: string
  providerId: string
  text: TextState
  q: string
}

export const EMPTY_FILTERS: ListFilters = { kind: 'all', year: '', providerId: '', text: 'all', q: '' }

/** Query parameters for GET /api/v1/documents (snake_case). `personId === null` = all accessible persons. */
export function listQuery(personId: string | null, filters: ListFilters) {
  return {
    person_id: personId ?? undefined,
    kind: filters.kind === 'all' ? undefined : filters.kind,
    year: filters.year ? Number(filters.year) : undefined,
    provider_id: filters.providerId || undefined,
    has_text: filters.text === 'missing' ? false : undefined,
    status: filters.text === 'error' ? ('error' as const) : undefined,
    q: filters.q.trim() || undefined,
    limit: 500,
  }
}

/** Filter values with counts; tolerates a missing/foreign response shape (returns empty lists). */
export function useFacets(personId: string | null, enabled = true) {
  return useQuery({
    queryKey: documentKeys.facets(personId),
    queryFn: async (): Promise<DocumentFacets> => {
      const data = await unwrap(api.GET('/api/v1/documents/facets', { params: { query: { person_id: personId ?? undefined } } }))
      return {
        years: Array.isArray(data?.years) ? data.years : [],
        kinds: Array.isArray(data?.kinds) ? data.kinds : [],
        providers: Array.isArray(data?.providers) ? data.providers : [],
        total: typeof data?.total === 'number' ? data.total : 0,
      }
    },
    enabled,
  })
}

export interface UploadInput {
  file: File
  personId: string
  kind: UploadKind
  title?: string
  documentDate?: string | null
  providerId?: string | null
}

/** POST /api/v1/documents (multipart; form fields are snake_case). Returns `{document, duplicate}`. */
export async function uploadDocument(input: UploadInput): Promise<DocumentUploadResult> {
  const form = new FormData()
  form.append('file', input.file, input.file.name)
  form.append('person_id', input.personId)
  form.append('kind', input.kind)
  if (input.title) form.append('title', input.title)
  if (input.documentDate) form.append('document_date', input.documentDate)
  if (input.providerId) form.append('provider_id', input.providerId)
  const response = await apiFetch('/api/v1/documents', { method: 'POST', body: form })
  return (await response.json()) as DocumentUploadResult
}

export const isProcessing = (doc: { status: string }) => doc.status === 'pending' || doc.status === 'processing'

/** Detail query; polls while the extraction job is pending/processing. */
export function useDocument(id: string | undefined) {
  return useQuery({
    queryKey: documentKeys.detail(id ?? ''),
    queryFn: () => unwrap(api.GET('/api/v1/documents/{document_id}', { params: { path: { document_id: id! } } })),
    enabled: Boolean(id),
    refetchInterval: (query) => (query.state.data && isProcessing(query.state.data) ? 2000 : false),
  })
}

export function useDocumentText(id: string | undefined, enabled = true) {
  return useQuery({
    queryKey: documentKeys.text(id ?? ''),
    queryFn: () => unwrap(api.GET('/api/v1/documents/{document_id}/text', { params: { path: { document_id: id! } } })),
    enabled: Boolean(id) && enabled,
  })
}

export function useProvidersLookup() {
  return useQuery({
    queryKey: ['providers', 'lookup'],
    queryFn: () => unwrap(api.GET('/api/v1/providers', { params: { query: { limit: 1000 } } })),
    staleTime: 300_000,
  })
}

export const pageImageUrl = (id: string, pageNo: number, dpi = 150) => `/api/v1/documents/${id}/pages/${pageNo}/image?dpi=${dpi}`
export const thumbUrl = (id: string, pageNo = 1, width = 96) => `/api/v1/documents/${id}/pages/${pageNo}/thumb?width=${width}`
