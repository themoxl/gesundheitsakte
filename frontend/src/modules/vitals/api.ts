/**
 * Data access of the vitals module (backend plugin `vitals`, `/api/v1/vitals`). Typed via the generated
 * OpenAPI schema; multipart uploads use `apiFetch`. Query keys start with `vitals`; mutations also
 * invalidate `['thea']` (thea.md §8).
 */
import type { QueryClient } from '@tanstack/react-query'
import type { TFunction } from 'i18next'
import { api, apiFetch, ApiError, unwrap, type Schemas } from '@/core/api'

export type Measurement = Schemas['MeasurementRead']
export type MeasurementCreate = Schemas['MeasurementCreate']
export type MeasurementUpdate = Schemas['MeasurementUpdate']
export type Series = Schemas['VitalsSeriesRead']
export type SeriesPoint = Schemas['SeriesPointRead']
export type TypeOverview = Schemas['TypeOverviewRead']
export type VitalTypeInfo = Schemas['VitalTypeRead']
export type ImportPreview = Schemas['ImportPreviewRead']
export type ImportOptions = Schemas['ImportOptions']
export type ColumnMap = Schemas['ColumnMap']
export type ImportField = NonNullable<ColumnMap['field']>
export type ImportRecord = Schemas['ImportRead']
export type ImportRow = Schemas['ImportRowRead']
export type HaMapping = Schemas['HaMappingRead']
export type HaMappingCreate = Schemas['HaMappingCreate']
export type Bucket = Series['bucket']

/** Vital type slugs in display order (= backend `VITAL_TYPES`). */
export const VITAL_SLUGS = ['bp', 'pulse', 'resting_pulse', 'temperature', 'weight', 'spo2', 'respiratory_rate', 'height', 'bmi'] as const
export type VitalSlug = (typeof VITAL_SLUGS)[number]

export const isVitalSlug = (value: string | undefined): value is VitalSlug => VITAL_SLUGS.includes(value as VitalSlug)

export const vitalsKeys = {
  all: ['vitals'] as const,
  types: () => ['vitals', 'types'] as const,
  overview: (personId: string) => ['vitals', 'overview', personId] as const,
  series: (personId: string, type: string, bucket: Bucket, from: string | null, to: string | null = null) => ['vitals', 'series', personId, type, bucket, from, to] as const,
  measurements: (personId: string, type: string, page: number, from: string | null = null, to: string | null = null) => ['vitals', 'measurements', personId, type, page, from, to] as const,
  measurement: (id: string) => ['vitals', 'measurement', id] as const,
  imports: (personId: string) => ['vitals', 'imports', personId] as const,
  importRecord: (id: string) => ['vitals', 'import', id] as const,
  haMappings: () => ['vitals', 'ha-mappings'] as const,
}

export async function invalidateVitals(client: QueryClient): Promise<void> {
  await Promise.all([client.invalidateQueries({ queryKey: vitalsKeys.all }), client.invalidateQueries({ queryKey: ['thea'] }), client.invalidateQueries({ queryKey: ['journal', 'context'] })])
}

export const listTypes = () => unwrap(api.GET('/api/v1/vitals/types'))

export const getOverview = (personId: string) =>
  unwrap(api.GET('/api/v1/vitals/overview', { params: { query: { person_id: personId } } }))

export const getSeries = (personId: string, type: string, bucket: Bucket, dateFrom: string | null, dateTo: string | null = null) =>
  unwrap(
    api.GET('/api/v1/vitals/series', {
      params: { query: { person_id: personId, type, bucket, date_from: dateFrom ?? undefined, date_to: dateTo ?? undefined, tz: browserTimezone() } },
    }),
  )

export const listMeasurements = (personId: string, type: string, limit: number, offset: number, from: string | null = null, to: string | null = null) =>
  unwrap(api.GET('/api/v1/vitals/measurements', { params: { query: { person_id: personId, type, limit, offset, date_from: from ?? undefined, date_to: to ?? undefined } } }))

export const getMeasurement = (id: string) =>
  unwrap(api.GET('/api/v1/vitals/measurements/{measurement_id}', { params: { path: { measurement_id: id } } }))

