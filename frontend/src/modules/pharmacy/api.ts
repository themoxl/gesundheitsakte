/**
 * Data access of the pharmacy module (Hausapotheke). Typed client generated from the backend (`pnpm gen:api`).
 * Query keys start with the module id. Mutations invalidate `['pharmacy']`, `['medications']` (the Reichweite is
 * shown there too) and `['thea']` – see {@link invalidateAfterChange}.
 */
import type { QueryClient } from '@tanstack/react-query'
import { api, apiFetch, unwrap, type Schemas } from '@/core/api'

export type PharmacyItem = Schemas['PharmacyItemRead']
export type PharmacyItemCreate = Schemas['PharmacyItemCreate']
export type PharmacyItemUpdate = Schemas['PharmacyItemUpdate']
export type PharmacyReceiptCreate = Schemas['PharmacyReceiptCreate']
export type PharmacyReceiptPackage = Schemas['PharmacyReceiptPackage']
export type ScanParseResult = Schemas['ScanParseResult']
export type PackageScan = Schemas['PackageScan']
export type ScanCheck = Schemas['ScanCheck']
export type ItemSuggestion = Schemas['ItemSuggestion']
export type ReachItem = Schemas['ReachItem']
export type PharmacyOverview = Schemas['PharmacyOverview']
export type PharmacySettings = Schemas['PharmacySettingsRead']
export type PharmacySettingsUpdate = Schemas['PharmacySettingsUpdate']
export type PznUpsert = Schemas['PznUpsert']
export type Capture = Schemas['CaptureRead']
export type DocumentUploadResult = Schemas['DocumentUploadResult']
export type ExpiryState = PharmacyItem['expiryState']
export type ItemStatus = PharmacyItem['status']
export type ExpiryPrecision = 'day' | 'month'
export type Scope = 'person' | 'household' | 'all'

export const PHOTO_CAPTURE_KIND = 'pharmacy.package_photo'
export const EXPIRY_STATES: ExpiryState[] = ['expired', 'soon', 'ok', 'unknown']

export const pharmacyKeys = {
  all: ['pharmacy'] as const,
  items: (personId: string | null, scope: Scope, inactive: boolean) =>
    ['pharmacy', 'items', personId ?? '', scope, inactive] as const,
  item: (itemId: string) => ['pharmacy', 'item', itemId] as const,
  attention: (personId: string | null) => ['pharmacy', 'attention', personId ?? ''] as const,
  overview: (personId: string | null) => ['pharmacy', 'overview', personId ?? ''] as const,
  locations: ['pharmacy', 'locations'] as const,
  medications: (personId: string) => ['pharmacy', 'medications', personId] as const,
  settings: ['pharmacy', 'settings'] as const,
  capture: (captureId: string) => ['pharmacy', 'capture', captureId] as const,
}

export interface ItemQuery {
  personId: string | null
  scope: Scope
  statuses?: ItemStatus[]
  states?: ExpiryState[]
}

export const listItems = ({ personId, scope, statuses, states }: ItemQuery) =>
  unwrap(
    api.GET('/api/v1/pharmacy/items', {
      params: {
        query: {
          person_id: scope === 'person' ? personId : undefined,
          scope,
          status: statuses?.length ? statuses : undefined,
          state: states?.length ? states : undefined,
        },
      },
    }),
  )

export const getItem = (itemId: string) =>
  unwrap(api.GET('/api/v1/pharmacy/items/{item_id}', { params: { path: { item_id: itemId } } }))

export const createItem = (body: PharmacyItemCreate) => unwrap(api.POST('/api/v1/pharmacy/items', { body }))
export const createReceipt = (medicationId: string, body: PharmacyReceiptCreate) =>
  unwrap(api.POST('/api/v1/pharmacy/medications/{medication_id}/receipts', {
    params: { path: { medication_id: medicationId } },
    body,
  }))

export const updateItem = (itemId: string, body: PharmacyItemUpdate) =>
  unwrap(api.PATCH('/api/v1/pharmacy/items/{item_id}', { params: { path: { item_id: itemId } }, body }))

export const deleteItem = (itemId: string) =>
  unwrap(api.DELETE('/api/v1/pharmacy/items/{item_id}', { params: { path: { item_id: itemId } } }))

export const listLocations = async () => {
  const data = await unwrap(api.GET('/api/v1/pharmacy/locations'))
  return Array.isArray(data) ? data : []
}

/** Active medications of the person (Reichweite rows) - the choices for linking a package. */
export const listLinkableMedications = async (personId: string) => {
  const data = await unwrap(api.GET('/api/v1/pharmacy/medications', { params: { query: { person_id: personId } } }))
  return Array.isArray(data) ? data : []
}

/** `personId` -> counts for person + household and the person's Reichweite; `null` -> household only. */
export const getOverview = (personId: string | null) =>
  unwrap(api.GET('/api/v1/pharmacy/overview', { params: { query: { person_id: personId ?? undefined } } }))

export const parseScan = (raw: string) => unwrap(api.POST('/api/v1/pharmacy/scan/parse', { body: { raw } }))

export const getSettings = () => unwrap(api.GET('/api/v1/pharmacy/settings'))

export const putSettings = (body: PharmacySettingsUpdate) => unwrap(api.PUT('/api/v1/pharmacy/settings', { body }))

/** Teach the local PZN cache a name (asked once per PZN). */
export const putPzn = (pzn: string, body: PznUpsert) =>
  unwrap(api.PUT('/api/v1/medications/pzn/{pzn}', { params: { path: { pzn } }, body }))

/** Upload the package photo as a document of the person (multipart, form fields snake_case). */
export async function uploadPhoto(file: File, personId: string): Promise<DocumentUploadResult> {
  const form = new FormData()
  form.append('file', file, file.name || 'packung.jpg')
  form.append('person_id', personId)
  form.append('kind', 'photo')
  const response = await apiFetch('/api/v1/documents', { method: 'POST', body: form })
  return (await response.json()) as DocumentUploadResult
}

export const getCapture = (captureId: string) =>
  unwrap(api.GET('/api/v1/capture/{capture_id}', { params: { path: { capture_id: captureId } } }))

export const updateCapturePayload = (captureId: string, payload: Record<string, unknown>) =>
  unwrap(api.PUT('/api/v1/capture/{capture_id}/payload', { params: { path: { capture_id: captureId } }, body: { payload } }))

export const applyCapture = (captureId: string) =>
  unwrap(api.POST('/api/v1/capture/{capture_id}/apply', { params: { path: { capture_id: captureId } } }))

export const discardCapture = (captureId: string) =>
  unwrap(api.POST('/api/v1/capture/{capture_id}/discard', { params: { path: { capture_id: captureId } } }))

/** After every write: pharmacy data, the Reichweite in the medications module, Thea statements. */
export async function invalidateAfterChange(queryClient: QueryClient): Promise<void> {
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: pharmacyKeys.all }),
    queryClient.invalidateQueries({ queryKey: ['medications'] }),
    queryClient.invalidateQueries({ queryKey: ['thea'] }),
  ])
}
