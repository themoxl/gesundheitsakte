/**
 * Data access of the emergency module.
 *   - own fields: GET/PUT /api/v1/emergency/profiles/{person_id} (blood group + contacts are stored in the person row)
 *   - overview: GET /api/v1/summary/{person_id}?purpose=emergency (sections of all modules)
 */
import { api, ApiError, unwrap, type Schemas } from '@/core/api'
import { isEnabled, loadSnapshot, saveSnapshot } from './offline'

export type EmergencyProfile = Schemas['EmergencyProfileRead']
export type EmergencyProfileUpdate = Schemas['EmergencyProfileUpdate']
export type Implant = Schemas['Implant-Input']
export type EmergencyContact = Schemas['EmergencyContact-Input']
export type OrganDonation = NonNullable<EmergencyProfile['organDonation']>
export type Summary = Schemas['SummaryResponse']
export type SummarySection = Schemas['SummarySection']
export type SummaryItem = Schemas['SummaryItem']

export const ORGAN_DONATION: OrganDonation[] = ['yes', 'yes_except', 'yes_only', 'no', 'person_decides', 'not_documented']

/** Query keys: first element = module id. Mutations also invalidate ['thea'] and ['summary'] (home page). */
export const emergencyKeys = {
  all: ['emergency'] as const,
  profile: (personId: string) => ['emergency', 'profile', personId] as const,
  summary: (personId: string) => ['emergency', 'summary', personId] as const,
}

export function getProfile(personId: string): Promise<EmergencyProfile> {
  return unwrap(api.GET('/api/v1/emergency/profiles/{person_id}', { params: { path: { person_id: personId } } }))
}

export function putProfile(personId: string, body: EmergencyProfileUpdate): Promise<EmergencyProfile> {
  return unwrap(api.PUT('/api/v1/emergency/profiles/{person_id}', { params: { path: { person_id: personId } }, body }))
}

export function fetchSummary(personId: string): Promise<Summary> {
  return unwrap(
    api.GET('/api/v1/summary/{person_id}', { params: { path: { person_id: personId }, query: { purpose: 'emergency' } } }),
  )
}

export interface LoadedSummary {
  summary: Summary
  /** Set when the server was unreachable and the offline snapshot of this device is shown */
  offlineSavedAt: string | null
}

export function isNetworkError(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 0 || error.code === 'network_error')
}

/**
 * Loads the emergency summary. If offline storage is enabled for the person, every successful load refreshes
 * the snapshot on this device; when the server is unreachable the snapshot is returned instead.
 */
export async function loadSummary(personId: string): Promise<LoadedSummary> {
  try {
    const summary = await fetchSummary(personId)
    if (isEnabled(personId)) await saveSnapshot(personId, summary).catch(() => undefined)
    return { summary, offlineSavedAt: null }
  } catch (error) {
    if (isNetworkError(error) && isEnabled(personId)) {
      const snapshot = await loadSnapshot(personId).catch(() => null)
      if (snapshot) return { summary: snapshot.summary, offlineSavedAt: snapshot.savedAt }
    }
    throw error
  }
}
