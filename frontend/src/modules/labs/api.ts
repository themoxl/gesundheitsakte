/** Data access of the labs module (typed client; CSV upload via apiFetch). Query keys start with 'labs'. */
import { useQuery, useQueryClient } from '@tanstack/react-query'
import type { TFunction } from 'i18next'
import { api, ApiError, apiFetch, errorMessage, unwrap, type Schemas } from '@/core/api'

export type LabMatrix = Schemas['LabMatrix']
export type MatrixRow = Schemas['MatrixRow']
export type MatrixCell = Schemas['MatrixCell']
export type LabSeries = Schemas['LabSeries']
export type SeriesPoint = Schemas['SeriesPoint']
export type LabCatalog = Schemas['LabCatalogRead']
export type LabCode = Schemas['LabCodeInfo']
export type DerivedMarker = Schemas['DerivedMarkerInfo']
export type DerivedSeries = Schemas['DerivedSeries']
export type LabCompare = Schemas['LabCompare']
export type CompareRow = Schemas['CompareRow']
export type LatestLabs = Schemas['LatestLabs']
export type LabValue = Schemas['LabValueRead']
export type LabStats = Schemas['LabStats']
export type CsvPreview = Schemas['CsvPreview']
export type CsvMapping = Schemas['CsvMapping']
export type CsvImportResult = Schemas['CsvImportResult']
export type Capture = Schemas['CaptureRead']
export type CaptureCheck = Schemas['CaptureCheck']
export type UnitSystem = 'conventional' | 'si'

/** Capture payload item of `labs.lab_report` (snake_case, see backend capture.py LabItem). */
export interface LabItem {
  raw_name: string
  raw_value: string
  raw_unit?: string | null
  raw_reference?: string | null
  raw_flag?: string | null
  raw_date?: string | null
  page_no?: number | null
  corrected_value?: string | null
  corrected_unit?: string | null
  corrected_reference?: string | null
  code?: string | null
  code_source?: 'catalog' | 'user' | null
  collected_on?: string | null
  include?: boolean
  confirmed?: boolean
  value_num?: number | null
  comparator?: string | null
  value_text?: string | null
  unit?: string | null
  ref_low?: number | null
  ref_high?: number | null
  ref_text?: string | null
  ref_ok?: boolean | null
  flag?: string | null
  value_ok?: boolean
  no_result?: boolean
  ambiguous?: boolean
  unit_ok?: boolean | null
  value_canonical?: number | null
}

export interface LabReportPayload {
  lab_name?: string | null
  reported_on?: string | null
  collected_on?: string | null
  source?: string | null
  source_key?: string | null
  items: LabItem[]
  [key: string]: unknown
}

export const labKeys = {
  all: ['labs'] as const,
  catalog: ['labs', 'catalog'] as const,
  matrix: (personId: string, params: Record<string, unknown>) => ['labs', 'matrix', personId, params] as const,
  series: (personId: string, code: string, unitSystem: UnitSystem | null) => ['labs', 'series', personId, code, unitSystem] as const,
  derived: (personId: string, markerId: string) => ['labs', 'derived', personId, markerId] as const,
  compare: (personId: string, a: string | null, b: string | null) => ['labs', 'compare', personId, a, b] as const,
  latest: (personId: string) => ['labs', 'latest', personId] as const,
  stats: (personId: string) => ['labs', 'stats', personId] as const,
  unverified: (personId: string) => ['labs', 'values', personId, 'unverified'] as const,
  capture: (captureId: string) => ['labs', 'capture', captureId] as const,
}

export function useLabCatalog() {
  return useQuery({ queryKey: labKeys.catalog, queryFn: () => unwrap(api.GET('/api/v1/labs/catalog')), staleTime: 5 * 60_000 })
}

export function useUnverified(personId: string | null) {
  return useQuery({
    queryKey: labKeys.unverified(personId ?? ''),
    queryFn: () => unwrap(api.GET('/api/v1/labs/values', { params: { query: { person_id: personId!, verified: false, limit: 500 } } })),
    enabled: personId !== null,
  })
}

export function verifyValues(ids: string[]) {
  return unwrap(api.POST('/api/v1/labs/values/verify', { body: { ids } }))
}

/** Invalidate everything derived from lab values (+ Thea statements, thea.md §8). */
export function useInvalidateLabs() {
  const queryClient = useQueryClient()
  return async () => {
    await queryClient.invalidateQueries({ queryKey: labKeys.all })
    await queryClient.invalidateQueries({ queryKey: ['thea'] })
    await queryClient.invalidateQueries({ queryKey: ['timeline'] })
  }
}

export interface CsvUpload {
  file: File
  personId: string
  mode: 'preview' | 'capture'
  mapping?: CsvMapping | null
  labName?: string
}

/** POST /api/v1/labs/import/csv (multipart, form fields snake_case). */
export async function uploadCsv(input: CsvUpload): Promise<CsvPreview | CsvImportResult> {
  const form = new FormData()
  form.append('file', input.file, input.file.name)
  form.append('person_id', input.personId)
  form.append('mode', input.mode)
  if (input.mapping) form.append('mapping', JSON.stringify(input.mapping))
  if (input.labName) form.append('lab_name', input.labName)
  const response = await apiFetch('/api/v1/labs/import/csv', { method: 'POST', body: form })
  return (await response.json()) as CsvPreview | CsvImportResult
}

export const isPreview = (result: CsvPreview | CsvImportResult): result is CsvPreview => 'payload' in result

export function getCapture(captureId: string) {
  return unwrap(api.GET('/api/v1/capture/{capture_id}', { params: { path: { capture_id: captureId } } }))
}

export function saveCapturePayload(captureId: string, payload: LabReportPayload) {
  return unwrap(
    api.PUT('/api/v1/capture/{capture_id}/payload', { params: { path: { capture_id: captureId } }, body: { payload } }),
  )
}

export function applyCapture(captureId: string) {
  return unwrap(api.POST('/api/v1/capture/{capture_id}/apply', { params: { path: { capture_id: captureId } } }))
}

export function discardCapture(captureId: string) {
  return unwrap(api.POST('/api/v1/capture/{capture_id}/discard', { params: { path: { capture_id: captureId } } }))
}

/** Error text: module-specific `labs:errors.<code>` first, then `common:errors.<code>`. */
export function labErrorMessage(error: unknown, t: TFunction): string {
  if (error instanceof ApiError) {
    const own = t(`labs:errors.${error.code}`, { defaultValue: '' })
    if (own) return own
  }
  return errorMessage(error, t)
}

export const documentPageUrl = (documentId: string, pageNo: number | null | undefined) =>
  `/api/v1/documents/${encodeURIComponent(documentId)}/pages/${pageNo || 1}/image`
