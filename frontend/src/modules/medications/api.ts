/**
 * Data access of the medications module (typed client generated from the backend, `pnpm gen:api`).
 * Query keys start with the module id; mutations also invalidate `['thea']` and `['pharmacy']` (Reichweite).
 */
import type { QueryClient } from '@tanstack/react-query'
import { api, apiFetch, unwrap, type Schemas } from '@/core/api'

export type Medication = Schemas['MedicationRead']
export type MedicationDetail = Schemas['MedicationDetail']
export type MedicationCreate = Schemas['MedicationCreate']
export type MedicationUpdate = Schemas['MedicationUpdate']
export type MedicationStatus = Medication['status']
export type DoseSchedule = Schemas['DoseScheduleRead']
export type ScheduleInput = Schemas['ScheduleInput']
export type Reach = Schemas['ReachRead']
export type Plan = Schemas['MedicationPlanRead']
export type PlanRow = Schemas['PlanRow']
export type AtcEntry = Schemas['AtcRead']
export type PznEntry = Schemas['PznRead']
export type BmpParseResult = Schemas['BmpParseResult']
export type BmpPlan = Schemas['BmpPlan']
export type BmpCode = Schemas['BmpCode']
export type Capture = Schemas['CaptureRead']
export type Ingredient = Schemas['Ingredient-Input']

export const BMP_KIND = 'medications.bmp'
export const PHOTO_KIND = 'medications.plan_photo'

export const medicationKeys = {
  all: ['medications'] as const,
  list: (personId: string, status: string) => ['medications', 'list', personId, status] as const,
  detail: (id: string) => ['medications', 'detail', id] as const,
  plan: (personId: string) => ['medications', 'plan', personId] as const,
  atc: (q: string) => ['medications', 'atc', q] as const,
  atcStatus: ['medications', 'atc-status'] as const,
  pzn: (pzn: string) => ['medications', 'pzn', pzn] as const,
  providers: ['medications', 'providers'] as const,
  capture: (id: string) => ['medications', 'capture', id] as const,
}

export async function invalidateMedications(client: QueryClient) {
  await Promise.all([
    client.invalidateQueries({ queryKey: medicationKeys.all }),
    client.invalidateQueries({ queryKey: ['pharmacy'] }),
    client.invalidateQueries({ queryKey: ['thea'] }),
  ])
}

export const listMedications = (personId: string, status: MedicationStatus[] | null) =>
  unwrap(
    api.GET('/api/v1/medications/medications', {
      params: { query: { person_id: personId, ...(status ? { status } : {}) } },
    }),
  )

export const getMedication = (id: string) =>
  unwrap(api.GET('/api/v1/medications/medications/{medication_id}', { params: { path: { medication_id: id } } }))

export const createMedication = (body: MedicationCreate) =>
  unwrap(api.POST('/api/v1/medications/medications', { body }))

export const updateMedication = (id: string, body: MedicationUpdate) =>
  unwrap(api.PATCH('/api/v1/medications/medications/{medication_id}', { params: { path: { medication_id: id } }, body }))

export const putSchedule = (id: string, body: ScheduleInput) =>
  unwrap(
    api.PUT('/api/v1/medications/medications/{medication_id}/schedule', { params: { path: { medication_id: id } }, body }),
  )

export const deleteMedication = (id: string) =>
  unwrap(api.DELETE('/api/v1/medications/medications/{medication_id}', { params: { path: { medication_id: id } } }))

export const getPlan = (personId: string) =>
  unwrap(api.GET('/api/v1/medications/plan', { params: { query: { person_id: personId } } }))

export const searchAtc = (q: string) => unwrap(api.GET('/api/v1/medications/atc', { params: { query: { q } } }))

export const atcStatus = () => unwrap(api.GET('/api/v1/medications/atc-status'))

/** PZN from the local cache; `null` when unknown (404). */
export async function lookupPzn(pzn: string): Promise<PznEntry | null> {
  const result = await api.GET('/api/v1/medications/pzn/{pzn}', { params: { path: { pzn } } })
  if (result.response.status === 404) return null
  return unwrap(Promise.resolve(result))
}

export const savePzn = (pzn: string, body: Schemas['PznUpsert']) =>
  unwrap(api.PUT('/api/v1/medications/pzn/{pzn}', { params: { path: { pzn } }, body }))

export const listProviders = () => unwrap(api.GET('/api/v1/providers'))

export const parseBmp = (codes: BmpCode[], personId: string | null, createCapture = false) =>
  unwrap(
    api.POST('/api/v1/medications/bmp/parse', {
      body: { codes, personId, createCapture },
    }),
  )

export const getCapture = (id: string) =>
  unwrap(api.GET('/api/v1/capture/{capture_id}', { params: { path: { capture_id: id } } }))

export const updateCapturePayload = (id: string, payload: Record<string, unknown>) =>
  unwrap(api.PUT('/api/v1/capture/{capture_id}/payload', { params: { path: { capture_id: id } }, body: { payload } }))

export const applyCapture = (id: string) =>
  unwrap(api.POST('/api/v1/capture/{capture_id}/apply', { params: { path: { capture_id: id } } }))

export const discardCapture = (id: string) =>
  unwrap(api.POST('/api/v1/capture/{capture_id}/discard', { params: { path: { capture_id: id } } }))

export const mergePhoto = (bmpCaptureId: string, photoCaptureId: string) =>
  unwrap(api.POST('/api/v1/medications/bmp/merge-photo', { body: { bmpCaptureId, photoCaptureId } }))

/** Upload a photo of the printed plan (document kind `medication_plan`) and request AI extraction. */
export async function uploadPlanPhoto(file: File, personId: string): Promise<{ documentId: string }> {
  const form = new FormData()
  form.append('file', file)
  form.append('person_id', personId)
  form.append('kind', 'medication_plan')
  const response = await apiFetch('/api/v1/documents', { method: 'POST', body: form })
  const data = (await response.json()) as { document: { id: string } }
  return { documentId: data.document.id }
}

export const extractPlanPhoto = (documentId: string) =>
  unwrap(api.POST('/api/v1/capture/extract', { body: { documentId, kind: PHOTO_KIND } }))