export const createMeasurement = (body: MeasurementCreate) => unwrap(api.POST('/api/v1/vitals/measurements', { body }))

export const updateMeasurement = (id: string, body: MeasurementUpdate) =>
  unwrap(api.PATCH('/api/v1/vitals/measurements/{measurement_id}', { params: { path: { measurement_id: id } }, body }))

export const deleteMeasurement = (id: string) =>
  unwrap(api.DELETE('/api/v1/vitals/measurements/{measurement_id}', { params: { path: { measurement_id: id } } }))

export const listImports = (personId: string) =>
  unwrap(api.GET('/api/v1/vitals/imports', { params: { query: { person_id: personId, limit: 20 } } }))

export const getImport = (id: string) => unwrap(api.GET('/api/v1/vitals/imports/{import_id}', { params: { path: { import_id: id } } }))

export const deleteImport = (id: string, deleteMeasurements: boolean) =>
  unwrap(
    api.DELETE('/api/v1/vitals/imports/{import_id}', {
      params: { path: { import_id: id }, query: { delete_measurements: deleteMeasurements } },
    }),
  )

function importForm(personId: string, file: File, options: Partial<ImportOptions> | null): FormData {
  const form = new FormData()
  form.append('person_id', personId)
  form.append('file', file)
  if (options) form.append('options', JSON.stringify(options))
  return form
}

export async function previewImport(personId: string, file: File, options: Partial<ImportOptions> | null): Promise<ImportPreview> {
  const response = await apiFetch('/api/v1/vitals/import/preview', { method: 'POST', body: importForm(personId, file, options) })
  return (await response.json()) as ImportPreview
}

export async function commitImport(personId: string, file: File, options: ImportOptions): Promise<ImportRecord> {
  const response = await apiFetch('/api/v1/vitals/import/commit', { method: 'POST', body: importForm(personId, file, options) })
  return (await response.json()) as ImportRecord
}

export async function uploadAppleHealth(personId: string, file: File, types: string[]): Promise<ImportRecord> {
  const form = new FormData()
  form.append('person_id', personId)
  form.append('file', file)
  if (types.length) form.append('types', types.join(','))
  const response = await apiFetch('/api/v1/vitals/import/apple-health', { method: 'POST', body: form })
  return (await response.json()) as ImportRecord
}

export const listHaMappings = () => unwrap(api.GET('/api/v1/vitals/ha-mappings'))
export const createHaMapping = (body: HaMappingCreate) => unwrap(api.POST('/api/v1/vitals/ha-mappings', { body }))
export const updateHaMapping = (id: string, body: Schemas['HaMappingUpdate']) =>
  unwrap(api.PATCH('/api/v1/vitals/ha-mappings/{mapping_id}', { params: { path: { mapping_id: id } }, body }))
export const deleteHaMapping = (id: string) =>
  unwrap(api.DELETE('/api/v1/vitals/ha-mappings/{mapping_id}', { params: { path: { mapping_id: id } } }))

export function browserTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'Europe/Berlin'
  } catch {
    return 'Europe/Berlin'
  }
}

/** Error text: module-specific codes first (`vitals:errors.<code>`), then `common:errors.<code>`. */
export function vitalsError(error: unknown, t: TFunction): string {
  if (error instanceof ApiError) {
    const component = typeof error.detail.component === 'string' ? t(`vitals:components.${error.detail.component}`, { defaultValue: '' }) : ''
    const text = t(`vitals:errors.${error.code}`, {
      defaultValue: t(`common:errors.${error.code}`, { defaultValue: error.message || t('common:errors.unknown') }),
    })
    return component ? `${text} (${component})` : text
  }
  return t('common:errors.unknown')
}

/** Accepts German decimal commas: "37,8" -> 37.8; empty -> null; invalid -> NaN. */
export function parseDecimal(text: string): number | null {
  const cleaned = text.trim().replace(',', '.')
  if (!cleaned) return null
  const value = Number(cleaned)
  return Number.isFinite(value) ? value : Number.NaN
}
